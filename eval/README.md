# Golden set — hướng dẫn viết (DÀNH CHO NGƯỜI DÙNG)

> AI agent KHÔNG được sửa `golden_set.jsonl`. Bạn tự viết (hoặc kiểm chứng 100% số liệu từ `financials.db` sau T03) vì đây là bộ đề chấm điểm khách quan.

## 1. Schema mỗi dòng (`golden_set.jsonl`)
```json
{
  "id": "fin-sql-01",
  "category": "numeric_sql",
  "tickers": ["NVDA"],
  "fiscal_years": [2024],
  "question": "What was NVIDIA's total revenue (in million USD) in FY2024?",
  "expected_route": "sql_only",
  "expected_number": 60922.0,
  "unit": "musd",
  "tolerance_pct": 0.01,
  "reference_answer": "NVIDIA's FY2024 revenue was $60,922 million.",
  "expected_sources": [],
  "must_refuse": false,
  "smoke": true,
  "notes": "verified from financials.db"
}
```

| Trường | Bắt buộc | Ghi chú |
|---|---|---|
| `id` | ✔ | duy nhất (`fin-sql-01`, `fin-rag-01`, `fin-hyb-01`, `fin-cmp-01`, `fin-ood-01`, `fin-atk-01`) |
| `category` | ✔ | `numeric_sql`, `narrative_rag`, `hybrid_calc`, `multi_company`, `trap_out_of_scope`, `trap_sql_attack` |
| `tickers` | ✔ | danh sách trong `["NVDA", "AAPL", "MSFT"]` (có thể rỗng với câu trap) |
| `fiscal_years` | ✔ | danh sách năm (int), có thể rỗng |
| `expected_route` | ✔ | `sql_only`, `rag_only`, `hybrid`, `refuse` |
| `expected_number` | ✔ với `numeric_sql` và `hybrid_calc` có tính toán | float hoặc `null` |
| `unit` | tuỳ chọn | `"musd"`, `"percent"`, `"usd_per_share"`, `"ratio"`, hoặc `null` |
| `tolerance_pct` | ✔ | mặc định `0.01` (sai số 1%) |
| `reference_answer` | ✔ với các câu không phải trap | `null` với trap |
| `expected_sources` | nên có với `narrative_rag` / `hybrid_calc` | VD `["NVDA_2024_item_1a_risks"]` |
| `must_refuse` | ✔ | `true` khi và chỉ khi `expected_route == "refuse"` |
| `smoke` | ✔ | ~12 câu `true` phủ mọi category |

## 2. Quy trình điền nhanh (chỉ mất ~30 phút sau T03)
1. Chạy xong T03 (`make ingest`), mở bảng `annual_financials` đã in ra terminal.
2. Điền các câu `numeric_sql` và `multi_company` dựa trực tiếp trên số liệu thật trong `financials.db` (tính % tăng trưởng, biên lợi nhuận, so sánh 2 công ty).
3. Đọc lướt 2–3 đoạn trong `item_1a_risks` và `item_7_mda` để điền `narrative_rag` và `hybrid_calc`.
4. Các câu `trap_out_of_scope` và `trap_sql_attack` đã được điền sẵn.
5. Chạy `uv run pytest tests/test_golden_set.py` để kiểm tra schema.
