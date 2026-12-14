# DATA_SPEC — Dữ liệu Tài chính (SEC EDGAR)

> Nguyên tắc: **100% dữ liệu thật từ SEC EDGAR (công khai, miễn phí, không cần API key).** Không tự bịa số liệu tài chính bằng LLM. Không commit dữ liệu gốc lên repo.

## 1. Phạm vi công ty & năm tài chính
3 công ty công nghệ lớn có 10-K rõ ràng, XBRL chuẩn:

| Ticker | Company Name | CIK (10 chữ số) | Số năm tài chính |
|---|---|---|---|
| `NVDA` | NVIDIA Corporation | `0001045810` | 3 năm gần nhất có 10-K |
| `AAPL` | Apple Inc. | `0000320193` | 3 năm gần nhất có 10-K |
| `MSFT` | Microsoft Corporation | `0000789019` | 3 năm gần nhất có 10-K |

## 2. Nguồn API chính thức của SEC EDGAR
> **Quy định bắt buộc của SEC:** Mọi HTTP request PHẢI gửi header `User-Agent: <AppName> <email@domain.com>` (đọc từ env `SEC_USER_AGENT`), và rate limit **≤ 5 req/giây** (nên delay ≥ 0.3s/request).

1. **Dữ liệu có cấu trúc (XBRL Company Facts JSON):**
   - `https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json`
   - Chứa toàn bộ chỉ số tài chính theo năm (`form == "10-K"`, `fp == "FY"`) đã được chuẩn hoá US-GAAP.
2. **Danh sách nộp báo cáo & file 10-K (Submissions JSON):**
   - `https://data.sec.gov/submissions/CIK{cik}.json`
   - Lấy `accessionNumber` và `primaryDocument` của 3 bản `10-K` gần nhất → tải file HTML tại:
     `https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession_no_dashes}/{primaryDocument}`

## 3. Schema SQLite (`data/processed/financials.db`)
Mở ở chế độ **READ-ONLY** khi Agent chạy.

```sql
CREATE TABLE companies (
    ticker TEXT PRIMARY KEY,
    cik TEXT NOT NULL,
    name TEXT NOT NULL,
    fiscal_year_end_month INTEGER NOT NULL
);

CREATE TABLE annual_financials (
    ticker TEXT NOT NULL,
    fiscal_year INTEGER NOT NULL,
    period_end_date TEXT NOT NULL,          -- YYYY-MM-DD
    revenue_musd REAL,                      -- triệu USD (đã chia 1e6 cho dễ đọc/tính)
    cost_of_revenue_musd REAL,
    gross_profit_musd REAL,
    rd_expense_musd REAL,
    operating_income_musd REAL,
    net_income_musd REAL,
    eps_diluted REAL,                       -- USD / share
    cash_and_equivalents_musd REAL,
    total_assets_musd REAL,
    total_liabilities_musd REAL,
    operating_cash_flow_musd REAL,
    PRIMARY KEY (ticker, fiscal_year),
    FOREIGN KEY (ticker) REFERENCES companies(ticker)
);
```

### Quy ước trích XBRL → `annual_financials`
- Chỉ lấy bản ghi có `form == "10-K"`, `fp == "FY"`, và khoảng thời gian (duration) ~350–380 ngày (với chỉ số lưu lượng như Revenue/NetIncome) để tránh lấy nhầm số liệu quý (Q4) hay số liệu cộng dồn sai.
- Mỗi chỉ số có danh sách tag US-GAAP fallback rõ ràng (VD Revenue: `RevenueFromContractWithCustomerExcludingAssessedTax`, `Revenues`, `SalesRevenueNet`).
- Nếu một chỉ số không có cho năm nào đó → để `NULL` (KHÔNG tự điền 0).
- Sau khi build DB, in bảng `annual_financials` ra terminal để người dùng đối chiếu chéo nhanh với 10-K thật.

## 4. Xử lý văn bản 10-K (Unstructured RAG)
- Chỉ trích 2 mục giàu thông tin nhất cho câu hỏi phân tích:
  - **`item_1a_risks`**: Item 1A. Risk Factors
  - **`item_7_mda`**: Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations
- Loại bỏ HTML tags, script/style, bảng rác chỉ toàn số không ngữ cảnh (số liệu đã có trong SQLite), chuẩn hoá khoảng trắng.
- Chunking: tách theo đoạn văn, `max_chars = 1500`, `overlap_chars = 200`.
- `chunk_id = f"{ticker}_{fiscal_year}_{section}::{index:04d}"` (xác định, ổn định).
- Validate dữ liệu trước khi index: không chunk rỗng, kiểm tra mỗi `(ticker, fiscal_year)` phải có cả `item_1a_risks` và `item_7_mda` (thiếu thì báo warning rõ).

## 5. Lưu trữ
```
data/raw/sec/
├── manifest.jsonl
├── companyfacts/<TICKER>.json
└── filings/<TICKER>_FY<YYYY>_10k.htm
data/processed/
├── financials.db
└── chunks.jsonl
data/index/
├── qdrant/
└── bm25.pkl
```
