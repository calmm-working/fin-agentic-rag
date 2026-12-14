"""Data models for SEC 10-K chunks and annual financial records."""

from __future__ import annotations

from pydantic import BaseModel


class FilingChunk(BaseModel):
    """A normalized text chunk extracted from a 10-K filing section."""

    chunk_id: str  # f"{ticker}_{fiscal_year}_{section}::{index:04d}"
    ticker: str  # "NVDA" | "AAPL" | "MSFT"
    fiscal_year: int
    section: str  # "item_1a_risks" | "item_7_mda"
    text: str
    source_url: str


class AnnualFinancialRecord(BaseModel):
    """One annual row in the `annual_financials` SQLite table."""

    ticker: str
    fiscal_year: int
    period_end_date: str  # YYYY-MM-DD
    revenue_musd: float | None = None
    cost_of_revenue_musd: float | None = None
    gross_profit_musd: float | None = None
    rd_expense_musd: float | None = None
    operating_income_musd: float | None = None
    net_income_musd: float | None = None
    eps_diluted: float | None = None
    cash_and_equivalents_musd: float | None = None
    total_assets_musd: float | None = None
    total_liabilities_musd: float | None = None
    operating_cash_flow_musd: float | None = None


class QuarterlyFinancialRecord(BaseModel):
    """One quarterly row in the `quarterly_financials` SQLite table (10-Q XBRL)."""

    ticker: str
    fiscal_year: int
    fiscal_quarter: int  # 1, 2, 3, or 4
    period_end_date: str  # YYYY-MM-DD
    revenue_musd: float | None = None
    operating_income_musd: float | None = None
    net_income_musd: float | None = None
    eps_diluted: float | None = None
    operating_cash_flow_musd: float | None = None
