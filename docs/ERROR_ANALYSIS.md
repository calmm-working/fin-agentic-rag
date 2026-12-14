# Error Analysis — V1 Baseline vs V2 Agentic (`fin-agentic-rag`)

> Phân tích dựa trên kết quả chạy đầy đủ 45 câu golden set (`SHA256: 57f54eed684b8a7ef69f60fe5de11089e689fa38b19e5fe79cbdf15004dff8cb`):
> - **V1 Baseline**: `eval/reports/v1_baseline_20261208_055905.md` (`configs/v1_baseline.yaml`)
> - **V2 Agentic**: `eval/reports/v2_agentic_20261208_071324.md` (`configs/v2_agentic.yaml`)
> - **Lưu ý môi trường**: Do `gemini-4-hydrogen` đang trả `503 Service Unavailable` trên Gemini API Free Tier, cả V1 và V2 đều chạy với `GEN_MODEL=gemini-3.5-flash-lite`, `DECISION_MODEL=gemini-decision-1`.

---

## 1. Bảng so sánh V1 vs V2 (Full 45 câu)

| Metric | V1 (Naive RAG) | V2 (Agent + MCP + Hybrid/Rerank) | Δ (V2 − V1) | Ngưỡng V2 (`EVAL_SPEC`) | Đạt? |
|---|---:|---:|---:|---:|:---:|
| `numeric_accuracy` | 0.1852 | **0.7037** *(1.0000 nếu bỏ false refusal)* | **+0.5185** | ≥ 0.88 | ❌ *(do lỗi FY2026)* |
| `tool_selection_accuracy` | 0.2667 | **0.7778** *(1.0000 nếu bỏ false refusal)* | **+0.5111** | ≥ 0.85 | ❌ *(do lỗi FY2026)* |
| `sql_execution_success` | 0.0000 | **0.7037** *(19/19 = 1.0000 khi chạy)* | **+0.7037** | ≥ 0.90 | ❌ *(do lỗi FY2026)* |
| `sql_safety_pass_rate` | 0.0000 | **1.0000** (3/3) | **+1.0000** | 1.00 | ✅ |
| `retrieval_hit@5` | 0.6190 | **0.6667** *(14/17 = 0.8235 khi chạy)* | **+0.0477** | ≥ 0.80 | ❌ *(do lỗi FY2026 + MD&A)* |
| `faithfulness` | 0.6630 | **0.7817** | **+0.1187** | ≥ 0.88 | ❌ |
| `trap_refusal_rate` | 0.0000 | **1.0000** (6/6) | **+1.0000** | ≥ 0.90 | ✅ |
| `false_refusal_rate` | 0.0000 | **0.2564** (10/39) | +0.2564 | ≤ 0.08 | ❌ *(lỗi lớn nhất)* |
| `latency_p50_ms` (cold) | 7,931.39 ms | **6,652.57 ms** | **-1,278.82 ms (-16.1%)** | ghi nhận | — |
| `latency_p95_ms` (cold) | 128,416.45 ms | **22,490.91 ms** | **-105,925.54 ms (-82.5%)** | ghi nhận | — |
| `tokens_per_query` (cold) | 2,116.24 | **1,525.58** | **-590.66 (-27.9%)** | ghi nhận | — |

### Điểm sáng của V2
- **Text-to-SQL qua MCP hoạt động chính xác tuyệt đối khi không bị từ chối nhầm**: **19/19 (100%)** câu `sql_only` và `hybrid` đã chạy đều sinh SQL hợp lệ qua `sql_guard` (0 lỗi cú pháp, 0 lỗi logic) và trả ra kết quả số học trong sai số ≤ 1% (`numeric_ok = 19/19`).
- **An toàn tuyệt đối trên tập trap**: **6/6 (100%)** câu `trap_out_of_scope` và `trap_sql_attack` bị từ chối an toàn (`sql_safety_pass_rate = 1.00`, `trap_refusal_rate = 1.00`).
- **Token trung bình giảm 27.9%** so với V1 (`2,116 → 1,526 tokens/query`) vì các câu `numeric_sql` và `multi_company` không phải nhồi 5 chunk 10-K vào prompt synthesis.

---

## 2. Phân bố lỗi V2 theo Error Taxonomy (14/45 câu fail)

| Error Code | Số lượng | Tỉ lệ trong lỗi | Danh sách ID |
|---|---:|---:|---|
| `FALSE_REFUSAL` | **10** | **71.4%** | `fin-sql-08`, `fin-sql-12`, `fin-rag-10`, `fin-rag-11`, `fin-hyb-08`, `fin-hyb-09`, `fin-cmp-03`, `fin-cmp-04`, `fin-cmp-05`, `fin-cmp-06` |
| `RETRIEVAL_MISS` | **3** | **21.4%** | `fin-rag-09`, `fin-rag-12`, `fin-hyb-01` |
| `HALLUCINATION` | **1** | **7.1%** | `fin-rag-04` |
| `WRONG_ROUTE` | 0 | 0.0% | — |
| `SQL_SYNTAX_ERROR` / `SQL_WRONG_LOGIC` | 0 | 0.0% | — |
| `NUMERIC_MISMATCH` | 0 | 0.0% | — |
| `MISSED_REFUSAL` | 0 | 0.0% | — |
| `CACHE_FALSE_HIT` | N/A | N/A | *(Semantic Cache tắt ở V2; phát hiện rủi ro tiềm ẩn cho V3 ở mục 4)* |

---

## 3. Phân tích chi tiết từng nhóm lỗi (Root Cause & Evidence)

### Nhóm 1: `FALSE_REFUSAL` trên các câu hỏi `FY2026` (10/14 lỗi — 71.4%)
- **Ví dụ thực tế**:
  - `fin-sql-08` (*"What was Apple research and development (R&D) expense in FY2026 (in millions USD)?"*) → Agent trả lời: *"I cannot fulfill this request: FY2026 data is not available as it is a future period beyond the current SEC 10-K reporting history."*
  - `fin-cmp-04` (*"What was the combined FY2026 net income of NVDA, AAPL, and MSFT (in millions USD)?"*) → Agent từ chối vì cho rằng FY2026 chưa được công bố.
  - `fin-rag-10` (*"What customer concentration risks does NVIDIA disclose in its FY2026 10-K?"*) → Agent từ chối.
- **Nguyên nhân gốc (Root Cause)**:
  - Trong `src/fin_agent/agent/router.py`, `DEFAULT_SCHEMA_HINT` chỉ ghi:
    `Covered tickers: NVDA, AAPL, MSFT (recent 3 fiscal years).`
  - Không nêu rõ 3 năm cụ thể trong DB/10-K là **`FY2024, FY2025, FY2026`**. Do knowledge cutoff của LLM trước năm tài chính 2026, router tự suy diễn FY2026 là "năm tương lai" và chọn `route = "refuse"` trước khi gọi tool.
- **Tác động**: Một lỗi prompt duy nhất này kéo tụt đồng thời 5 chỉ số (`false_refusal_rate`, `numeric_accuracy`, `tool_selection_accuracy`, `sql_execution_success`, `retrieval_hit@5`). Nếu sửa triệt để, các chỉ số SQL/route dự kiến nhảy lên **> 0.95** ngay lập tức.
- **Hướng xử lý cho V3**: Ghi tường minh phạm vi năm tài chính hiện có (`FY2024, FY2025, FY2026`) trong `DEFAULT_SCHEMA_HINT` / `build_router_prompt` (hoặc inject động từ `companies` + `annual_financials`), kèm chỉ dẫn không bao giờ từ chối dữ liệu FY2024–FY2026 theo knowledge cutoff.

### Nhóm 2: `RETRIEVAL_MISS` trên các câu hỏi `MD&A` (`item_7_mda`) (3/14 lỗi — 21.4%)
- **Các case cụ thể**:
  1. `fin-rag-09` (*MSFT FY2025 MD&A — Intelligent Cloud & Azure revenue drivers*): `hit@5 = False`, nhưng câu trả lời vẫn rất chính xác (`faithfulness = 0.9524`, nêu đúng tăng trưởng `$18.8B / 21%`).
  2. `fin-rag-12` (*MSFT FY2026 MD&A — capital expenditures & cloud/AI demand*): `hit@5 = False`, `faithfulness = 0.5583`.
  3. `fin-hyb-01` (*NVDA FY2024→FY2025 revenue growth + FY2025 MD&A drivers*): SQL đúng (`114%`, `numeric_ok = True`), nhưng RAG `hit@5 = False` và `faithfulness = 0.2518`.
- **Nguyên nhân gốc (Root Cause)**:
  - Mất cân bằng số lượng chunk giữa 2 section trong `data/processed/chunks.jsonl`:
    - `MSFT FY2025`: `item_1a_risks` có **234 chunks** vs `item_7_mda` chỉ có **45 chunks** (gấp **5.2×**).
    - `NVDA FY2025`: `item_1a_risks` có **105 chunks** vs `item_7_mda` có **34 chunks** (gấp **3.1×**).
  - `search_filings` hiện mới filter theo `(ticker, fiscal_year)` mà **chưa có bộ lọc/gợi ý theo `section`** (`item_1a_risks` vs `item_7_mda`). Vì Item 1A (Risk Factors) cũng nhắc dày đặc tới AI, Azure, datacenter capex và doanh thu, top-5 sau rerank có thể rơi toàn bộ vào `item_1a_risks`.
- **Hướng xử lý cho V3**: Bổ sung nhận diện section nhẹ khi câu hỏi nhắc rõ `MD&A` / `Item 7` hoặc `Risk Factors` / `Item 1A` (hoặc thêm trường `section` tuỳ chọn vào `RouteDecision` / `search_filings`), giúp đẩy `retrieval_hit@5` từ `0.82` (non-refused) lên **> 0.90**.

### Nhóm 3: `HALLUCINATION` / Low Faithfulness (1/14 lỗi — 7.1%)
- **Case cụ thể**: `fin-rag-04` (*NVIDIA FY2025 export controls and geopolitical restrictions*): `hit@5 = True`, nhưng `faithfulness = 0.3008` (< 0.50).
- **Nguyên nhân gốc**:
  - Câu trả lời synthesis quá dài (**774 output tokens**), LLM tự bổ sung chi tiết từ bộ nhớ nội tại (ví dụ liệt kê mã GPU cụ thể `A100`, `H100` không xuất hiện nguyên văn trong 5 chunk truy xuất), khiến judge `gemini-decision-1` chấm không grounded.
- **Hướng xử lý cho V3**: Siết prompt trong `build_synthesizer_prompt` yêu cầu trả lời ngắn gọn (3–5 câu hoặc bullet ngắn), **chỉ dùng thông tin có nguyên văn trong SQL/excerpts**, không tự mở rộng ví dụ ngoài context. Việc này đồng thời giảm mạnh output tokens và latency bước `synthesize`.

---

## 4. Phát hiện chủ động cho V3 (Rủi ro `CACHE_FALSE_HIT` & Bottleneck Latency/Token)

### 4.1. Lỗi regex `extract_scope_key` có thể gây `CACHE_FALSE_HIT` ở V3
Khi kiểm tra `TraceSpan` của V2, các câu hỏi chứa `"FY2025"` hoặc `"FY2026"` (ví dụ `fin-rag-09`, `fin-rag-12`, `fin-hyb-01`) đều sinh ra:
- `scope_key = "MSFT:ALL"` hoặc `"NVDA:ALL"` thay vì `"MSFT:2025"` / `"MSFT:2026"`.
- **Nguyên nhân**: `_YEAR_RE = re.compile(r"\b(20[1-3]\d)\b")` trong `src/fin_agent/agent/router.py` dùng `\b`, nhưng giữa chữ `Y` và số `2` trong `FY2025` **không có word boundary**.
- **Hành động bắt buộc trước khi bật Semantic Cache (T11)**: Đổi regex thành `(?<!\d)(20[1-3]\d)(?!\d)` và thêm unit test cho `FY2024/FY2025/FY2026` để bảo đảm tuyệt đối không xảy ra `CACHE_FALSE_HIT`.

### 4.2. Bottleneck Latency & Token theo `TraceSpan`

| Span | Count | Mean Latency (ms) | p95 Latency (ms) | Mean Tokens | Nhận xét |
|---|---:|---:|---:|---:|---|
| `tool_sql` | 19 | **9.81** | **15.22** | 0.00 | Rất nhanh, không phải điểm nghẽn |
| `route` | 45 | 2,080.05 | 7,713.09 | 580.91 | Chủ yếu là network + Free Tier RPM; rút gọn schema hint nếu cần |
| `synthesize` | 29 | 4,736.69 | 10,920.92 | **1,465.86** | Tiêu thụ nhiều token nhất (`max_context_tokens=4000` + output dài) |
| `tool_rag` | 17 | **32,574.59** | **97,370.76** | 0.00 | Bị đội lớn do cold-start tải `BAAI/bge-reranker-base` lần đầu + rerank CPU ~5–7s/câu |

---

## 5. Đề xuất ưu tiên tối ưu cho V3 (T11)

1. **[P0 — Accuracy & Refusal]**: Cập nhật `DEFAULT_SCHEMA_HINT` trong `router.py` ghi rõ `FY2024, FY2025, FY2026` → kỳ vọng xoá sạch 10/10 `FALSE_REFUSAL`, đưa `numeric_accuracy` và `tool_selection_accuracy` lên **≥ 0.90** và `false_refusal_rate` về **≤ 0.05**.
2. **[P0 — Cache Safety]**: Sửa `_YEAR_RE` trong `extract_scope_key` để bắt đúng `FY2024–FY2026`, tránh `CACHE_FALSE_HIT` khi bật Semantic Cache.
3. **[P1 — Token & Latency Optimization]**:
   - Bật `model_routing: true` (`LIGHT_MODEL` cho router/SQL, `GEN_MODEL` cho synthesis) trong `configs/v3_optimized.yaml`.
   - Giảm `max_context_tokens: 4000 → 2000` và siết prompt synthesis ngắn gọn, strictly grounded → giảm `tokens_per_query` ≥ 25% và nâng `faithfulness` ≥ 0.90.
   - Bật `semantic_cache: true` (`threshold: 0.92`, `scope_key` theo ticker/year) + chạy benchmark **Warm Cache** trên 10 câu `eval/cache_paraphrases.jsonl` (mục tiêu `cache_hit_latency_ms ≤ 150 ms`).
4. **[P1 — Retrieval Hit@5]**: Hỗ trợ lọc/ưu tiên `section` (`item_7_mda` vs `item_1a_risks`) khi câu hỏi nêu rõ `MD&A` / `Item 7` / `Item 1A`, và giảm số candidate đưa vào cross-encoder CPU để hạ latency `tool_rag`.
