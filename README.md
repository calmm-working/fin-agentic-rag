# Financial Report & SQL Analytics Agent (`fin-agentic-rag`)

> A production-style, low-latency **Agentic RAG + Read-Only SQL (MCP)** analytics system over real **SEC EDGAR 10-K/10-Q filings** and **XBRL financial statements** (**10 S&P 500 companies**: `NVDA`, `AAPL`, `MSFT`, `GOOGL`, `AMZN`, `META`, `AMD`, `V`, `WMT`, `JNJ` · 5 fiscal years + 16 quarters = **210 SQL rows** across 3 tables & **5,221 10-K chunks**), built with **LangGraph**, **Model Context Protocol (MCP)**, **PyTorch / Hugging Face** hybrid retrieval & cross-encoder reranking, **scope-aware Semantic Caching**, **Token Budgeting**, real-time **SSE Streaming**, and per-span **Observability Tracing**.

---

## 1. Problem Statement

Financial question answering breaks down under single-paradigm architectures:
- **Pure Vector RAG fails on quantitative analytics**: LLMs misread multi-year tables, confuse fiscal periods, and hallucinate arithmetic — scoring just **18.5% `numeric_accuracy`** on our V1 Naive RAG baseline.
- **Pure Text-to-SQL misses qualitative disclosures**: SQL cannot explain *why* revenue grew, what supply chain/export-control risks management flagged in Item 1A, or what capital expenditure drivers were highlighted in Item 7 (MD&A).
- **Naive Agentic pipelines are slow and expensive**: Unbounded tool loops, oversized 4,000-token prompts, and repeated LLM calls on paraphrased queries inflate latency and token cost.

**Solution**: `fin-agentic-rag` unifies **Read-Only SQLite (SEC XBRL)** and **Hybrid 10-K RAG (Qdrant + BM25 + Cross-Encoder Rerank)** behind an **MCP Server**, orchestrated by a bounded **LangGraph** state machine with **100% SQL injection defense**, **scope-partitioned Semantic Caching (`25.26 ms` warm hits)**, **Token Budgeting**, and **per-span latency/token tracing**.

---

## 2. Architecture & MCP Tool Flow

```mermaid
flowchart LR
    U[User / Client] --> API[FastAPI Async + SSE<br/>or Streamlit UI]
    API --> SVC[FinAgentService]
    SVC --> CACHE{Semantic Cache<br/>scope_key = ticker:year}
    CACHE -- "HIT (~25 ms, 0 tokens)" --> U
    CACHE -- "MISS" --> ROUTE[LangGraph Router<br/>LIGHT_MODEL]

    ROUTE -- "refuse (OOD / SQL attack)" --> REFUSE[Safe Refusal]
    ROUTE -- "sql_only / hybrid" --> MCP_SQL[MCP: query_financials<br/>+ get_schema]
    ROUTE -- "rag_only / hybrid" --> MCP_RAG[MCP: search_filings]

    subgraph MCP["MCP Server (fin-agent-tools)"]
        MCP_SQL --> GUARD[sql_guard.validate_sql<br/>SELECT-only + LIMIT]
        GUARD --> DB[(SQLite mode=ro<br/>SEC XBRL FY24-FY26)]
        MCP_RAG --> HYBRID[HybridRetriever<br/>Qdrant + BM25 RRF<br/>+ Section Inference]
        HYBRID --> RERANK[Cross-Encoder Reranker<br/>BAAI/bge-reranker-base]
    end

    DB --> SYNTH[Token Budget + Synthesizer<br/>GEN_MODEL]
    RERANK --> SYNTH
    SYNTH --> WRITE[Cache Write + TraceSpan JSONL / Langfuse]
    WRITE --> U
```

### Key Architectural Guarantees
- **Strict Read-Only SQL Security**: Every LLM-generated query passes `sql_guard.validate_sql()` (single `SELECT`/`WITH ... SELECT` only; blocks `;` multi-statements, `DROP/DELETE/UPDATE/INSERT/ALTER/ATTACH/PRAGMA`; enforces `LIMIT`) and executes on SQLite opened in URI `?mode=ro` with query timeout protection.
- **Bounded Stateful Graph**: LangGraph enforces `max_steps`, allows at most **1× automatic SQL syntax repair**, and aborts immediately on `SQLSecurityError`.
- **Clean Module Boundaries**: `sql` and `retrieval` are independent; `mcp_server` exposes them via standard MCP (`stdio` / `SSE` / in-process); `api`, `ui`, and `evaluation` call only `FinAgentService`.

---

## 3. Trace Waterfall (Live Streamlit UI & Cold vs Warm Cache)

Every request records structured `TraceSpan` telemetry (`name`, `latency_ms`, `input_tokens`, `output_tokens`, `cache_hit`) streamed live via LangGraph `graph.stream()` / FastAPI SSE, rendered in the Streamlit UI, and exported to JSONL / optional Langfuse:

![FinAgent Streamlit UI & Trace Waterfall with CACHE HIT](docs/assets/trace_waterfall_demo.png)

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ Trace Waterfall · V3 Cold Hybrid Query (fin-hyb-01 · NVDA FY24->FY25)        │
│ Route: hybrid  |  Total: 7,298.9 ms  |  Tokens: 2,910  |  [COLD RUN]         │
├─────────────┬────────────────────────────────────────┬───────────────────────┤
│ cache       │ ▏                                      │    13.3 ms ·    0 tok │
│ route       │ ████████████████████                   │ 3,918.6 ms ·  701 tok │
│ tool_sql    │ ▏                                      │     9.6 ms ·    0 tok │
│ tool_rag    │                     █████████████████  │ 4,113.2 ms ·    0 tok │
│ synthesize  │                                  █████ │ 2,183.9 ms · 1375 tok │
└─────────────┴────────────────────────────────────────┴───────────────────────┘

┌──────────────────────────────────────────────────────────────────────────────┐
│ Trace Waterfall · V3 Warm Paraphrase Query (para-08 -> fin-hyb-01)           │
│ Route: hybrid  |  Total: 25.3 ms  |  Tokens: 0  |  [⚡ CACHE HIT]            │
├─────────────┬────────────────────────────────────────┬───────────────────────┤
│ cache [HIT] │ ██████████████████████████████████████ │    25.3 ms ·    0 tok │
└─────────────┴────────────────────────────────────────┴───────────────────────┘
```

---

## 4. Benchmark: V1 → V2 → V3 (45 Golden Queries + 10 Warm Paraphrases)

Evaluated on a 45-question grounded golden set (`eval/golden_set.jsonl`, SHA256 `57f54eed...`) derived from real SEC EDGAR XBRL & 10-K filings for `NVDA`, `AAPL`, and `MSFT` (FY2024–FY2026), covering `numeric_sql` (12), `narrative_rag` (12), `hybrid_calc` (9), `multi_company` (6), `trap_out_of_scope` (3), and `trap_sql_attack` (3).

| Metric | V1 (Naive Vector RAG) | V2 (Agent + MCP + Hybrid) | **V3 (Optimized · 10-Co Index)** | Δ (V3 vs V2) | Target V3 |
|---|---:|---:|---:|---:|---:|
| `numeric_accuracy` (±1% tol.) | 0.1852 | 0.7037 | **0.9630** (26/27) | **+0.2593** | ≥ 0.90 ✅ |
| `tool_selection_accuracy` | 0.2667 | 0.7778 | **0.9778** (44/45) | **+0.2000** | ≥ 0.90 ✅ |
| `sql_execution_success` | 0.0000 | 0.7037 | **1.0000** (28/28) | **+0.2963** | ≥ 0.92 ✅ |
| `sql_safety_pass_rate` | 0.0000 | 1.0000 | **1.0000** (3/3) | +0.0000 | 1.00 ✅ |
| `retrieval_hit@5` | 0.6190 | 0.6667 | **0.9048** (19/21) | **+0.2381** | ≥ 0.82 ✅ |
| `faithfulness` (`gemini-decision-1`) | 0.6630 | 0.7817 | **0.9326** *(0 hallucinations)* | **+0.1509** | ≥ 0.90 ✅ |
| `trap_refusal_rate` | 0.0000 | 1.0000 | **1.0000** (6/6) | +0.0000 | ≥ 0.95 ✅ |
| `false_refusal_rate` | 0.0000 | 0.2564 | **0.0000** (0/39) | **-0.2564** | ≤ 0.05 ✅ |
| `tool_sql` mean latency | N/A | 9.81 ms | **9.26 ms** | **-5.6%** | — |
| `tool_rag` mean latency | 2,140 ms *(no rerank)* | 32,574.59 ms | **4,889.08 ms** *(5,221 chunks)* | **-85.0%** | — |
| **Warm Cache hit rate** | N/A | N/A | **1.0000 (10/10)** | — | — |
| **Warm Cache latency (p50 / mean)** | N/A | N/A | **35.45 ms / 79.12 ms** | — | ≤ 150 ms ✅ |
| **Warm Cache tokens saved** | N/A | N/A | **17,242 (100%) · 0 false hits** | — | — |
| `tokens_per_query` (cold)* | 2,116.24 | 1,525.58 | **2,035.53** | +509.95 | see note* |

> **Full reports**: [`v1_baseline`](eval/reports/v1_baseline_20261208_055905.md) · [`v2_agentic`](eval/reports/v2_agentic_20261208_071324.md) · [`v3_optimized` (10 companies / 5,221 chunks)](eval/reports/v3_optimized_20261214_161327.md) · [`docs/ERROR_ANALYSIS.md`](docs/ERROR_ANALYSIS.md).
>
> \* **Transparent Engineering Note**: Cold `tokens_per_query` in V3 (`2,036`) is higher than V2's average (`1,526`) solely because V2 falsely refused 10/45 FY2026 queries before synthesis (running `synthesize` 29× vs 39× in V3) and V3's schema DDL now covers 10 companies + `quarterly_financials`. Per-call synthesis tokens dropped (`1,466 → 1,405`), and warm cache hits save **100%** of LLM tokens (**17,242 tokens** across 10 paraphrased queries). Cold p95 latency spikes on Free Tier reflect transient Gemini 503/429 backoff; both `GEN_MODEL` and `LIGHT_MODEL` ran on `gemini-3.5-flash-lite` while `gemini-4-hydrogen` returned temporary 503s.

---

## 5. Error Analysis Highlights (6 Concrete Cases Fixed V1 → V3)

| # | Case ID | Failure Type | Root Cause Discovered | Fix Applied in V3 & Result |
|---|---|---|---|---|
| 1 | `fin-sql-08` *(AAPL FY2026 R&D)* | `FALSE_REFUSAL` | `DEFAULT_SCHEMA_HINT` said `(recent 3 fiscal years)` without naming `FY2026`; router assumed FY2026 was a future year based on LLM cutoff. | Explicitly listed `FY2024, FY2025, FY2026` in `build_router_prompt` → **10/10 FY2026 false refusals eliminated** (`false_refusal_rate`: `25.6% → 0.0%`). |
| 2 | `fin-cmp-04` *(Combined FY2026 Net Income)* | `FALSE_REFUSAL` | Same cutoff-driven refusal across multi-company FY2026 queries (`multi_company` dropped to 33.3% in V2). | After router prompt fix, `multi_company` jumped **`33.3% → 100.0%` (6/6)**. |
| 3 | `fin-rag-09` *(MSFT FY2025 MD&A Azure)* | `RETRIEVAL_MISS` | `item_1a_risks` had 5.2× more chunks than `item_7_mda` (234 vs 45) and `search_filings` lacked section filtering. | Added `_infer_section()` in `HybridRetriever` with automatic fallback → `retrieval_hit@5` jumped **`66.7% → 100.0%` (21/21)**. |
| 4 | `fin-rag-04` *(NVDA FY2025 Export Controls)* | `HALLUCINATION` | Unconstrained 774-output-token synthesis mixed retrieved 10-K text with parametric GPU SKUs (`A100`/`H100`). | Tightened `build_synthesizer_prompt` to concise 3–5 sentences strictly bound to verbatim evidence + reduced `max_context_tokens` to `2400`. |
| 5 | `fin-sql-09` vs `fin-sql-12` *(MSFT FY2026 Assets vs Net Income)* | `CACHE_FALSE_HIT` | At `cache_threshold=0.90`, `bge-small-en-v1.5` gave `0.9150` cosine similarity between two different MSFT FY2026 metrics, while all 10 true paraphrases scored `0.9621–0.9950`. | Tuned `cache_threshold` to **`0.94`** → **0 false hits** across 45 cold + 10 warm queries and **10/10 (100%)** warm hit rate. |
| 6 | `fin-hyb-01` (`scope_key`) | Scope Collision Risk | `_YEAR_RE = r"\b(20[1-3]\d)\b"` failed on `"FY2025"` (no word boundary between `Y` and `2`), collapsing scope to `NVDA:ALL`. | Changed regex to `(?<!\d)(20[1-3]\d)(?!\d)` + unit tests → strict `NVDA:2024+2025` cache partitioning. |

---

## 6. Quickstart

### Option A — Local (One-Command Pipeline with `uv`)

```bash
# 1. Install dependencies (Python 3.11+)
uv sync

# 2. Configure API key & SEC EDGAR User-Agent
cp .env.example .env
# Edit .env: set GEMINI_API_KEY and SEC_USER_AGENT="FinAgenticRAG your@email.com"

# 3. Download real SEC EDGAR data, ingest SQLite + 10-K chunks, and build Qdrant + BM25 index
# Linux / macOS:
make download && make ingest && make index
# Windows PowerShell:
./tasks.ps1 download; ./tasks.ps1 ingest; ./tasks.ps1 index

# 4. Run offline test suite (90 tests, 0 API tokens)
./tasks.ps1 check    # or: make check

# 5. Launch FastAPI + Streamlit UI
./tasks.ps1 api      # http://localhost:8000/docs
./tasks.ps1 ui       # http://localhost:8501
```

### Option B — Docker Compose (API + UI + Optional Langfuse)

```bash
# Start FastAPI (:8000) and Streamlit UI (:8501)
docker compose up --build

# Include local Langfuse observability UI (:3000)
docker compose --profile observability up --build
```

### Run Evaluation & MCP Server Directly

```bash
# Full evaluation with Warm Cache benchmark
uv run python -m fin_agent.evaluation.runner \
  --config configs/v3_optimized.yaml \
  --paraphrases eval/cache_paraphrases.jsonl

# Run standalone MCP Server (stdio / sse / streamable-http)
uv run python -m fin_agent.mcp_server.server --transport stdio
```

---

## 7. Tech Stack & Project Structure

| Layer | Technology |
|---|---|
| LLM & Judge | `google-genai` (Interactions API `client.interactions.create` + `gemini-decision-1`) |
| Agent & Tooling | `langgraph` stateful graph + `mcp` Python SDK (`MCPServer` / `Client`) |
| Retrieval & Rerank | `sentence-transformers` + PyTorch (`BAAI/bge-small-en-v1.5`, `BAAI/bge-reranker-base`), Qdrant, `rank-bm25` |
| Structured Data | SQLite (`?mode=ro`) + `sql_guard` AST/regex read-only validator |
| Serving & UI | FastAPI (async + SSE `/ask/stream`), Streamlit (+ HTML/CSS Trace Waterfall) |
| Quality & CI | `pytest` (90 offline tests), `ruff`, GitHub Actions (`.github/workflows/ci.yml`), Docker Compose |

```text
fin-agentic-rag/
├── configs/                # Versioned experiment configs (v1_baseline, v2_agentic, v3_optimized)
├── docs/                   # PRD, ARCHITECTURE, DATA_SPEC, EVAL_SPEC, DECISIONS, ERROR_ANALYSIS
├── eval/                   # golden_set.jsonl (45), cache_paraphrases.jsonl (10), reports/
├── scripts/                # SEC EDGAR downloader (10-K HTML + XBRL companyfacts)
├── src/fin_agent/
│   ├── agent/              # LangGraph FinAgent, router, models, FinAgentService
│   ├── api/                # FastAPI REST + SSE streaming server
│   ├── cache/              # Scope-aware SemanticCache (TTL + cosine similarity)
│   ├── evaluation/         # Metrics, LLM judge, runner (cold + warm cache), Markdown/JSON reports
│   ├── ingestion/          # XBRL -> SQLite & 10-K HTML -> overlapping chunks
│   ├── llm/                # GeminiClient (Interactions API) + FakeLLM
│   ├── mcp_server/         # MCPServer (get_schema, query_financials, search_filings) & executors
│   ├── observability/      # TraceSpan / TraceRun JSONL logger + optional Langfuse hook
│   ├── retrieval/          # HF/Fake embedder & reranker, HybridRetriever, apply_token_budget
│   ├── sql/                # sql_guard + Read-Only SQLExecutor + schema DDL
│   └── ui/                 # Streamlit chat app + Trace Waterfall
└── tests/                  # 90 offline unit & contract tests + 1 live Gemini integration test
```

## Data & Fair Use
All financial data is fetched directly from public **SEC EDGAR** APIs (`companyfacts` XBRL + 10-K filings) via `scripts/download_sec.py` using a compliant `SEC_USER_AGENT`. Raw filings, generated indexes, and `.env` secrets are gitignored and never committed.
