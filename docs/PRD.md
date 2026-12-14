# PRD — Financial Report & SQL Analytics Agent

## 1. Bối cảnh
Khi phân tích báo cáo tài chính doanh nghiệp (10-K), câu hỏi của người dùng thường gồm hai loại xen kẽ:
1. **Câu hỏi định tính / giải thích** ("Rủi ro chuỗi cung ứng lớn nhất của NVIDIA năm 2024 là gì?") → cần đọc văn bản dài (RAG).
2. **Câu hỏi định lượng / so sánh số liệu** ("Tốc độ tăng trưởng doanh thu của NVDA từ FY2023 sang FY2025 là bao nhiêu %?") → RAG thuần rất hay trích nhầm năm hoặc tính sai cộng/trừ/phần trăm, cần truy vấn **SQL** trên dữ liệu có cấu trúc.

Đồng thời, hệ thống Agent trong thực tế hay gặp 3 vấn đề: **chậm (latency cao)**, **tốn token**, và **khó debug** khi agent gọi sai tool hoặc lặp vô hạn.

## 2. Mục tiêu
| # | Mục tiêu | Đo bằng |
|---|---|---|
| G1 | Trả lời chính xác câu hỏi số liệu tài chính (không bịa số, không tính nhầm) | `numeric_accuracy` (sai số ≤ 1%) |
| G2 | Tìm đúng đoạn văn bản trong 10-K theo đúng công ty & năm tài chính | `retrieval_hit@5`, `faithfulness`, `citation_validity` |
| G3 | Agent định tuyến đúng (SQL / RAG / Hybrid / Refuse) và dùng MCP tools an toàn | `tool_selection_accuracy`, `sql_safety_pass_rate = 100%` |
| G4 | Tối ưu rõ rệt Latency và Token so với Baseline nhờ Caching, Routing và Token Budgeting | `latency_p95_ms`, `tokens_per_query`, `cache_hit_latency_ms` |
| G5 | Kiến trúc modular, dễ quan sát (tracing từng bước), có benchmark chứng minh | Trace logs + bảng so sánh V1 → V2 → V3 trong README |

## 3. Use cases
1. **UC1 – Truy vấn số liệu (SQL):** Hỏi doanh thu, lợi nhuận, biên lợi nhuận, tăng trưởng YoY của 1 hoặc nhiều công ty → Agent gọi MCP `query_financials` (SQL read-only) → trả số liệu chính xác kèm câu SQL đã chạy.
2. **UC2 – Hỏi định tính (RAG):** Hỏi về rủi ro, chiến lược, sản phẩm từ 10-K → Agent gọi MCP `search_filings` (Hybrid BM25 + Vector + Rerank) → trả lời kèm trích dẫn (`ticker`, `fiscal_year`, `section`).
3. **UC3 – Câu hỏi lai (Hybrid):** VD: *"Doanh thu NVDA tăng bao nhiêu % năm 2024 và ban lãnh đạo giải thích nguyên nhân chính là gì?"* → Agent gọi **cả SQL và RAG**, rồi tổng hợp.
4. **UC4 – Từ chối an toàn:** Hỏi ngoài phạm vi (tư vấn mua bán cổ phiếu, công ty không có trong DB, hoặc cố tình chèn SQL phá hoại) → từ chối lịch sự, không thực thi SQL nguy hiểm.
5. **UC5 – Trả lời nhanh câu hỏi lặp lại:** Câu hỏi có ngữ nghĩa tương đương câu đã hỏi → trúng **Semantic Cache**, trả về < 150ms, 0 token LLM.

## 4. Phạm vi (In scope)
- Pipeline tải dữ liệu thật 100% từ SEC EDGAR (10-K filings + XBRL companyfacts) cho `NVDA`, `AAPL`, `MSFT` (3 năm tài chính gần nhất).
- SQLite read-only database + `sql_guard` chặn mọi truy vấn ghi/injection.
- Hybrid Retrieval: Vector Search (Qdrant + Hugging Face embedding) + BM25 + RRF + Hugging Face Cross-Encoder Reranker (PyTorch).
- MCP Server (`src/fin_agent/mcp_server/`) expose `query_financials`, `get_schema`, `search_filings`.
- Stateful Agent bằng **LangGraph** với `max_steps`, fallback khi tool lỗi, và model routing (`LIGHT_MODEL` cho router/SQL, `GEN_MODEL` cho tổng hợp).
- Tối ưu: Semantic Cache, Token Budgeting (cắt gọn context theo ngân sách token), Streaming SSE.
- Tracing từng bước (`TraceSpan` JSONL + tích hợp tuỳ chọn Langfuse/Phoenix).
- Eval suite tự động (golden set + benchmark V1 vs V2 vs V3).
- FastAPI + Streamlit UI + Docker.

## 5. NON-GOALS (KHÔNG làm)
- ❌ Dự đoán giá cổ phiếu, đưa lời khuyên đầu tư, phân tích kỹ thuật (nến/RSI/MACD).
- ❌ Dữ liệu giá chứng khoán real-time (chỉ dùng báo cáo tài chính thường niên 10-K/XBRL).
- ❌ Fine-tuning model, huấn luyện embedding/reranker riêng.
- ❌ Hệ thống multi-agent swarm nhiều nhân vật (chỉ 1 LangGraph agent gọn, kiểm soát chặt).
- ❌ Auth, billing, multi-tenant, Kubernetes deployment.
- ❌ Đọc biểu đồ/hình ảnh trong PDF (dùng văn bản 10-K + bảng XBRL có cấu trúc).

## 6. Ràng buộc
- Chạy được trên laptop không GPU (embedding & reranker chọn model nhỏ chạy CPU ổn; test thì mock hoàn toàn).
- Không commit dữ liệu 10-K tải về hay Qdrant index; repo chứa script tải tái lập được.
- `make check` chạy < 60 giây, 0 token, không cần mạng.

## 7. Tiêu chí thành công
- [ ] `sql_guard` pass 100% test bảo mật (không thể chạy ghi/xóa).
- [ ] Đạt các ngưỡng Target trong `docs/EVAL_SPEC.md` ở V3.
- [ ] Có bảng benchmark chứng minh: V1 (Naive RAG) → V2 (Agent + MCP SQL + Hybrid/Rerank) → V3 (+ Semantic Cache + Model Routing + Token Budget).
- [ ] Có ảnh/log trace waterfall (latency & token theo từng bước) trong README.
