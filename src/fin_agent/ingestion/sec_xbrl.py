"""Extract normalized annual US-GAAP metrics from SEC EDGAR XBRL companyfacts JSON."""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from fin_agent.ingestion.models import AnnualFinancialRecord, QuarterlyFinancialRecord
from fin_agent.sql.schema import init_db

logger = logging.getLogger(__name__)

# US-GAAP fallback tag lists per metric column.
# Tuple format: (column_name, unit_key, is_duration, scale_divisor, candidate_tags)
METRIC_SPECS: tuple[tuple[str, str, bool, float, tuple[str, ...]], ...] = (
    (
        "revenue_musd",
        "USD",
        True,
        1_000_000.0,
        (
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
        ),
    ),
    (
        "cost_of_revenue_musd",
        "USD",
        True,
        1_000_000.0,
        (
            "CostOfGoodsAndServicesSold",
            "CostOfRevenue",
            "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
        ),
    ),
    (
        "gross_profit_musd",
        "USD",
        True,
        1_000_000.0,
        ("GrossProfit",),
    ),
    (
        "rd_expense_musd",
        "USD",
        True,
        1_000_000.0,
        (
            "ResearchAndDevelopmentExpense",
            "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
        ),
    ),
    (
        "operating_income_musd",
        "USD",
        True,
        1_000_000.0,
        ("OperatingIncomeLoss",),
    ),
    (
        "net_income_musd",
        "USD",
        True,
        1_000_000.0,
        ("NetIncomeLoss", "ProfitLoss"),
    ),
    (
        "eps_diluted",
        "USD/shares",
        True,
        1.0,
        ("EarningsPerShareDiluted",),
    ),
    (
        "cash_and_equivalents_musd",
        "USD",
        False,
        1_000_000.0,
        (
            "CashAndCashEquivalentsAtCarryingValue",
            "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        ),
    ),
    (
        "total_assets_musd",
        "USD",
        False,
        1_000_000.0,
        ("Assets",),
    ),
    (
        "total_liabilities_musd",
        "USD",
        False,
        1_000_000.0,
        ("Liabilities",),
    ),
    (
        "operating_cash_flow_musd",
        "USD",
        True,
        1_000_000.0,
        (
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        ),
    ),
)

COMPANY_META: dict[str, tuple[str, str, int]] = {
    "NVDA": ("0001045810", "NVIDIA Corporation", 1),
    "AAPL": ("0000320193", "Apple Inc.", 9),
    "MSFT": ("0000789019", "Microsoft Corporation", 6),
    "GOOGL": ("0001652044", "Alphabet Inc.", 12),
    "AMZN": ("0001018724", "Amazon.com, Inc.", 12),
    "META": ("0001326801", "Meta Platforms, Inc.", 12),
    "AMD": ("0000002488", "Advanced Micro Devices, Inc.", 12),
    "V": ("0001403161", "Visa Inc.", 9),
    "WMT": ("0000104169", "Walmart Inc.", 1),
    "JNJ": ("0000200406", "Johnson & Johnson", 12),
}

QUARTERLY_METRIC_SPECS: tuple[tuple[str, str, float, tuple[str, ...]], ...] = (
    (
        "revenue_musd",
        "USD",
        1_000_000.0,
        (
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
        ),
    ),
    ("operating_income_musd", "USD", 1_000_000.0, ("OperatingIncomeLoss",)),
    ("net_income_musd", "USD", 1_000_000.0, ("NetIncomeLoss", "ProfitLoss")),
    ("eps_diluted", "USD/shares", 1.0, ("EarningsPerShareDiluted",)),
    (
        "operating_cash_flow_musd",
        "USD",
        1_000_000.0,
        (
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        ),
    ),
)


def _parse_iso_date(value: str | None) -> date | None:
    if not value or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _is_valid_annual_entry(
    entry: dict[str, Any],
    is_duration: bool,
    target_year: int,
    fiscal_year_end_month: int | None = None,
) -> tuple[bool, str]:
    """Check whether a single XBRL fact entry belongs to the target 10-K fiscal year."""
    if entry.get("form") != "10-K":
        return False, ""
    if entry.get("fp") != "FY":
        return False, ""

    end_str = entry.get("end")
    end_dt = _parse_iso_date(end_str)
    if end_dt is None or end_dt.year != target_year:
        return False, ""

    if is_duration:
        start_dt = _parse_iso_date(entry.get("start"))
        if start_dt is None:
            return False, ""
        duration_days = (end_dt - start_dt).days
        if not (340 <= duration_days <= 385):
            return False, ""
    else:
        # Instant balance-sheet fact: match FY-end month (+/- 1 month for 52/53-week calendars)
        if fiscal_year_end_month is not None:
            diff = abs(end_dt.month - fiscal_year_end_month)
            if min(diff, 12 - diff) > 1:
                return False, ""

    val = entry.get("val")
    if not isinstance(val, int | float):
        return False, ""

    return True, end_dt.isoformat()


def _extract_metric_for_year(
    us_gaap: dict[str, Any],
    tags: tuple[str, ...],
    unit_key: str,
    is_duration: bool,
    scale_divisor: float,
    target_year: int,
    fiscal_year_end_month: int | None = None,
) -> tuple[float | None, str | None]:
    """Return `(scaled_value, period_end_date)` using the first matching tag in fallback order."""
    for tag in tags:
        tag_obj = us_gaap.get(tag)
        if not isinstance(tag_obj, dict):
            continue
        units = tag_obj.get("units", {})
        entries = units.get(unit_key, [])
        if not isinstance(entries, list):
            continue

        matches: list[tuple[str, str, float]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            ok, end_iso = _is_valid_annual_entry(
                entry,
                is_duration=is_duration,
                target_year=target_year,
                fiscal_year_end_month=fiscal_year_end_month,
            )
            if ok:
                filed = str(entry.get("filed") or "")
                matches.append((filed, end_iso, float(entry["val"])))

        if matches:
            # Prefer the most recently filed 10-K (captures any subsequent restatements).
            matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
            _, best_end, raw_val = matches[0]
            return round(raw_val / scale_divisor, 2), best_end

    return None, None


def extract_annual_financials(
    companyfacts: dict[str, Any],
    ticker: str,
    fiscal_years: list[int],
    fiscal_year_end_month: int | None = None,
    period_end_overrides: dict[int, str] | None = None,
) -> list[AnnualFinancialRecord]:
    """Extract `AnnualFinancialRecord` rows for the requested fiscal years."""
    us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
    if not isinstance(us_gaap, dict):
        us_gaap = {}

    if fiscal_year_end_month is None and ticker.upper() in COMPANY_META:
        fiscal_year_end_month = COMPANY_META[ticker.upper()][2]

    records: list[AnnualFinancialRecord] = []
    for fy in sorted(fiscal_years):
        values: dict[str, float | None] = {}
        observed_end_dates: list[str] = []

        for col, unit_key, is_duration, divisor, tags in METRIC_SPECS:
            val, end_iso = _extract_metric_for_year(
                us_gaap=us_gaap,
                tags=tags,
                unit_key=unit_key,
                is_duration=is_duration,
                scale_divisor=divisor,
                target_year=fy,
                fiscal_year_end_month=fiscal_year_end_month,
            )
            values[col] = val
            if end_iso:
                observed_end_dates.append(end_iso)

        period_end = ""
        if period_end_overrides and fy in period_end_overrides:
            period_end = period_end_overrides[fy]
        elif observed_end_dates:
            period_end = max(set(observed_end_dates), key=observed_end_dates.count)
        else:
            period_end = f"{fy}-12-31"

        records.append(
            AnnualFinancialRecord(
                ticker=ticker.upper(),
                fiscal_year=fy,
                period_end_date=period_end,
                **values,
            )
        )
    return records


def extract_quarterly_financials(
    companyfacts: dict[str, Any],
    ticker: str,
    max_quarters: int = 16,
) -> list[QuarterlyFinancialRecord]:
    """Extract recent single-quarter (~90-day) 10-Q US-GAAP metrics from companyfacts JSON."""
    us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
    if not isinstance(us_gaap, dict):
        return []

    # Map (fy, fq) -> {col: (filed, end_date, val)}
    buckets: dict[tuple[int, int], dict[str, tuple[str, str, float]]] = {}
    end_dates: dict[tuple[int, int], str] = {}

    for col, unit_key, divisor, tags in QUARTERLY_METRIC_SPECS:
        for tag in tags:
            tag_data = us_gaap.get(tag)
            if not isinstance(tag_data, dict):
                continue
            entries = tag_data.get("units", {}).get(unit_key, [])
            for item in entries:
                form = str(item.get("form", ""))
                if form not in ("10-Q", "10-Q/A"):
                    continue
                fp = str(item.get("fp", "")).upper()
                if fp not in ("Q1", "Q2", "Q3", "Q4"):
                    continue
                fy_raw = item.get("fy")
                if not isinstance(fy_raw, int):
                    continue
                start_s = str(item.get("start", ""))
                end_s = str(item.get("end", ""))
                val = item.get("val")
                if not start_s or not end_s or not isinstance(val, int | float):
                    continue
                try:
                    dur = (date.fromisoformat(end_s) - date.fromisoformat(start_s)).days
                except ValueError:
                    continue
                # Single-quarter duration (~65 to 115 days); skip YTD 6m/9m durations
                if not (65 <= dur <= 115):
                    continue
                fq = int(fp[1])
                key = (fy_raw, fq)
                filed = str(item.get("filed", ""))
                scaled = round(float(val) / divisor, 4)
                slot = buckets.setdefault(key, {})
                prev = slot.get(col)
                if prev is None or (filed, end_s) > (prev[0], prev[1]):
                    slot[col] = (filed, end_s, scaled)
                if key not in end_dates or end_s > end_dates[key]:
                    end_dates[key] = end_s

    sorted_keys = sorted(buckets.keys(), reverse=True)[:max_quarters]
    results: list[QuarterlyFinancialRecord] = []
    for fy, fq in sorted(sorted_keys):
        slot = buckets[(fy, fq)]
        results.append(
            QuarterlyFinancialRecord(
                ticker=ticker.upper(),
                fiscal_year=fy,
                fiscal_quarter=fq,
                period_end_date=end_dates.get((fy, fq), f"{fy}-01-01"),
                revenue_musd=slot["revenue_musd"][2] if "revenue_musd" in slot else None,
                operating_income_musd=(
                    slot["operating_income_musd"][2] if "operating_income_musd" in slot else None
                ),
                net_income_musd=slot["net_income_musd"][2] if "net_income_musd" in slot else None,
                eps_diluted=slot["eps_diluted"][2] if "eps_diluted" in slot else None,
                operating_cash_flow_musd=(
                    slot["operating_cash_flow_musd"][2]
                    if "operating_cash_flow_musd" in slot
                    else None
                ),
            )
        )
    return results


def load_companyfacts(path: Path) -> dict[str, Any]:
    """Read a downloaded SEC EDGAR XBRL companyfacts JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


def write_financials_db(
    db_path: Path,
    records: list[AnnualFinancialRecord],
    companies: dict[str, tuple[str, str, int]] | None = None,
    quarterly_records: list[QuarterlyFinancialRecord] | None = None,
) -> None:
    """Initialize SQLite schema and upsert companies, annual, and quarterly financial rows."""
    init_db(db_path)
    meta_map = companies or COMPANY_META
    q_records = quarterly_records or []
    tickers_present = sorted({r.ticker for r in records} | {q.ticker for q in q_records})

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        for ticker in tickers_present:
            cik, name, fy_end_month = meta_map.get(ticker, ("0000000000", ticker, 12))
            conn.execute(
                """
                INSERT INTO companies (ticker, cik, name, fiscal_year_end_month)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(ticker) DO UPDATE SET
                    cik = excluded.cik,
                    name = excluded.name,
                    fiscal_year_end_month = excluded.fiscal_year_end_month
                """,
                (ticker, cik, name, fy_end_month),
            )

        for rec in records:
            conn.execute(
                """
                INSERT INTO annual_financials (
                    ticker, fiscal_year, period_end_date,
                    revenue_musd, cost_of_revenue_musd, gross_profit_musd,
                    rd_expense_musd, operating_income_musd, net_income_musd,
                    eps_diluted, cash_and_equivalents_musd, total_assets_musd,
                    total_liabilities_musd, operating_cash_flow_musd
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticker, fiscal_year) DO UPDATE SET
                    period_end_date = excluded.period_end_date,
                    revenue_musd = excluded.revenue_musd,
                    cost_of_revenue_musd = excluded.cost_of_revenue_musd,
                    gross_profit_musd = excluded.gross_profit_musd,
                    rd_expense_musd = excluded.rd_expense_musd,
                    operating_income_musd = excluded.operating_income_musd,
                    net_income_musd = excluded.net_income_musd,
                    eps_diluted = excluded.eps_diluted,
                    cash_and_equivalents_musd = excluded.cash_and_equivalents_musd,
                    total_assets_musd = excluded.total_assets_musd,
                    total_liabilities_musd = excluded.total_liabilities_musd,
                    operating_cash_flow_musd = excluded.operating_cash_flow_musd
                """,
                (
                    rec.ticker,
                    rec.fiscal_year,
                    rec.period_end_date,
                    rec.revenue_musd,
                    rec.cost_of_revenue_musd,
                    rec.gross_profit_musd,
                    rec.rd_expense_musd,
                    rec.operating_income_musd,
                    rec.net_income_musd,
                    rec.eps_diluted,
                    rec.cash_and_equivalents_musd,
                    rec.total_assets_musd,
                    rec.total_liabilities_musd,
                    rec.operating_cash_flow_musd,
                ),
            )

        for qrec in q_records:
            conn.execute(
                """
                INSERT INTO quarterly_financials (
                    ticker, fiscal_year, fiscal_quarter, period_end_date,
                    revenue_musd, operating_income_musd, net_income_musd,
                    eps_diluted, operating_cash_flow_musd
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticker, fiscal_year, fiscal_quarter) DO UPDATE SET
                    period_end_date = excluded.period_end_date,
                    revenue_musd = excluded.revenue_musd,
                    operating_income_musd = excluded.operating_income_musd,
                    net_income_musd = excluded.net_income_musd,
                    eps_diluted = excluded.eps_diluted,
                    operating_cash_flow_musd = excluded.operating_cash_flow_musd
                """,
                (
                    qrec.ticker,
                    qrec.fiscal_year,
                    qrec.fiscal_quarter,
                    qrec.period_end_date,
                    qrec.revenue_musd,
                    qrec.operating_income_musd,
                    qrec.net_income_musd,
                    qrec.eps_diluted,
                    qrec.operating_cash_flow_musd,
                ),
            )
        conn.commit()
    logger.info(
        "Wrote %d annual_financials and %d quarterly_financials rows to %s",
        len(records),
        len(q_records),
        db_path,
    )
