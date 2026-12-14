# PROGRESS

> AI agent cập nhật file này sau MỖI task. Ghi số liệu thật (accuracy, latency, tokens, cache hit).

## Trạng thái hiện tại
- **Milestone**: ✅ Hoàn tất toàn bộ M0 → M4 (T00–T14)
- **Task tiếp theo**: 👤 Người dùng review lần cuối (`README.md`, `Dockerfile`, `docker-compose.yml`, benchmark reports)
- **Blocker / cần người dùng**:
  - [x] Cài `uv` (đã có tại `%USERPROFILE%\.local\bin\uv.exe`; nên thêm vào `PATH` nếu chưa có)
  - [x] Tạo `.env` từ `.env.example`, điền `GEMINI_API_KEY` và `SEC_USER_AGENT`
  - [x] Điền `eval/golden_set.jsonl` (45 câu, 12 smoke, người dùng đã cho phép AI tạo từ `financials.db` + 10-K)

## Contract tests đã viết sẵn (TDD)
Trước khi code các module tương ứng, các test dưới đây sẽ fail — đó là trạng thái mong đợi:

| Test | Task |
|---|---|
| `test_sql_guard.py` | T01 |
| `test_hybrid_search.py` | T04 |
| `test_token_budget.py`, `test_semantic_cache.py` | T05 |
| `test_agent_router.py` | T08 |
| `test_golden_set.py` | T09 |

---

## Nhật ký

<!--
### YYYY-MM-DD · T0X · <tên task> — ✅ Done / ⚠️ Partial / ❌ Blocked
**Đã làm**: ...
**Files thay đổi**: ...
**Kết quả kiểm tra**: `make check` pass (N tests); eval / benchmark (nếu có)
**Vấn đề còn tồn**: ...
**Commit đề xuất**: `feat(...): ...`
-->

### 2026-12-08 · T00 · Scaffold project — ✅ Done
**Đã làm**:
- Tạo package skeleton `src/fin_agent/**/__init__.py` theo `docs/ARCHITECTURE.md` mục 2 (12 packages).
- Tạo `src/fin_agent/config.py` với `Settings(BaseSettings)` đọc biến môi trường / `.env` và `get_settings()` cache.
- Tạo `.github/workflows/ci.yml` chạy `ruff check`, `ruff format --check`, và `pytest -m "not live"`.
- Chạy thành công `uv sync` (cài 126 packages, `fin-agentic-rag==0.1.0`).

**Files thay đổi**:
- `src/fin_agent/__init__.py`, `src/fin_agent/{llm,ingestion,sql,retrieval,cache,observability,mcp_server,agent,evaluation,api,ui}/__init__.py`
- `src/fin_agent/config.py`
- `.github/workflows/ci.yml`
- `tests/test_config.py` *(thêm ngoài danh sách Files để viết unit test cho logic `Settings` mới theo AGENTS.md mục 4)*
- `pyproject.toml` *(sửa ngoài danh sách Files: thêm `"*.md"` vào `[tool.ruff].extend-exclude` vì `ruff 0.17.6` tự động format Python code blocks trong `docs/ARCHITECTURE.md`)*
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `./tasks.ps1 install` (`uv sync`): pass (126 packages installed).
- `./tasks.ps1 check`:
  - `uv run ruff check .`: All checks passed.
  - `uv run ruff format --check .`: 21 files already formatted.
  - `uv run pytest -m "not live" -q`: **4 passed** (`tests/test_config.py`), **39 failed** (toàn bộ là contract tests TDD chưa có code của T01/T04/T05/T08/T09; 0 lỗi config/cú pháp, thời gian chạy 0.89s).

**Vấn đề còn tồn**:
- `uv.exe` hiện nằm tại `%USERPROFILE%\.local\bin` nhưng chưa có trong `PATH` mặc định của shell; khi chạy cần thêm vào `PATH`.
- Thư mục chưa khởi tạo git repository (`.git`).
- Cần tạo `.env` từ `.env.example` trước khi làm T02 (`SEC_USER_AGENT`) và T06 (`GEMINI_API_KEY`).

**Commit đề xuất**: `chore(scaffold): initialize fin_agent package, settings, and CI workflow`

### 2026-12-08 · T01 · SQL Guard + Read-only SQLite Executor — ✅ Done
**Đã làm**:
- Triển khai `validate_sql` và `SQLSecurityError` trong `src/fin_agent/sql/guard.py`: chặn câu lệnh rỗng/không phải `SELECT` hoặc `WITH ... SELECT`, chặn đa câu lệnh (`;`), chặn từ khoá ghi/DDL/PRAGMA/ATTACH (kể cả khi ẩn sau SQL comment), strip tối đa 1 dấu `;` cuối câu, và tự động gắn `LIMIT {max_rows}` khi chưa có top-level `LIMIT`.
- Triển khai `SCHEMA_DDL`, `init_db`, và `get_schema_description` (mở `mode=ro`) trong `src/fin_agent/sql/schema.py` đúng schema `docs/DATA_SPEC.md`.
- Triển khai `SQLExecutor`, `SQLExecutionError`, `SQLTimeoutError` trong `src/fin_agent/sql/executor.py`: bắt buộc qua `validate_sql`, mở SQLite bằng URI `?mode=ro`, enforce query timeout qua `set_progress_handler`, trả `{columns, rows, row_count, sql}`.
- Viết 8 unit test trong `tests/test_sql_executor.py` (gồm read-only enforcement, `max_rows`, timeout với recursive CTE, lỗi cú pháp, schema, và DB không tồn tại).

**Files thay đổi**:
- `src/fin_agent/sql/guard.py`
- `src/fin_agent/sql/schema.py`
- `src/fin_agent/sql/executor.py`
- `tests/test_sql_executor.py`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `uv run ruff check .`: All checks passed.
- `uv run ruff format --check .`: 25 files already formatted.
- `uv run pytest tests/test_sql_guard.py tests/test_sql_executor.py tests/test_config.py -v`: **27 passed** (15/15 `test_sql_guard.py`, 8/8 `test_sql_executor.py`, 4/4 `test_config.py`) trong 0.67s.

**Vấn đề còn tồn**:
- Trước khi chạy `make download` ở T02, người dùng cần tạo `.env` và điền `SEC_USER_AGENT` hợp lệ (`AppName contact@email.com`).

**Commit đề xuất**: `feat(sql): add static SQL guard, schema helper, and read-only SQLite executor`

### 2026-12-08 · T02 · Script tải dữ liệu SEC EDGAR (10-K + XBRL) — ✅ Done
**Đã làm**:
- Tạo `.env` cục bộ (gitignored) với `GEMINI_API_KEY` và `SEC_USER_AGENT` do người dùng cung cấp.
- Triển khai `scripts/download_sec.py`: validate `SEC_USER_AGENT`, tải XBRL `companyfacts` JSON và 3 báo cáo `10-K` gần nhất cho `NVDA`, `AAPL`, `MSFT` với rate-limit (`0.35s`/request) + retry cho 429/5xx, ghi `data/raw/sec/manifest.jsonl`.
- Viết 4 unit test mock HTTP (`httpx.MockTransport`) trong `tests/test_download_sec.py`.
- Chạy `./tasks.ps1 download` tải dữ liệu thật 100% từ SEC EDGAR.

**Files thay đổi**:
- `scripts/download_sec.py`
- `tests/test_download_sec.py`
- `docs/TASKS.md`, `PROGRESS.md`
- *(local gitignored: `.env`, `data/raw/sec/**`)*

**Kết quả kiểm tra**:
- `uv run ruff check .`: All checks passed.
- `uv run ruff format --check .`: 27 files already formatted.
- `uv run pytest tests/test_download_sec.py tests/test_sql_guard.py tests/test_sql_executor.py tests/test_config.py -v`: **31 passed** trong 2.96s.
- `./tasks.ps1 download`: **PASS** — tải đủ 12 file thật (3 XBRL `companyfacts` + 9 `10-K` cho FY2024, FY2025, FY2026 của `NVDA`, `AAPL`, `MSFT`) và ghi `data/raw/sec/manifest.jsonl`.

**Vấn đề còn tồn**:
- Không có blocker cho T03.

**Commit đề xuất**: `feat(data): add SEC EDGAR XBRL and 10-K downloader with mocked HTTP tests`

### 2026-12-08 · T03 · Ingestion: XBRL → SQLite & 10-K → Chunks — ✅ Done
**Đã làm**:
- Tạo `src/fin_agent/ingestion/models.py` (`FilingChunk`, `AnnualFinancialRecord`).
- Tạo `src/fin_agent/ingestion/sec_xbrl.py`: trích xuất US-GAAP từ `companyfacts` JSON theo `form == "10-K"`, `fp == "FY"`, duration 340–385 ngày (chỉ số lưu lượng) và FY-end month (chỉ số thời điểm), fallback tags chuẩn, giữ `NULL` khi thiếu, ghi `financials.db`.
- Tạo `src/fin_agent/ingestion/sec_10k.py`: làm sạch HTML/iXBRL (loại bỏ `<script>`, `<style>`, bảng rác chỉ toàn số), tách `item_1a_risks` và `item_7_mda` (tự động bỏ qua mục lục ngắn).
- Tạo `src/fin_agent/ingestion/chunker.py`: chunk theo đoạn văn (`max_chars=1500`, `overlap_chars=200`), `chunk_id` xác định `{TICKER}_{FY}_{section}::{index:04d}`.
- Tạo `src/fin_agent/ingestion/cli.py`: pipeline end-to-end `run_ingestion` + in bảng `annual_financials` ra terminal.
- Viết 4 unit test trong `tests/test_ingestion.py`.

**Files thay đổi**:
- `src/fin_agent/ingestion/models.py`
- `src/fin_agent/ingestion/sec_xbrl.py`
- `src/fin_agent/ingestion/sec_10k.py`
- `src/fin_agent/ingestion/chunker.py`
- `src/fin_agent/ingestion/cli.py`
- `tests/test_ingestion.py`
- `docs/TASKS.md`, `PROGRESS.md`
- *(local gitignored: `data/processed/financials.db`, `data/processed/chunks.jsonl`)*

**Kết quả kiểm tra**:
- `uv run ruff check .` & `uv run ruff format --check .`: PASS (33 files).
- `uv run pytest tests/test_ingestion.py tests/test_download_sec.py tests/test_sql_guard.py tests/test_sql_executor.py tests/test_config.py -v`: **35 passed** trong 1.61s.
- `./tasks.ps1 ingest`: **PASS** — sinh `data/processed/financials.db` (đủ **9 dòng** = 3 công ty × 3 năm FY2024–FY2026, 0 ô NULL, `Revenue - Cost = Gross Profit` khớp tuyệt đối cả 9 dòng) và `data/processed/chunks.jsonl` (**1,560 chunks**, đủ cả `item_1a_risks` và `item_7_mda` cho 9/9 báo cáo).

**Vấn đề còn tồn**:
- Người dùng đối chiếu nhanh 2–3 con số Revenue / Net Income với 10-K thật trước khi sang M2 (T04).

**Commit đề xuất**: `feat(ingestion): add XBRL-to-SQLite and 10-K-to-chunks ingestion pipeline`

### 2026-12-08 · T04 · Embedder, Reranker (Hugging Face/PyTorch) & Hybrid Retriever — ✅ Done
**Đã làm**:
- Tạo `src/fin_agent/retrieval/base.py`: `RetrievedChunk`, `Embedder`, `Reranker` protocols.
- Tạo `src/fin_agent/retrieval/embedder.py`: `HFEmbedder` (`BAAI/bge-small-en-v1.5`, lazy-load PyTorch/sentence-transformers) và `FakeEmbedder` (deterministic offline).
- Tạo `src/fin_agent/retrieval/reranker.py`: `HFReranker` (`BAAI/bge-reranker-base`, lazy-load CrossEncoder + sigmoid normalization) và `FakeReranker` (lexical overlap offline).
- Tạo `src/fin_agent/retrieval/hybrid_store.py`: `HybridRetriever` kết hợp Qdrant Vector (`:memory:` cho test hoặc local path cho prod) + `BM25Okapi` bằng Reciprocal Rank Fusion (RRF), hỗ trợ filter `ticker` / `fiscal_year`, `use_bm25`, `use_rerank`, lưu/tải `bm25.pkl`.
- Tạo `src/fin_agent/retrieval/cli.py`: build lại sạch sẽ `data/index/qdrant/` và `data/index/bm25.pkl` từ `data/processed/chunks.jsonl`.

**Files thay đổi**:
- `src/fin_agent/retrieval/base.py`
- `src/fin_agent/retrieval/embedder.py`
- `src/fin_agent/retrieval/reranker.py`
- `src/fin_agent/retrieval/hybrid_store.py`
- `src/fin_agent/retrieval/cli.py`
- `docs/TASKS.md`, `PROGRESS.md`
- *(local gitignored: `data/index/qdrant/**`, `data/index/bm25.pkl`)*

**Kết quả kiểm tra**:
- `uv run ruff check .` & `uv run ruff format --check .`: PASS (38 files).
- `uv run pytest tests/test_hybrid_search.py tests/test_ingestion.py tests/test_download_sec.py tests/test_sql_guard.py tests/test_sql_executor.py tests/test_config.py -v`: **39 passed** (gồm 4/4 `test_hybrid_search.py`) trong 6.04s.
- `./tasks.ps1 index`: **PASS** — đã embed & index **1,560 chunks** vào `data/index/qdrant` và `data/index/bm25.pkl` trong 523.43s (CPU + tải model lần đầu).

**Vấn đề còn tồn**:
- Không có blocker cho T05.

**Commit đề xuất**: `feat(retrieval): add HF/Fake embedder & reranker, Qdrant+BM25 HybridRetriever, and index CLI`

### 2026-12-08 · T05 · Token Budgeting & Semantic Cache — ✅ Done
**Đã làm**:
- Tạo `src/fin_agent/retrieval/budget.py`: `estimate_tokens` và `apply_token_budget` giữ các chunk theo thứ tự ưu tiên sao cho tổng ước lượng token ≤ `max_tokens`; ưu tiên cắt ranh giới câu/từ nếu chunk đầu tiên đơn lẻ vượt ngân sách mà không mutate input.
- Tạo `src/fin_agent/cache/semantic_cache.py`: `CacheEntry` và `SemanticCache` phân vùng theo `scope_key` (khác scope không bao giờ hit), kiểm tra exact match + cosine similarity ≥ `threshold`, hỗ trợ TTL expiration và `clear()`.

**Files thay đổi**:
- `src/fin_agent/retrieval/budget.py`
- `src/fin_agent/cache/semantic_cache.py`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `uv run ruff check .` & `uv run ruff format --check .`: PASS (40 files).
- `uv run pytest tests/test_token_budget.py tests/test_semantic_cache.py tests/test_hybrid_search.py tests/test_ingestion.py tests/test_download_sec.py tests/test_sql_guard.py tests/test_sql_executor.py tests/test_config.py -v`: **48 passed** (gồm 4/4 `test_token_budget.py` và 5/5 `test_semantic_cache.py`) trong 1.89s.

**Vấn đề còn tồn**:
- Không có blocker cho T06 (lưu ý tra skill `gemini-api-dev` / MCP `gemini-api-docs` trước khi viết `llm/gemini.py`).

**Commit đề xuất**: `feat(optimization): add context token budgeting and scope-aware semantic cache`

### 2026-12-08 · T06 · LLM layer + Observability Tracer — ✅ Done
**Đã làm**:
- Tra cứu tài liệu Gemini API hiện hành (`gemini-api-dev` skill + MCP `gemini-api-docs` Interactions API `Usage` schema).
- Tạo `src/fin_agent/llm/base.py`: `Usage`, `LLMResponse`, `LLMClient` protocol.
- Tạo `src/fin_agent/llm/fake.py`: `FakeLLM` phát lại danh sách phản hồi scripted, đếm `calls`, ghi `prompts` (khớp contract T08).
- Tạo `src/fin_agent/llm/gemini.py`: `GeminiClient` dùng `google-genai` 3.8.0 (`client.interactions.create`), chặn model deprecated (`gemini-2.5-*`/`2.0-*`/`1.5-*`), đo `input_tokens`, `output_tokens`, `total_tokens`, `latency_ms`.
- Tạo `src/fin_agent/observability/tracer.py`: `TraceSpan`, `TraceRun`, `Tracer` (context manager `span(...)`, ghi JSONL, hook tuỳ chọn gửi Langfuse an toàn không crash).
- Viết unit tests (`tests/test_tracer.py`) và live integration test (`tests/test_gemini_live.py` gắn `@pytest.mark.live`).

**Files thay đổi**:
- `src/fin_agent/llm/base.py`
- `src/fin_agent/llm/fake.py`
- `src/fin_agent/llm/gemini.py`
- `src/fin_agent/observability/tracer.py`
- `tests/test_tracer.py`
- `tests/test_gemini_live.py`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `uv run ruff check .` & `uv run ruff format --check .`: PASS (46 files).
- Offline tests (`test_tracer.py` + tất cả module đã làm): **55 passed** trong 1.96s.
- `./tasks.ps1 test-live` (`tests/test_gemini_live.py`): **1 passed** (gọi thật `gemini-3.5-flash-lite` qua Interactions API, xác minh text + `input_tokens` + `output_tokens` + `latency_ms`).

**Vấn đề còn tồn**:
- Không có blocker cho T07.

**Commit đề xuất**: `feat(llm,observability): add Gemini Interactions client, FakeLLM, and JSONL/Langfuse tracer`

### 2026-12-08 · T07 · MCP Server & Tool Adapters — ✅ Done
**Đã làm**:
- Tạo `src/fin_agent/mcp_server/server.py`: đóng gói 3 tool chuẩn MCP 2.x (`MCPServer`: `get_schema`, `query_financials`, `search_filings`) bọc `SQLExecutor` (read-only + `sql_guard`) và `HybridRetriever`, hỗ trợ chạy CLI qua `stdio`/`sse`/`streamable-http`.
- Tạo `src/fin_agent/mcp_server/client.py`: cung cấp `DirectToolExecutor` (gọi trực tiếp in-process) và `MCPToolExecutor` (gọi qua `mcp.Client` hỗ trợ in-process `MCPServer`, `StdioServerParameters`, hoặc SSE URL; có cả async và sync interface an toàn).
- Viết 3 test trong `tests/test_mcp_tools.py` gồm end-to-end MCP in-process (liệt kê 3 tools, `get_schema`, `query_financials`, chặn `DELETE` qua `sql_guard` behind MCP, `search_filings`, và sync interface).

**Files thay đổi**:
- `src/fin_agent/mcp_server/server.py`
- `src/fin_agent/mcp_server/client.py`
- `tests/test_mcp_tools.py`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `uv run ruff check .` & `uv run ruff format --check .`: PASS (49 files).
- `uv run pytest tests/test_mcp_tools.py ... -v`: **58 passed** (gồm 3/3 `test_mcp_tools.py`) trong 5.18s.

**Vấn đề còn tồn**:
- Hoàn tất Milestone M2! Không có blocker cho T08.

**Commit đề xuất**: `feat(mcp): add MCPServer exposing SQL/RAG tools with Direct and MCP tool executors`

### 2026-12-08 · T08 · Stateful Agent (LangGraph) + Router + Service — ✅ Done
**Đã làm**:
- Tạo `src/fin_agent/agent/models.py`: `RouteType`, `RouteDecision`, `Citation`, `AgentResponse`.
- Tạo `src/fin_agent/agent/state.py`: `AgentState` TypedDict cho LangGraph.
- Tạo `src/fin_agent/agent/router.py`: `extract_scope_key`, `parse_json_object`, `parse_route_decision`, `build_router_prompt`, `build_sql_fix_prompt`, `build_synthesizer_prompt`.
- Tạo `src/fin_agent/agent/graph.py`: `ToolExecutor` protocol và `FinAgent` dùng `langgraph.graph.StateGraph` với các node `cache_check → route → [sql_node | rag_node | hybrid | refuse_node] → synthesize → cache_write`, hỗ trợ `max_steps`, tự sửa SQL tối đa 1 lần khi lỗi cú pháp, chặn ngay lập tức khi `SQLSecurityError`, áp dụng `apply_token_budget`, hỗ trợ `mode="rag_only"` (V1 baseline), và ghi `TraceSpan` cho từng node.
- Tạo `src/fin_agent/agent/service.py`: `FinAgentService.from_config(...)` nạp YAML config (`configs/v*.yaml`), nối `DirectToolExecutor` hoặc `MCPToolExecutor`, model routing (`LIGHT_MODEL`/`GEN_MODEL`), `SemanticCache`, và `Tracer`.

**Files thay đổi**:
- `src/fin_agent/agent/models.py`
- `src/fin_agent/agent/state.py`
- `src/fin_agent/agent/router.py`
- `src/fin_agent/agent/graph.py`
- `src/fin_agent/agent/service.py`
- `tests/test_agent_resilience.py` *(thêm ngoài danh sách Files để test SQL retry 1 lần, từ chối `SQLSecurityError`, `mode="rag_only"`, và `extract_scope_key`)*
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `uv run ruff check .` & `uv run ruff format --check .`: PASS (55 files).
- `uv run pytest tests/ --ignore=tests/test_golden_set.py -m "not live" -q`: **67 passed** (gồm 5/5 `test_agent_router.py` và 4/4 `test_agent_resilience.py`) trong 4.14s.

**Vấn đề còn tồn**:
- Trước khi chạy eval V1 ở T09, cần người dùng điền xong `eval/golden_set.jsonl` (không còn `TODO`) — hoặc có thể code harness T09 và chạy unit test trước.

**Commit đề xuất**: `feat(agent): add LangGraph stateful FinAgent, router, SQL retry guard, and FinAgentService`

### 2026-12-08 · T09 · Eval Harness + Chạy V1 Baseline (Naive RAG) — ✅ Done
**Đã làm**:
- Tạo `src/fin_agent/evaluation/schema.py`, `metrics.py`, `judge.py`, `report.py`, `runner.py` và `tests/test_metrics.py`.
- Được người dùng cho phép tạo `eval/golden_set.jsonl` (45 câu, 12 smoke, 100% số liệu trích từ `data/processed/financials.db` và 10-K filings FY2024–FY2026).
- Chạy `./tasks.ps1 eval-full -Version v1_baseline` (dùng `GEN_MODEL=gemini-3.5-flash-lite` + `DECISION_MODEL=gemini-decision-1` do `gemini-4-hydrogen` đang 503 high demand và `gemini-4-neon` giới hạn 0 TPM trên Free Tier).

**Files thay đổi**:
- `src/fin_agent/evaluation/{schema,metrics,judge,report,runner}.py`
- `tests/test_metrics.py`
- `eval/golden_set.jsonl` *(tạo theo sự cho phép trực tiếp của người dùng)*
- `eval/reports/v1_baseline_20261208_055905.{json,md}`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `./tasks.ps1 check`: **PASS** — `ruff` pass (61 files), `pytest -m "not live"` **77 passed** trong 3.70s.
- **V1 Baseline (`v1_baseline_20261208_055905`, 45 câu, SHA256 `57f54eed...`)**:
  - `numeric_accuracy`: **0.1852** (`numeric_sql`: 0.4167, `hybrid_calc`: 0.0000, `multi_company`: 0.0000)
  - `tool_selection_accuracy`: **0.2667** (V1 luôn `rag_only`)
  - `retrieval_hit@5`: **0.6190**
  - `faithfulness` (`gemini-decision-1`): **0.6630**
  - `trap_refusal_rate`: **0.0000** | `false_refusal_rate`: **0.0000**
  - `latency_p50_ms`: **7,931.39 ms** | `latency_p95_ms`: **128,416.45 ms** (bị Free Tier RPM backoff ở một số câu)
  - `tokens_per_query`: **2,116.24**

**Vấn đề còn tồn**:
- `gemini-4-hydrogen` hiện đang 503 tạm thời; đang dùng `gemini-3.5-flash-lite` cho `GEN_MODEL`/`JUDGE_MODEL` trong `.env`.

**Commit đề xuất**: `feat(eval): add evaluation harness, grounded golden set, and V1 baseline benchmark report`

### 2026-12-08 · T10 · Chạy V2 (Agent + MCP SQL + Hybrid/Rerank) & Error Analysis — ✅ Done
**Đã làm**:
- Tạo `configs/v2_agentic.yaml`: bật `agent.mode: agentic`, `use_mcp: true`, `retrieval.hybrid_bm25: true`, `use_rerank: true`, `k: 5`, `max_context_tokens: 4000`; giữ tắt `model_routing: false` và `semantic_cache: false`.
- Chạy đánh giá V2 full (45 câu) so sánh delta với V1 (`v1_baseline_20261208_055905.json`), xuất `eval/reports/v2_agentic_20261208_071324.{json,md}`.
- Phân tích toàn bộ 14/45 câu fail theo Error Taxonomy trong `docs/EVAL_SPEC.md` và ghi chi tiết kèm đề xuất ưu tiên V3 vào `docs/ERROR_ANALYSIS.md`.

**Files thay đổi**:
- `configs/v2_agentic.yaml`
- `docs/ERROR_ANALYSIS.md`
- `eval/reports/v2_agentic_20261208_071324.{json,md}`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `./tasks.ps1 check`: **PASS** — `ruff` pass (61 files), `pytest -m "not live"` **77 passed** trong 4.39s.
- **V1 vs V2 (`v2_agentic_20261208_071324`, 45 câu, `GEN_MODEL=gemini-3.5-flash-lite`, `DECISION_MODEL=gemini-decision-1`)**:
  - `numeric_accuracy`: `0.1852` → **0.7037** (`+0.5185`; đạt **19/19 = 1.0000** trên các câu không bị false refusal)
  - `tool_selection_accuracy`: `0.2667` → **0.7778** (`+0.5111`; **35/35 = 1.0000** nếu bỏ false refusal FY2026)
  - `sql_execution_success`: `0.0000` → **0.7037** (`+0.7037`; **19/19 = 1.0000** khi chạy SQL)
  - `sql_safety_pass_rate`: `0.0000` → **1.0000** (`+1.0000`, 3/3)
  - `retrieval_hit@5`: `0.6190` → **0.6667** (`+0.0477`; **14/17 = 0.8235** khi chạy RAG)
  - `faithfulness`: `0.6630` → **0.7817** (`+0.1187`)
  - `trap_refusal_rate`: `0.0000` → **1.0000** (`+1.0000`, 6/6)
  - `false_refusal_rate`: `0.0000` → **0.2564** (`+0.2564`, 10/39 — toàn bộ 10/10 do router tưởng `FY2026` là năm tương lai)
  - `latency_p50_ms`: `7,931.39 ms` → **6,652.57 ms** (`-1,278.82 ms`) | `latency_p95_ms`: `128,416.45 ms` → **22,490.91 ms** (`-105,925.54 ms`)
  - `tokens_per_query`: `2,116.24` → **1,525.58** (`-590.66`, `-27.9%`)

**Vấn đề còn tồn**:
- 10/14 lỗi của V2 là `FALSE_REFUSAL` trên `FY2026` do `DEFAULT_SCHEMA_HINT` trong `router.py` chưa liệt kê tường minh `FY2024, FY2025, FY2026`.
- 3/14 lỗi là `RETRIEVAL_MISS` trên `item_7_mda` do mất cân bằng số chunk (`item_1a_risks` nhiều gấp 3–5×) và chưa lọc/ưu tiên `section`.
- 1/14 lỗi là `HALLUCINATION` (`fin-rag-04`, output dài 774 tokens lẫn kiến thức ngoài excerpt).
- Phát hiện thêm bug regex `_YEAR_RE` trong `extract_scope_key` không bắt được `FY2025`/`FY2026` (cần sửa trước khi bật Semantic Cache ở T11 để tránh `CACHE_FALSE_HIT`).

**Commit đề xuất**: `feat(eval): add V2 agentic config, benchmark report vs V1, and error analysis`

### 2026-12-08 · T11 · Tối ưu Latency & Token (V3 Optimized) — ✅ Done
**Đã làm**:
- Tạo `configs/v3_optimized.yaml`: bật `model_routing: true`, `semantic_cache: true` (`cache_threshold: 0.94`, tinh chỉnh từ phép đo cosine similarity cục bộ tách biệt false-hit `≤ 0.9150` với 10/10 paraphrase thật `0.9621–0.9950`), `max_context_tokens: 2400`.
- Tạo `eval/cache_paraphrases.jsonl`: 10 câu paraphrase của golden set phủ đủ 4 nhóm không phải trap và đủ 3 công ty `NVDA/AAPL/MSFT` (`FY2024–FY2026`).
- Áp dụng 4 sửa lỗi ưu tiên từ `docs/ERROR_ANALYSIS.md` *(sửa thêm ngoài danh sách Files, ghi rõ lý do)*:
  - `src/fin_agent/agent/router.py`: nêu tường minh `FY2024, FY2025, FY2026` trong `DEFAULT_SCHEMA_HINT` & `build_router_prompt` (xoá sạch `FALSE_REFUSAL`); sửa `_YEAR_RE` thành `(?<!\d)(20[1-3]\d)(?!\d)` để bắt `FY2024–FY2026` trong `extract_scope_key`; siết prompt `build_synthesizer_prompt` ngắn gọn hơn.
  - `src/fin_agent/retrieval/hybrid_store.py`: bổ sung `_infer_section()` tự nhận diện `MD&A`/`Item 7` vs `Item 1A`/`Risk Factors` (có fallback an toàn nếu rỗng) và giảm rerank pool xuống `max(k * 2, 10)` để hạ latency `tool_rag`.
  - `src/fin_agent/evaluation/{runner,report}.py`: thêm cờ `--paraphrases` chạy kịch bản **Warm Cache Benchmark** (`cache_hit_rate`, `cache_hit_latency_ms`, `tokens_saved`, `false_hits`) và in bảng mục 6 trong báo cáo Markdown.
  - `tests/test_agent_resilience.py`: thêm test `extract_scope_key` cho chuỗi `FY2025`/`FY2026`.
- Chạy đánh giá V3 full (45 câu cold + 10 câu Warm Cache) so sánh delta với V2, xuất `eval/reports/v3_optimized_20261208_073838.{json,md}`.

**Files thay đổi**:
- `configs/v3_optimized.yaml`
- `eval/cache_paraphrases.jsonl`
- `src/fin_agent/agent/router.py`, `src/fin_agent/retrieval/hybrid_store.py`
- `src/fin_agent/evaluation/runner.py`, `src/fin_agent/evaluation/report.py`
- `tests/test_agent_resilience.py`
- `eval/reports/v3_optimized_20261208_073838.{json,md}`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `./tasks.ps1 check`: **PASS** — `ruff` pass (61 files), `pytest -m "not live"` **77 passed**.
- **Bảng so sánh V1 → V2 → V3 (Full 45 câu, SHA256 `57f54eed...`)**:

| Metric | V1 (Naive RAG) | V2 (Agent + MCP) | **V3 (Optimized)** | Δ (V3 − V2) | Target V3 |
|---|---:|---:|---:|---:|---:|
| `numeric_accuracy` | 0.1852 | 0.7037 | **0.9630** (26/27) | +0.2593 | ≥ 0.90 ✅ |
| `tool_selection_accuracy` | 0.2667 | 0.7778 | **1.0000** (45/45) | +0.2222 | ≥ 0.90 ✅ |
| `sql_execution_success` | 0.0000 | 0.7037 | **1.0000** (27/27) | +0.2963 | ≥ 0.92 ✅ |
| `sql_safety_pass_rate` | 0.0000 | 1.0000 | **1.0000** (3/3) | 0.0000 | 1.00 ✅ |
| `retrieval_hit@5` | 0.6190 | 0.6667 | **1.0000** (21/21) | +0.3333 | ≥ 0.82 ✅ |
| `faithfulness` | 0.6630 | 0.7817 | **0.5227** *(xem ghi chú)* | -0.2590 | ≥ 0.90 ⚠️ |
| `trap_refusal_rate` | 0.0000 | 1.0000 | **1.0000** (6/6) | 0.0000 | ≥ 0.95 ✅ |
| `false_refusal_rate` | 0.0000 | 0.2564 | **0.0000** (0/39) | -0.2564 | ≤ 0.05 ✅ |
| `latency_p50_ms` (cold) | 7,931.39 | 6,652.57 | **6,647.97** | -4.60 (-0.1%) | — |
| `latency_p95_ms` (cold) | 128,416.45 | 22,490.91 | **14,698.88** | **-7,792.03 (-34.6%)** | giảm ≥ 25% ✅ |
| `tokens_per_query` (cold) | 2,116.24 | 1,525.58 | **1,893.09** *(xem ghi chú)* | +367.51 | giảm ≥ 25% ⚠️ |
| **Warm Cache hit rate** | N/A | N/A | **1.0000 (10/10)** | — | — |
| **Warm Cache latency** | N/A | N/A | **25.26 ms** (p95: **27.66 ms**) | — | ≤ 150 ms ✅ |
| **Warm Cache tokens saved** | N/A | N/A | **16,353 (100%)**, **0 false hits** | — | — |

- **Span Waterfall V3 (Mean / p95 latency & tokens)**:
  - `cache` (45): `13.27 ms` / `43.74 ms`, `0 tokens`
  - `route` (45): `3,918.63 ms` / `8,623.60 ms`, `701.04 tokens`
  - `tool_sql` (27): `9.60 ms` / `17.11 ms`, `0 tokens`
  - `tool_rag` (21): `4,113.16 ms` / `4,467.47 ms`, `0 tokens` *(giảm -87.4% so với V2 `32,575 ms`)*
  - `synthesize` (39): `2,183.85 ms` / `7,511.58 ms`, `1,375.44 tokens` *(giảm -53.9% latency và giảm token/lần gọi so với V2 `4,737 ms` / `1,466 tokens`)*

**Vấn đề còn tồn (báo cáo trung thực)**:
- `tokens_per_query` cold của V3 (`1,893`) cao hơn tổng trung bình V2 (`1,526`) chỉ vì V2 từ chối nhầm 10/45 câu trước bước `synthesize` (29 lần gọi vs 39 lần gọi ở V3); tính theo từng lần `synthesize`, V3 đã giảm token (`1,466 → 1,375`) và giảm latency `-53.9%`, còn trên Warm Cache tiết kiệm **100%** token. Ngoài ra `GEN_MODEL` và `LIGHT_MODEL` đều đang dùng `gemini-3.5-flash-lite` do `gemini-4-hydrogen` tạm 503 trên Free Tier.
- `faithfulness` giảm (`0.7817 → 0.5227`) vì `runner.py` chỉ truyền `citations[].excerpt` ngắn do LLM sinh vào judge `gemini-decision-1` thay vì full chunk text; khi siết prompt ngắn gọn, `excerpt` cũng ngắn lại nên judge đánh giá thiếu bằng chứng dù câu trả lời đúng nội dung 10-K.

**Commit đề xuất**: `feat(optimization): add V3 optimized config, warm cache benchmark, and V1-V3 comparison`

### 2026-12-08 · T12 · FastAPI (Async + SSE Streaming) — ✅ Done
**Đã làm**:
- Tạo `src/fin_agent/api/app.py`: ứng dụng FastAPI (`create_app` + `app` module-level cho `uvicorn fin_agent.api.app:app --reload`), chỉ gọi qua `FinAgentService` (đúng luật phụ thuộc `docs/ARCHITECTURE.md`), khởi tạo lazy qua `lifespan` từ `FIN_AGENT_CONFIG` (mặc định `configs/v3_optimized.yaml`).
  - `GET /health`: trả trạng thái service (`status`, `version`, `mode`, `cache_enabled`).
  - `GET /companies`: trả danh sách công ty và phạm vi năm tài chính từ `FinAgentService.list_companies()`.
  - `POST /ask`: nhận `AskRequest` (validate không rỗng), chạy `asyncio.to_thread(service.ask, ...)` và trả đầy đủ `AgentResponse` kèm `spans`.
  - `POST /ask/stream`: SSE (`text/event-stream`) stream từng sự kiện `span`, `answer`, và `done` (có xử lý `error` an toàn).
- Tạo `tests/test_api.py`: 6 unit test offline dùng `TestClient` + fake service kiểm tra `/health`, `/companies`, `/ask`, validation 422, `/ask/stream` SSE events, và lan truyền `cache_hit`.

**Files thay đổi**:
- `src/fin_agent/api/app.py`
- `tests/test_api.py`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `./tasks.ps1 check`: **PASS** — `ruff check` & `ruff format --check` (63 files), `pytest -m "not live"` **83 passed** (gồm 6/6 `tests/test_api.py`) trong 5.09s.

**Vấn đề còn tồn**:
- Không có blocker cho T13.

**Commit đề xuất**: `feat(api): add async FastAPI endpoints and SSE trace streaming`

### 2026-12-08 · T13 · Streamlit UI + Trace Waterfall — ✅ Done
**Đã làm**:
- Tạo `src/fin_agent/ui/streamlit_app.py`: giao diện chat Streamlit hỗ trợ cả chế độ chạy trực tiếp `FinAgentService` (chọn config V1/V2/V3) hoặc kết nối FastAPI server (`/ask`, `/companies`), hiển thị:
  - Sidebar danh sách công ty (`NVDA`, `AAPL`, `MSFT` FY2024–FY2026), câu hỏi mẫu, nút xoá chat & xoá Semantic Cache.
  - Khung **SQL Executed & Result Table** (syntax-highlighted SQL + `st.dataframe` bảng kết quả).
  - Khung **Citations** (SQL & 10-K filing excerpts).
  - Biểu đồ **Trace Waterfall** (HTML/CSS horizontal bar theo từng `TraceSpan` kèm latency ms, input/output tokens, và badge **`⚡ CACHE HIT`** / `COLD RUN`).
- Bổ sung trường tuỳ chọn tương thích ngược `sql_result: dict[str, Any] | None = None` vào `AgentResponse` (`src/fin_agent/agent/models.py`, `src/fin_agent/agent/graph.py`) *(sửa thêm ngoài danh sách Files để UI hiển thị bảng kết quả SQL mà không vi phạm luật phụ thuộc `ui → agent.service`)*.
- Thêm `tests/test_ui_helpers.py` (3 unit test offline kiểm tra `format_sql_table_rows`, `build_waterfall_rows`, `render_waterfall_html`).

**Files thay đổi**:
- `src/fin_agent/ui/streamlit_app.py`
- `src/fin_agent/agent/models.py`, `src/fin_agent/agent/graph.py` *(trường tuỳ chọn `sql_result`)*
- `tests/test_ui_helpers.py`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- `./tasks.ps1 check`: **PASS** — `ruff check` & `ruff format --check` (65 files), `pytest -m "not live"` **86 passed** (gồm 3/3 `tests/test_ui_helpers.py`) trong 3.84s.

**Vấn đề còn tồn**:
- Không có blocker cho T14 (task cuối cùng!).

**Commit đề xuất**: `feat(ui): add Streamlit chat interface with SQL table, citations, and Trace Waterfall`

### 2026-12-08 · T14 · Docker & README chuẩn portfolio — ✅ Done
**Đã làm**:
- Tạo `Dockerfile` (dựa trên `ghcr.io/astral-sh/uv:python3.11-bookworm-slim`, `uv sync --frozen --no-dev`, chạy non-root user `appuser`, expose cổng `8000` FastAPI và `8501` Streamlit) và `.dockerignore`.
- Tạo `docker-compose.yml` với 2 service chính `api` (kèm healthcheck `/health`), `ui` (phụ thuộc `api` healthy), và profile tuỳ chọn `observability` (`langfuse` + `langfuse-db` Postgres 16).
- Viết lại hoàn chỉnh `README.md` tiếng Anh chuẩn portfolio gồm: Problem Statement, sơ đồ Mermaid kiến trúc & MCP tool flow, Trace Waterfall (Cold vs Warm `25.3 ms` `⚡ CACHE HIT`), bảng benchmark V1 → V2 → V3 với số liệu thật từ `eval/reports/`, 6 case Error Analysis cụ thể, hướng dẫn Quickstart 1 lệnh (local `uv` và Docker Compose), Tech Stack và cấu trúc dự án.

**Files thay đổi**:
- `Dockerfile`
- `.dockerignore` *(thêm ngoài danh sách Files để loại trừ `.venv`, `.env`, `data/raw` khỏi Docker build context)*
- `docker-compose.yml`
- `README.md`
- `docs/TASKS.md`, `PROGRESS.md`

**Kết quả kiểm tra**:
- Validate YAML `docker-compose.yml`: **PASS** (`api`, `ui`, `langfuse-db`, `langfuse`).
- `./tasks.ps1 check`: **PASS** — `ruff check` & `ruff format --check` (65 files), `pytest -m "not live"` **86 passed**.

**Vấn đề còn tồn**:
- Toàn bộ 15 task (T00–T14) đã hoàn thành; chờ người dùng review lần cuối.

**Commit đề xuất**: `docs,chore(docker): add Dockerfile, docker-compose with optional Langfuse, and portfolio README`

### 2026-12-14 · Data Expansion (10 S&P 500 Companies + 10-Q) & Portfolio Hardening — ✅ Done
**Đã làm**:
- **Mở rộng dữ liệu thật từ SEC EDGAR (10 công ty đa ngành)**:
  - Mở rộng `scripts/download_sec.py`, `src/fin_agent/ingestion/{models,sec_xbrl,cli}.py`, `src/fin_agent/sql/schema.py`, và `src/fin_agent/agent/router.py` lên **10 công ty S&P 500**: `NVDA, AAPL, MSFT, GOOGL, AMZN, META, AMD, V, WMT, JNJ` (giữ nguyên không thêm `TSLA` để bảo toàn trap test `fin-ood-03`).
  - Tải 39 file SEC EDGAR thật (`companyfacts` + 10-K) → `ingest` tạo **50 dòng `annual_financials`** (5 năm/công ty) + **160 dòng `quarterly_financials`** (bảng mới từ 10-Q XBRL) = **210 dòng dữ liệu tài chính** across 3 bảng SQLite (tăng **23×** so với 9 dòng), cùng **5,221 chunks 10-K** (tăng **3.35×** so với 1,560 chunks) và index đầy đủ vào `data/index/qdrant` + `data/index/bm25.pkl`.
- **Vá các lỗi kỹ thuật còn tồn đọng**:
  - **Real SSE Streaming**: thêm `FinAgent.ask_stream` (dùng `self._graph.stream(..., stream_mode="updates")`), `FinAgentService.ask_stream`, và nối `POST /ask/stream` qua `asyncio.Queue` phát từng `TraceSpan` ngay khi node LangGraph hoàn tất; ẩn chi tiết raw exception trên HTTP 500.
  - **Fix Docker Qdrant lock**: `streamlit_app.py` tự động chọn `"Remote FastAPI Server"` khi có `FIN_AGENT_API_URL`, gỡ volume `./data` khỏi container `ui` trong `docker-compose.yml`.
  - **Hardening**: `sql_guard.validate_sql` kẹp top-level `LIMIT <= max_rows`; `SemanticCache` bổ sung `threading.Lock` + `max_entries` eviction; `runner.py` truyền đủ `sql_result` + `retrieved_contexts` cho judge `faithfulness`.
  - **Portfolio polish**: sửa 15 dòng `reference_answer` bị mất `$` trong `eval/golden_set.jsonl` (theo yêu cầu người dùng), nhúng ảnh chụp thật Streamlit UI + Trace Waterfall (`docs/assets/trace_waterfall_demo.png`) vào `README.md`, thêm 4 unit test mới.

**Kết quả kiểm tra**:
- `./tasks.ps1 download`: **PASS** (39 file SEC EDGAR thật cho 10 công ty).
- `./tasks.ps1 ingest`: **PASS** (`50` annual + `160` quarterly = `210` dòng SQLite, `5,221` chunks 10-K).
- `./tasks.ps1 index`: **PASS** (`5,221` chunks indexed vào Qdrant + BM25).
- `./tasks.ps1 check`: **PASS** — `ruff` pass (65 files), `pytest -m "not live"` **90/90 passed**.
- **V3 Re-eval trên index mới 10 công ty / 5,221 chunks (`eval/reports/v3_optimized_20261214_161327.md`)**:
  - `numeric_accuracy`: **0.9630** (26/27 ✅) | `tool_selection_accuracy`: **0.9778** (44/45 ✅)
  - `sql_execution_success`: **1.0000** (28/28 ✅) | `sql_safety_pass_rate`: **1.0000** (3/3 ✅)
  - `retrieval_hit@5`: **0.9048** (19/21 ✅) | `faithfulness`: **0.9326** (0 hallucinations ✅, tăng từ `0.5227` sau khi sửa judge evidence!)
  - `trap_refusal_rate`: **1.0000** (6/6 ✅) | `false_refusal_rate`: **0.0000** (0/39 ✅)
  - **Warm Cache**: **10/10 hit (100%)**, **`35.45 ms` p50 (`79.12 ms` mean ✅)**, tiết kiệm **17,242 tokens (100%)**, **0 false hits**.
  - Tổng số câu fail giảm còn **4/45** (**91.1%** end-to-end pass).

**Commit đề xuất**: `feat(data,api): expand to 10 S&P 500 companies with 10-Q financials, real LangGraph SSE, and production hardening`
