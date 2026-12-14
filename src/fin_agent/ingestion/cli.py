"""CLI entry point for ingesting SEC EDGAR XBRL -> SQLite and 10-K -> chunks.jsonl.

Usage:
    uv run python -m fin_agent.ingestion.cli
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from fin_agent.config import get_settings
from fin_agent.ingestion.chunker import build_filing_chunks
from fin_agent.ingestion.models import (
    AnnualFinancialRecord,
    FilingChunk,
    QuarterlyFinancialRecord,
)
from fin_agent.ingestion.sec_10k import parse_10k_file
from fin_agent.ingestion.sec_xbrl import (
    extract_annual_financials,
    extract_quarterly_financials,
    load_companyfacts,
    write_financials_db,
)

logger = logging.getLogger(__name__)

EXPECTED_SECTIONS = ("item_1a_risks", "item_7_mda")


def _load_manifest(manifest_path: Path) -> list[dict[str, Any]]:
    if not manifest_path.exists():
        raise FileNotFoundError(f"SEC manifest not found at {manifest_path}. Run `download` first.")
    records: list[dict[str, Any]] = []
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            records.append(json.loads(line))
    return records


def _format_num(val: float | None) -> str:
    if val is None:
        return "NULL"
    return f"{val:,.2f}"


def render_financials_table(records: list[AnnualFinancialRecord]) -> None:
    """Print a compact summary table of `annual_financials` to the terminal for verification."""
    console = Console(width=140)
    table = Table(title="annual_financials (MUSD, except EPS in USD/share)")
    table.add_column("Ticker", style="bold cyan")
    table.add_column("FY", justify="right")
    table.add_column("Period End")
    table.add_column("Revenue", justify="right")
    table.add_column("Gross Profit", justify="right")
    table.add_column("Op Income", justify="right")
    table.add_column("Net Income", justify="right")
    table.add_column("EPS Dil", justify="right")
    table.add_column("Cash", justify="right")
    table.add_column("Op CF", justify="right")

    for rec in sorted(records, key=lambda r: (r.ticker, r.fiscal_year)):
        table.add_row(
            rec.ticker,
            str(rec.fiscal_year),
            rec.period_end_date,
            _format_num(rec.revenue_musd),
            _format_num(rec.gross_profit_musd),
            _format_num(rec.operating_income_musd),
            _format_num(rec.net_income_musd),
            _format_num(rec.eps_diluted),
            _format_num(rec.cash_and_equivalents_musd),
            _format_num(rec.operating_cash_flow_musd),
        )
    console.print(table)


def run_ingestion(
    raw_sec_dir: Path,
    db_path: Path,
    chunks_path: Path,
    max_chars: int = 1500,
    overlap_chars: int = 200,
) -> tuple[list[AnnualFinancialRecord], list[FilingChunk]]:
    """Run full offline ingestion from `raw_sec_dir` into `db_path` and `chunks_path`."""
    manifest = _load_manifest(raw_sec_dir / "manifest.jsonl")

    facts_by_ticker: dict[str, Path] = {}
    filings_by_ticker: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for entry in manifest:
        ticker = str(entry["ticker"]).upper()
        local_path = Path(entry["local_path"])
        if not local_path.is_absolute() and not local_path.exists():
            # Allow relative paths rooted at raw_sec_dir's parent workspace
            candidate = raw_sec_dir / local_path.name
            if candidate.exists():
                local_path = candidate

        if entry.get("record_type") == "companyfacts":
            facts_by_ticker[ticker] = local_path
        elif entry.get("record_type") == "10-K":
            entry_copy = dict(entry)
            entry_copy["resolved_path"] = local_path
            filings_by_ticker[ticker].append(entry_copy)

    # 1. XBRL -> SQLite (annual 5 years + quarterly 10-Q up to 16 quarters)
    all_financials: list[AnnualFinancialRecord] = []
    all_quarterly: list[QuarterlyFinancialRecord] = []
    for ticker, filings in sorted(filings_by_ticker.items()):
        facts_path = facts_by_ticker.get(ticker)
        if facts_path is None or not facts_path.exists():
            logger.warning("Missing companyfacts JSON for %s; skipping SQLite rows", ticker)
            continue

        filing_years = sorted({int(f["fiscal_year"]) for f in filings})
        if filing_years:
            max_fy = max(filing_years)
            target_years = sorted(set(filing_years) | {max_fy - i for i in range(5)})
        else:
            target_years = []
        period_overrides = {
            int(f["fiscal_year"]): str(f["report_date"]) for f in filings if f.get("report_date")
        }
        companyfacts = load_companyfacts(facts_path)
        rows = extract_annual_financials(
            companyfacts=companyfacts,
            ticker=ticker,
            fiscal_years=target_years,
            period_end_overrides=period_overrides,
        )
        # Keep rows that actually have core financial data (revenue or net income)
        valid_rows = [
            r
            for r in rows
            if r.fiscal_year in filing_years
            or r.revenue_musd is not None
            or r.net_income_musd is not None
        ]
        all_financials.extend(valid_rows)
        all_quarterly.extend(
            extract_quarterly_financials(companyfacts=companyfacts, ticker=ticker, max_quarters=16)
        )

    write_financials_db(
        db_path=db_path,
        records=all_financials,
        quarterly_records=all_quarterly,
    )

    # 2. 10-K HTML -> Chunks JSONL
    all_chunks: list[FilingChunk] = []
    for ticker, filings in sorted(filings_by_ticker.items()):
        for filing in sorted(filings, key=lambda f: int(f["fiscal_year"])):
            fy = int(filing["fiscal_year"])
            filing_path: Path = filing["resolved_path"]
            source_url = str(filing.get("source_url", ""))

            if not filing_path.exists():
                logger.warning("Missing 10-K HTML for %s FY%d at %s", ticker, fy, filing_path)
                continue

            sections = parse_10k_file(filing_path)
            for expected in EXPECTED_SECTIONS:
                if expected not in sections:
                    logger.warning(
                        "Missing section '%s' for %s FY%d (%s)",
                        expected,
                        ticker,
                        fy,
                        filing_path,
                    )

            for section_name, section_text in sections.items():
                built = build_filing_chunks(
                    ticker=ticker,
                    fiscal_year=fy,
                    section=section_name,
                    text=section_text,
                    source_url=source_url,
                    max_chars=max_chars,
                    overlap_chars=overlap_chars,
                )
                all_chunks.extend(built)

    chunks_path.parent.mkdir(parents=True, exist_ok=True)
    with chunks_path.open("w", encoding="utf-8") as fh:
        for chunk in all_chunks:
            fh.write(chunk.model_dump_json() + "\n")

    logger.info(
        "Ingestion complete: %d financial rows -> %s, %d chunks -> %s",
        len(all_financials),
        db_path,
        len(all_chunks),
        chunks_path,
    )
    return all_financials, all_chunks


def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    raw_sec_dir = settings.data_dir / "raw" / "sec"
    chunks_path = settings.data_dir / "processed" / "chunks.jsonl"
    financials, chunks = run_ingestion(
        raw_sec_dir=raw_sec_dir,
        db_path=settings.db_path,
        chunks_path=chunks_path,
    )
    render_financials_table(financials)
    logger.info("Total chunks written: %d", len(chunks))


if __name__ == "__main__":
    main()
