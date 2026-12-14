# ARCHITECTURE — Financial Report & SQL Analytics Agent

## 1. Tổng quan luồng

```mermaid
flowchart LR
    subgraph Offline["Offline: download -> ingest -> index"]
        SEC["SEC EDGAR API (10-K + XBRL)"] --> DL["scripts/download_sec.py"]
        DL --> DB[("SQLite: financials.db (RO)")]
        DL --> CH["Parser + Chunker (Item 1A, Item 7)"]
        CH --> Q[("Qdrant + BM25 Index")]
    end

    subgraph Online["Online: FinAgent.ask"]
        U["User Question"] --> SC{"SemanticCache.get"}
        SC -->|"HIT (<150ms, 0 tok)"| OUT["AgentResponse"]
        SC -->|"MISS"| RT["Router (LIGHT_MODEL)"]
        RT -->|"refuse"| REF["Safe Refusal"]
        RT -->|"sql / rag / hybrid"| MCP["MCP Tools Layer"]
        MCP -->|"query_financials"| SG["sql_guard -> SQLite RO"]
        MCP -->|"search_filings"| HR["Hybrid (BM25+Vec+RRF) -> Reranker -> TokenBudget"]
        SG --> SYN["Synthesizer (GEN_MODEL)"]
        HR --> SYN
        SYN --> SCW["SemanticCache.set"] --> OUT
    end
    Online -.->|"TraceSpan"| TR["Tracer (JSONL / Langfuse)"]
```

## 2. Cấu trúc thư mục

```
fin-agentic-rag/
├── AGENTS.md  PROGRESS.md  README.md
├── docs/                       # PRD, ARCHITECTURE, DATA_SPEC, EVAL_SPEC, TASKS, DECISIONS
├── configs/                    # v1_baseline.yaml, v2_agentic.yaml, v3_optimized.yaml
├── data/                       # (gitignored trừ .gitkeep)
│   ├── raw/sec/                # 10-K HTML/txt + XBRL companyfacts JSON + manifest.jsonl
│   ├── processed/              # financials.db, chunks.jsonl
│   └── index/                  # qdrant/ + bm25.pkl
├── eval/
│   ├── golden_set.jsonl        # NGƯỜI DÙNG viết, AI không được sửa
│   ├── judge_calibration.jsonl
│   └── reports/                # <run_id>.md + <run_id>.json
├── scripts/                    # download_sec.py
├── src/fin_agent/
│   ├── config.py               # Settings (pydantic-settings)
│   ├── llm/                    # base.py (LLMClient, Usage), gemini.py, fake.py
│   ├── ingestion/              # models.py, sec_xbrl.py, sec_10k.py, chunker.py, cli.py
│   ├── sql/                    # guard.py (validate_sql), executor.py (RO SQLite), schema.py
│   ├── retrieval/              # base.py, embedder.py, reranker.py, hybrid_store.py, budget.py, cli.py
│   ├── cache/                  # semantic_cache.py
│   ├── observability/          # tracer.py (TraceSpan, TraceRun)
│   ├── mcp_server/             # server.py (MCP Server), client.py (ToolAdapter)
│   ├── agent/                  # state.py, models.py, router.py, graph.py (LangGraph), service.py
│   ├── evaluation/             # schema.py, metrics.py, judge.py, runner.py, report.py
│   ├── api/app.py              # FastAPI + SSE streaming
│   └── ui/streamlit_app.py
├── tests/                      # unit & contract tests (0 mạng, 0 GPU)
├── Makefile  tasks.ps1  pyproject.toml  Dockerfile  .env.example
└── .github/workflows/ci.yml
```

## 3. Luật phụ thuộc (bắt buộc)

- `sql` KHÔNG import `llm`, `retrieval`, `agent`, `mcp_server`.
- `retrieval` KHÔNG import `sql`, `agent`, `mcp_server`.
- `cache` chỉ phụ thuộc `retrieval.embedder` (protocol) và `pydantic`.
- `mcp_server` chỉ gọi `sql` và `retrieval` (đóng gói thành tool chuẩn MCP).
- `agent` chỉ gọi tool qua interface `ToolExecutor` (có 2 implementation: `DirectToolExecutor` cho test/nhanh và `MCPToolExecutor` kết nối MCP Server).
- `api`, `ui`, `evaluation` chỉ gọi `agent.service.FinAgentService`.

## 4. Interface cốt lõi (contract — test trong `tests/` dựa vào các tên này)

```python
# fin_agent/sql/guard.py
class SQLSecurityError(ValueError): ...

def validate_sql(sql: str, max_rows: int = 100) -> str:
    """Validate read-only SELECT query. Raises SQLSecurityError on any violation.
    Automatically appends `LIMIT {max_rows}` if no LIMIT clause is present."""

# fin_agent/ingestion/models.py
class FilingChunk(BaseModel):
    chunk_id: str               # f"{ticker}_{fiscal_year}_{section}::{index:04d}"
    ticker: str                 # "NVDA" | "AAPL" | "MSFT"
    fiscal_year: int
    section: str                # "item_1a_risks" | "item_7_mda"
    text: str
    source_url: str

# fin_agent/retrieval/base.py
class RetrievedChunk(BaseModel):
    chunk: FilingChunk
    score: float                # >= 0, càng cao càng liên quan

class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...

class Reranker(Protocol):
    def rerank(self, query: str, items: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]: ...

# fin_agent/retrieval/hybrid_store.py
class HybridRetriever:
    """Kết hợp BM25 + Vector search bằng Reciprocal Rank Fusion (RRF), hỗ trợ filter ticker & fiscal_year."""
    def __init__(self, embedder: Embedder, reranker: Reranker | None = None, rrf_k: int = 60): ...
    def add(self, chunks: list[FilingChunk]) -> None: ...
    def search(self, query: str, k: int = 5, ticker: str | None = None,
               fiscal_year: int | None = None, use_rerank: bool = True) -> list[RetrievedChunk]: ...

# fin_agent/retrieval/budget.py
def apply_token_budget(items: list[RetrievedChunk], max_tokens: int,
                       chars_per_token: float = 4.0) -> list[RetrievedChunk]:
    """Giữ các chunk theo thứ tự ưu tiên từ cao xuống thấp sao cho tổng ước lượng token <= max_tokens.
    Không cắt giữa câu nếu có thể; nếu chunk đầu tiên vượt budget thì cắt gọn text của nó."""

# fin_agent/cache/semantic_cache.py
class CacheEntry(BaseModel):
    query: str
    scope_key: str              # VD "NVDA:2024" hoặc "ALL" — khác scope không bao giờ hit
    response_json: str
    created_at: float

class SemanticCache:
    def __init__(self, embedder: Embedder, threshold: float = 0.92, ttl_seconds: int = 3600): ...
    def get(self, query: str, scope_key: str = "ALL") -> str | None: ...
    def set(self, query: str, response_json: str, scope_key: str = "ALL") -> None: ...
    def clear(self) -> None: ...

# fin_agent/observability/tracer.py
class TraceSpan(BaseModel):
    name: str                   # "cache", "route", "tool_sql", "tool_rag", "synthesize"
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    metadata: dict = {}

# fin_agent/agent/models.py
RouteType = Literal["sql_only", "rag_only", "hybrid", "refuse"]

class Citation(BaseModel):
    source_type: Literal["sql", "filing"]
    ref_id: str                 # chunk_id hoặc "sql_query"
    excerpt: str

class AgentResponse(BaseModel):
    answer: str
    route: RouteType
    sql_executed: str | None = None
    citations: list[Citation] = []
    refused: bool = False
    cache_hit: bool = False
    total_latency_ms: float = 0.0
    total_tokens: int = 0
    spans: list[TraceSpan] = []

# fin_agent/agent/graph.py
class ToolExecutor(Protocol):
    def run_sql(self, sql: str) -> dict: ...
    def search_filings(self, query: str, ticker: str | None = None,
                       fiscal_year: int | None = None, k: int = 5) -> list[RetrievedChunk]: ...

class FinAgent:
    def __init__(self, light_llm: LLMClient, gen_llm: LLMClient, tools: ToolExecutor,
                 cache: SemanticCache | None = None, max_steps: int = 4,
                 max_context_tokens: int = 2500): ...
    def ask(self, question: str) -> AgentResponse: ...
```

## 5. Các phiên bản benchmark
| Version | Cấu hình | Mục tiêu so sánh |
|---|---|---|
| V1 baseline | Naive Vector RAG (không SQL, không rerank, không cache, dùng `GEN_MODEL` toàn bộ) | Baseline yếu về số liệu & latency |
| V2 agentic | LangGraph Agent + MCP SQL + Hybrid Search (BM25+Vec+RRF) + HF Reranker | Tăng vọt `numeric_accuracy` & `retrieval_hit@5` |
| V3 optimized | V2 + Model Routing (`LIGHT_MODEL` cho router/SQL) + Token Budgeting + Semantic Cache | Giảm mạnh `latency_p95_ms` & `tokens_per_query` mà không giảm accuracy |
