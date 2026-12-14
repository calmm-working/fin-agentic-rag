# AGENTS.md — Luật chơi cho AI coding agent

> Đọc file này ĐẦU TIÊN ở mọi session. Nếu có mâu thuẫn giữa file này và yêu cầu trong chat, hỏi lại người dùng trước khi làm.

## 1. Project là gì
**Financial Report & SQL Analytics Agent (`fin-agentic-rag`)** — hệ thống Agentic RAG kết hợp **dữ liệu phi cấu trúc** (báo cáo 10-K SEC EDGAR) và **dữ liệu có cấu trúc** (SQLite tài chính từ SEC XBRL), giao tiếp tool qua chuẩn **MCP (Model Context Protocol)**, có tối ưu **Latency & Token** (Semantic Caching, Model Routing, Token Budgeting) và **Observability/Tracing**.

Demo với 3 công ty công khai: `NVDA`, `AAPL`, `MSFT` (3 năm tài chính gần nhất).

Thứ tự đọc tài liệu trước khi code:
1. `docs/PRD.md` — mục tiêu, phạm vi, **NON-GOALS**
2. `docs/ARCHITECTURE.md` — module, interface, luật phụ thuộc
3. `docs/DATA_SPEC.md` — nguồn dữ liệu SEC EDGAR (10-K + XBRL), schema SQLite, chunking
4. `docs/EVAL_SPEC.md` — metric (độ chính xác số liệu, tool accuracy, latency, token) và ngưỡng pass
5. `docs/TASKS.md` + `PROGRESS.md` — đang ở task nào
6. `docs/DECISIONS.md` — các quyết định đã chốt (không tự ý đảo ngược)

## 2. Tech stack (KHÔNG tự ý thay)
| Hạng mục | Lựa chọn |
|---|---|
| Ngôn ngữ | Python 3.11+, type hints đầy đủ |
| Quản lý môi trường | `uv` (không dùng pip/requirements.txt) |
| LLM SDK | `google-genai` >= 3.5 (Interactions API: `client.interactions.create`). **CẤM** `google-generativeai` |
| Model tổng hợp (synthesis) | `gemini-4-hydrogen` (env `GEN_MODEL`) |
| Model nhẹ (router / SQL / rewrite) | `gemini-3.5-flash-lite` (env `LIGHT_MODEL`) |
| Model judge (eval) | `gemini-4-neon` + `gemini-decision-1` (env `JUDGE_MODEL`, `DECISION_MODEL`) |
| Embedding + Reranker (local) | `sentence-transformers` + **PyTorch** (Hugging Face: `BAAI/bge-small-en-v1.5`, `BAAI/bge-reranker-base`) |
| Vector store + Keyword | Qdrant (local file/memory) + `rank-bm25` |
| Agent orchestration | `langgraph` (stateful graph có `max_steps` và fallback) |
| Tool protocol | `mcp` (Python MCP SDK — đóng gói SQL & RAG thành MCP Server) |
| Structured DB | SQLite (chỉ cho phép truy vấn **READ-ONLY** qua `sql_guard`) |
| Observability | OpenTelemetry / Langfuse hoặc JSONL trace logger nội bộ (có thể bật Langfuse local) |
| API / UI | FastAPI (async + SSE streaming) / Streamlit |
| Test / lint | pytest, ruff |

**Model name có thể thay đổi.** Trước khi viết code gọi Gemini, PHẢI tra tài liệu Gemini API hiện hành (skill `gemini-api-dev` hoặc MCP `gemini-api-docs`). Không dùng `gemini-2.5-*`, `gemini-2.0-*`, `gemini-1.5-*`. Model name chỉ đọc từ config/env.

## 3. Lệnh
Windows dùng `./tasks.ps1 <lệnh>`, Linux/macOS/CI dùng `make <lệnh>`.

| Lệnh | Việc làm | Tốn token? |
|---|---|---|
| `install` | `uv sync` | Không |
| `check` | ruff lint + ruff format --check + pytest (bỏ test `live`) | **Không** — LLM & model HF nặng được mock |
| `download` | tải 10-K + XBRL từ SEC EDGAR cho `NVDA,AAPL,MSFT` | Không |
| `ingest` | build SQLite + parse/chunk 10-K → `data/processed/` | Không |
| `index` | embed + ghi vào Qdrant + BM25 index | Không (local HF) |
| `eval-smoke` | chạy các câu `smoke: true` trong golden set | Ít |
| `eval-full` | chạy toàn bộ golden set, xuất `eval/reports/<run>.md` + `.json` | Có |
| `mcp-server` | chạy MCP Server cung cấp SQL & RAG tools | Không |
| `api` / `ui` | chạy FastAPI / Streamlit | Tuỳ |

## 4. Quy trình mỗi task
1. Đọc task **chưa xong đầu tiên** trong `docs/TASKS.md` và đọc `PROGRESS.md`.
2. Viết plan ngắn (3–7 bullet), liệt kê file sẽ tạo/sửa. Chỉ sửa file trong mục "Files" của task (sửa thêm thì ghi lý do vào PROGRESS).
3. Code + viết test cho logic mới.
4. Chạy `check`. **Chỉ coi là xong khi `check` pass VÀ đạt mọi tiêu chí "Done khi".**
5. Task có yêu cầu eval: chạy eval, dán bảng số liệu (kèm Δ latency, token, accuracy) vào PROGRESS.
6. Cập nhật `PROGRESS.md`: đã làm gì, số liệu thật, vấn đề tồn đọng, task tiếp theo.
7. Đề xuất commit message theo Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`).
8. **Mỗi lần chỉ làm 1 task.** Xong thì dừng và báo cáo.

## 5. Quy tắc code & bảo mật
- Tuân thủ **luật phụ thuộc** trong `docs/ARCHITECTURE.md`.
- Mọi truy vấn SQL sinh bởi LLM **BẮT BUỘC** đi qua `sql_guard.validate_sql()` (chỉ cho `SELECT`, chặn `;` đa câu lệnh, chặn `INSERT/UPDATE/DELETE/DROP/ALTER/ATTACH/PRAGMA`, ép `LIMIT`). Kết nối SQLite mở ở chế độ `mode=ro`.
- Mọi lời gọi LLM/embedding/reranker đi qua interface trong `fin_agent.llm` và `fin_agent.retrieval`. Unit test dùng `FakeLLM` / `FakeEmbedder` / `FakeReranker`, **không gọi mạng, không tải model Hugging Face trong `make check`**.
- Test gọi API thật hoặc tải model HF thật gắn `@pytest.mark.live`.
- Mọi bước của Agent (route, tool_call, retrieve, rerank, synthesize) phải ghi `TraceSpan` gồm: tên bước, `latency_ms`, `input_tokens`, `output_tokens`, `cache_hit`.
- Không dùng `print` để debug; dùng `logging`. Secrets chỉ nằm trong `.env`.

## 6. CẤM (vi phạm = task coi như fail)
- ❌ Sửa `eval/golden_set.jsonl` hoặc ngưỡng trong `docs/EVAL_SPEC.md`.
- ❌ Xoá, skip, `xfail` test, hoặc nới lỏng assert cho dễ pass.
- ❌ Bỏ qua `sql_guard` hoặc cho phép ghi vào SQLite từ Agent.
- ❌ Hard-code đáp án, nhận diện câu hỏi trong golden set, hoặc bịa số liệu tài chính.
- ❌ Bịa số liệu eval/benchmark hoặc báo "đã pass" khi chưa chạy lệnh.
- ❌ Thêm dependency ngoài stack mà không ghi vào `docs/DECISIONS.md`.
- ❌ Commit `data/raw/`, `data/index/`, file `.env`, hoặc cache eval.
- ❌ Làm nhiều task cùng lúc hoặc refactor lan man ngoài phạm vi task.

## 7. Khi bị kẹt
- SEC EDGAR chặn request (thiếu User-Agent chuẩn `AppName email@domain.com` theo quy định SEC): kiểm tra `SEC_USER_AGENT` trong `.env`; nếu vẫn lỗi thì dừng và báo người dùng, không tự bịa số liệu tài chính.
- Spec mơ hồ: nêu 2–3 phương án kèm trade-off, hỏi người dùng chọn.
- Benchmark xấu đi sau khi tối ưu: báo cáo trung thực và phân tích nguyên nhân.
