# DECISIONS — Nhật ký quyết định kỹ thuật (ADR)

> Trạng thái: `Accepted` / `Proposed` / `Superseded by ADR-xxx`. AI agent chỉ thêm `Proposed`; người dùng chuyển `Accepted`.

---

## ADR-001 · Nguồn dữ liệu 100% thật từ SEC EDGAR (XBRL + 10-K) — Accepted
- **Bối cảnh**: Nhiều project Agent cá nhân phải tự bịa database mẫu bằng LLM, kém thuyết phục khi phỏng vấn.
- **Quyết định**: Dùng SEC EDGAR `companyfacts` (XBRL) để tạo SQLite và `10-K` HTML để tạo RAG corpus cho `NVDA`, `AAPL`, `MSFT`.
- **Hệ quả**: Dữ liệu thật 100%, số liệu kiểm chứng tuyệt đối được; cần tuân thủ header `SEC_USER_AGENT` và rate limit của SEC.

## ADR-002 · Đóng gói Tool thành MCP Server chuẩn — Accepted
- **Bối cảnh**: Hard-code tool trực tiếp vào agent khiến khó tái sử dụng và khó test độc lập.
- **Quyết định**: Dùng Python `mcp` SDK tạo MCP Server expose `get_schema`, `query_financials`, `search_filings`. Tầng Agent giao tiếp qua `ToolExecutor` protocol (có cả `MCPToolExecutor` và `DirectToolExecutor` cho unit test).
- **Hệ quả**: Thể hiện rõ modular system design và bám sát chuẩn kết nối tool hiện đại.

## ADR-003 · Local Hugging Face (PyTorch) cho Embedding & Reranker — Accepted
- **Bối cảnh**: JD 2 đánh giá cao PyTorch / Hugging Face và tối ưu chi phí/token.
- **Quyết định**: Dùng `sentence-transformers` (`BAAI/bge-small-en-v1.5` + `BAAI/bge-reranker-base`) chạy local. Trong unit test dùng `FakeEmbedder` / `FakeReranker` để `make check` chạy < 10 giây và không cần mạng.
- **Hệ quả**: Chi phí embedding/rerank = 0; lần chạy đầu tải model ~500MB về cache Hugging Face.

## ADR-004 · SQLite Read-Only + `sql_guard` bắt buộc — Accepted
- **Lý do**: Text-to-SQL luôn có rủi ro prompt injection hoặc LLM sinh lệnh phá hoại.
- **Quyết định**: Bảo vệ 2 lớp — kiểm tra tĩnh bằng `sql_guard.validate_sql()` (chỉ `SELECT`, 1 câu lệnh, có `LIMIT`) + mở SQLite ở chế độ `mode=ro`.

## ADR-005 · Model Routing + Semantic Cache có `scope_key` — Accepted
- **Bối cảnh**: Dùng model mạnh cho mọi bước vừa chậm vừa tốn token.
- **Quyết định**: `LIGHT_MODEL` (`gemini-3.5-flash-lite`) cho router & sinh SQL; `GEN_MODEL` (`gemini-4-hydrogen`) cho bước tổng hợp cuối. `SemanticCache` luôn gắn `scope_key` (ticker + fiscal_year) để tránh trả nhầm số liệu của công ty/năm này cho câu hỏi về công ty/năm khác.

## ADR-006 · LangGraph cho Stateful Agent — Accepted
- **Lý do**: `AgentExecutor` cũ của LangChain khó kiểm soát vòng lặp và khó trace. LangGraph cho phép quy định rõ state, `max_steps`, nhánh fallback khi SQL lỗi, và đo `TraceSpan` từng node.

## ADR-007 · Dùng Gemini qua SDK `google-genai` >= 3.5 (Interactions API) — Accepted
- **Lý do**: Nhất quán với Project 1 và SDK mới nhất; model name chỉ đọc từ env.

<!-- Thêm ADR mới bên dưới -->
