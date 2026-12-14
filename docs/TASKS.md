# TASKS — Kế hoạch triển khai

> Quy ước: AI làm **task chưa xong đầu tiên**, mỗi lần 1 task. Đánh dấu `[x]` chỉ khi `check` pass và đạt mọi tiêu chí "Done khi". Lệnh dạng `make X` (Windows: `./tasks.ps1 X`).
> Ký hiệu 👤 = cần người dùng làm hoặc duyệt trước khi sang task tiếp theo.

---

## M0 — Khởi tạo

### [x] T00 · Scaffold project
- **Files**: `src/fin_agent/**/__init__.py`, `src/fin_agent/config.py`, `.github/workflows/ci.yml` (`pyproject.toml`, `tests/conftest.py` đã có sẵn)
- **Việc**: `uv sync` chạy được; tạo package skeleton theo `ARCHITECTURE.md` mục 2; `Settings` đọc `.env`; CI chạy ruff + pytest (`-m "not live"`).
- **Done khi**: `make check` chạy được (ruff pass; pytest chạy không lỗi config/cú pháp, các contract test chưa có code fail là bình thường).
- **Verify**: `make install && make check`

---

## M1 — Dữ liệu & SQL Safety

### [x] T01 · SQL Guard + Read-only SQLite Executor
- **Files**: `sql/guard.py`, `sql/executor.py`, `sql/schema.py`, `tests/test_sql_executor.py`
- **Việc**: `validate_sql` chặn mọi truy vấn không phải `SELECT`, chặn đa câu lệnh (`;`), chặn từ khoá nguy hiểm, tự thêm `LIMIT`. `SQLExecutor` mở SQLite `mode=ro`, timeout query, trả dict `{columns, rows, row_count}`.
- **Done khi**: `tests/test_sql_guard.py` và `tests/test_sql_executor.py` pass 100%.

### [x] T02 · Script tải dữ liệu SEC EDGAR (10-K + XBRL)
- **Files**: `scripts/download_sec.py`, `tests/test_download_sec.py`
- **Việc**: tải XBRL `companyfacts` + 3 bản `10-K` gần nhất cho `NVDA`, `AAPL`, `MSFT` dùng header `SEC_USER_AGENT`, ghi `data/raw/sec/manifest.jsonl`. Test dùng response JSON/HTML mẫu nhỏ (mock HTTP).
- **Done khi**: test pass; `make download` tải thành công đủ 3 công ty.
- 👤 Người dùng xác nhận đã điền `SEC_USER_AGENT` trong `.env`.

### [x] T03 · Ingestion: XBRL → SQLite & 10-K → Chunks
- **Files**: `ingestion/models.py`, `ingestion/sec_xbrl.py`, `ingestion/sec_10k.py`, `ingestion/chunker.py`, `ingestion/cli.py`, `tests/test_ingestion.py`
- **Việc**: trích xuất `annual_financials` vào `financials.db`; tách `item_1a_risks` và `item_7_mda` từ 10-K và chunk thành `chunks.jsonl`. In bảng `annual_financials` ra terminal.
- **Done khi**: test pass; `make ingest` sinh `financials.db` (đủ 9 dòng = 3 công ty × 3 năm) và `chunks.jsonl`.
- 👤 Người dùng đối chiếu nhanh 2–3 con số Revenue/Net Income trong `financials.db` với báo cáo thật.

---

## M2 — Retrieval, Optimization Building Blocks & MCP

### [x] T04 · Embedder, Reranker (Hugging Face/PyTorch) & Hybrid Retriever
- **Files**: `retrieval/base.py`, `retrieval/embedder.py`, `retrieval/reranker.py`, `retrieval/hybrid_store.py`, `retrieval/cli.py`
- **Việc**: `HFEmbedder` (`BAAI/bge-small-en-v1.5`), `HFReranker` (`BAAI/bge-reranker-base`), `FakeEmbedder`, `FakeReranker`; `HybridRetriever` kết hợp BM25 + Vector (Qdrant local / in-memory cho test) bằng RRF + lọc `ticker`/`fiscal_year` + rerank.
- **Done khi**: `tests/test_hybrid_search.py` pass; `make index` chạy thành công trên `chunks.jsonl`.

### [x] T05 · Token Budgeting & Semantic Cache
- **Files**: `retrieval/budget.py`, `cache/semantic_cache.py`
- **Done khi**: `tests/test_token_budget.py` và `tests/test_semantic_cache.py` pass 100%.

### [x] T06 · LLM layer + Observability Tracer
- **Files**: `llm/base.py`, `llm/gemini.py`, `llm/fake.py`, `observability/tracer.py`, `tests/test_tracer.py`, `tests/test_gemini_live.py` (`@pytest.mark.live`)
- **Việc**: `GeminiClient` dùng `google-genai` >= 3.5 (Interactions API), đo `input_tokens`, `output_tokens`, `latency_ms`; `Tracer` ghi `TraceSpan` ra JSONL (và hook tuỳ chọn gửi Langfuse nếu có env).
- **Done khi**: `make check` pass; `test_gemini_live.py` pass khi có API key.

### [x] T07 · MCP Server & Tool Adapters
- **Files**: `mcp_server/server.py`, `mcp_server/client.py`, `tests/test_mcp_tools.py`
- **Việc**: đóng gói 3 tool chuẩn MCP (`get_schema`, `query_financials`, `search_filings`) trong `mcp_server/server.py`. Cung cấp `DirectToolExecutor` (gọi trực tiếp cho test/benchmark nhanh) và `MCPToolExecutor` (gọi qua MCP stdio/SSE).
- **Done khi**: `tests/test_mcp_tools.py` pass (gồm test end-to-end gọi tool qua MCP in-process/stdio với DB & store tạm).

---

## M3 — Agent (LangGraph) & Eval V1 → V2 → V3

### [x] T08 · Stateful Agent (LangGraph) + Router + Service
- **Files**: `agent/models.py`, `agent/state.py`, `agent/router.py`, `agent/graph.py`, `agent/service.py`
- **Việc**: LangGraph gồm các node `cache_check → route → [sql_node | rag_node | hybrid_nodes | refuse_node] → synthesize → cache_write`. Có `max_steps`, bắt lỗi SQL (tối đa 1 lần tự sửa SQL khi lỗi cú pháp), không cho agent lặp vô hạn. Ghi `TraceSpan` cho từng node.
- **Done khi**: `tests/test_agent_router.py` pass toàn bộ.

### [x] T09 · Eval Harness + Chạy V1 Baseline (Naive RAG)
- **Files**: `evaluation/schema.py`, `evaluation/metrics.py`, `evaluation/judge.py`, `evaluation/runner.py`, `evaluation/report.py`, `tests/test_metrics.py`
- **Việc**: cài đặt toàn bộ metric trong `EVAL_SPEC.md` (gồm trích xuất số & kiểm tra sai số ≤ 1%, span breakdown). Chạy `configs/v1_baseline.yaml` (Naive Vector RAG không SQL, không rerank, không cache).
- **Done khi**: `tests/test_golden_set.py` và `tests/test_metrics.py` pass; có report V1 trong `eval/reports/`.
- 👤 **Trước khi chạy:** người dùng đã điền xong `eval/golden_set.jsonl` (không còn `TODO`).

### [x] T10 · Chạy V2 (Agent + MCP SQL + Hybrid/Rerank) & Error Analysis
- **Files**: `configs/v2_agentic.yaml`, `docs/ERROR_ANALYSIS.md`
- **Việc**: chạy `eval-full` cho V2, so sánh với V1 (kỳ vọng `numeric_accuracy` và `retrieval_hit@5` tăng mạnh). Phân tích lỗi V2 theo taxonomy trong `EVAL_SPEC.md`, ghi vào `ERROR_ANALYSIS.md`.
- 👤 Người dùng xem bảng V1 vs V2 và duyệt ưu tiên tối ưu cho V3.

### [x] T11 · Tối ưu Latency & Token (V3 Optimized)
- **Files**: `configs/v3_optimized.yaml`, `eval/cache_paraphrases.jsonl`
- **Việc**: bật đủ Model Routing (`LIGHT_MODEL` cho router/SQL, `GEN_MODEL` cho tổng hợp), Token Budgeting, Semantic Cache (có `scope_key` theo ticker/year). Chạy `eval-full` (cold) + kịch bản Warm Cache.
- **Done khi**: có bảng so sánh V1 → V2 → V3 kèm span waterfall trong `eval/reports/` và `PROGRESS.md`.

---

## M4 — API, UI & Đóng gói

### [x] T12 · FastAPI (Async + SSE Streaming)
- **Files**: `api/app.py`, `tests/test_api.py`
- **Việc**: `GET /health`, `GET /companies`, `POST /ask` (trả `AgentResponse` đầy đủ kèm `spans`), `POST /ask/stream` (SSE stream từng bước `span` + câu trả lời).

### [x] T13 · Streamlit UI + Trace Waterfall
- **Files**: `ui/streamlit_app.py`
- **Việc**: giao diện chat, hiển thị câu SQL đã chạy, bảng kết quả SQL, citations 10-K, và thanh **Trace Waterfall** (latency & token từng bước + badge `CACHE HIT`).

### [x] T14 · Docker & README chuẩn portfolio
- **Files**: `Dockerfile`, `docker-compose.yml` (tuỳ chọn cho Langfuse), `README.md`
- **Việc**: README tiếng Anh gồm: vấn đề, sơ đồ kiến trúc + MCP flow, ảnh Trace Waterfall, bảng benchmark V1 → V2 → V3 (accuracy, latency p95, cache hit, tokens/query), Error Analysis ≥ 5 case, hướng dẫn chạy 1 lệnh.
- 👤 Người dùng review lần cuối.
