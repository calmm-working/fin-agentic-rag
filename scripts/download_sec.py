"""Download SEC EDGAR XBRL companyfacts and recent 10-K filings for NVDA, AAPL, MSFT.

Usage:
    uv run python scripts/download_sec.py
    uv run python scripts/download_sec.py --tickers NVDA AAPL MSFT --years 3
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from fin_agent.config import get_settings

logger = logging.getLogger(__name__)

SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_ARCHIVES_URL = (
    "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession_no_dashes}/{primary_doc}"
)


@dataclass(frozen=True)
class CompanyInfo:
    ticker: str
    name: str
    cik: str
    fiscal_year_end_month: int


COMPANIES: dict[str, CompanyInfo] = {
    "NVDA": CompanyInfo("NVDA", "NVIDIA Corporation", "0001045810", 1),
    "AAPL": CompanyInfo("AAPL", "Apple Inc.", "0000320193", 9),
    "MSFT": CompanyInfo("MSFT", "Microsoft Corporation", "0000789019", 6),
    "GOOGL": CompanyInfo("GOOGL", "Alphabet Inc.", "0001652044", 12),
    "AMZN": CompanyInfo("AMZN", "Amazon.com, Inc.", "0001018724", 12),
    "META": CompanyInfo("META", "Meta Platforms, Inc.", "0001326801", 12),
    "AMD": CompanyInfo("AMD", "Advanced Micro Devices, Inc.", "0000002488", 12),
    "V": CompanyInfo("V", "Visa Inc.", "0001403161", 9),
    "WMT": CompanyInfo("WMT", "Walmart Inc.", "0000104169", 1),
    "JNJ": CompanyInfo("JNJ", "Johnson & Johnson", "0000200406", 12),
}

DEFAULT_TICKERS: list[str] = list(COMPANIES.keys())


def validate_user_agent(user_agent: str) -> str:
    """Validate SEC EDGAR User-Agent string (must include app name and contact email)."""
    cleaned = user_agent.strip()
    if not cleaned or "@" not in cleaned or "example.com" in cleaned.lower():
        raise ValueError(
            "Invalid SEC_USER_AGENT. Set SEC_USER_AGENT in .env to a real identifier "
            "with your contact email (e.g. 'FinAgenticRAG your.name@domain.com')."
        )
    return cleaned


def extract_recent_10k_filings(
    submissions: dict[str, Any],
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Extract the most recent `limit` 10-K filings from a SEC submissions JSON payload."""
    recent = submissions.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    accessions = recent.get("accessionNumber", [])
    primary_docs = recent.get("primaryDocument", [])
    filing_dates = recent.get("filingDate", [])
    report_dates = recent.get("reportDate", [])

    candidates: list[dict[str, Any]] = []
    for form, acc, doc, fdate, rdate in zip(
        forms, accessions, primary_docs, filing_dates, report_dates, strict=False
    ):
        if form != "10-K" or not acc or not doc:
            continue
        date_for_fy = rdate or fdate
        if not date_for_fy or len(date_for_fy) < 4 or not date_for_fy[:4].isdigit():
            continue
        candidates.append(
            {
                "accession_number": acc,
                "primary_document": doc,
                "filing_date": fdate,
                "report_date": rdate or fdate,
                "fiscal_year": int(date_for_fy[:4]),
            }
        )

    candidates.sort(key=lambda item: item["filing_date"], reverse=True)

    # Keep one 10-K per fiscal year, newest first, up to `limit`.
    selected: list[dict[str, Any]] = []
    seen_years: set[int] = set()
    for item in candidates:
        fy = item["fiscal_year"]
        if fy in seen_years:
            continue
        seen_years.add(fy)
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


def _fetch_with_retry(
    client: httpx.Client,
    url: str,
    delay_seconds: float,
    max_retries: int = 3,
) -> httpx.Response:
    """GET a URL with polite rate limiting and retry on transient 429/5xx errors."""
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        if delay_seconds > 0:
            time.sleep(delay_seconds)
        try:
            response = client.get(url)
            if response.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                backoff = max(delay_seconds, 0.5) * attempt
                logger.warning(
                    "HTTP %s for %s (attempt %d/%d); retrying in %.2fs",
                    response.status_code,
                    url,
                    attempt,
                    max_retries,
                    backoff,
                )
                time.sleep(backoff)
                continue
            response.raise_for_status()
            return response
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt >= max_retries:
                raise
            backoff = max(delay_seconds, 0.5) * attempt
            logger.warning(
                "Request error for %s (%s), attempt %d/%d; retrying in %.2fs",
                url,
                exc,
                attempt,
                max_retries,
                backoff,
            )
            time.sleep(backoff)
    assert last_exc is not None
    raise last_exc


def download_company_sec_data(
    company: CompanyInfo,
    output_dir: Path,
    client: httpx.Client,
    num_years: int = 3,
    delay_seconds: float = 0.35,
    force: bool = False,
) -> list[dict[str, Any]]:
    """Download XBRL companyfacts JSON and `num_years` recent 10-K HTML filings."""
    facts_dir = output_dir / "companyfacts"
    filings_dir = output_dir / "filings"
    facts_dir.mkdir(parents=True, exist_ok=True)
    filings_dir.mkdir(parents=True, exist_ok=True)

    records: list[dict[str, Any]] = []
    now_iso = datetime.now(UTC).isoformat()

    # 1. XBRL Company Facts JSON
    facts_url = SEC_COMPANYFACTS_URL.format(cik=company.cik)
    facts_path = facts_dir / f"{company.ticker}.json"
    if force or not facts_path.exists() or facts_path.stat().st_size == 0:
        logger.info("Downloading XBRL companyfacts for %s from %s", company.ticker, facts_url)
        resp = _fetch_with_retry(client, facts_url, delay_seconds=delay_seconds)
        facts_path.write_bytes(resp.content)
    else:
        logger.info("Using cached XBRL companyfacts for %s at %s", company.ticker, facts_path)

    records.append(
        {
            "ticker": company.ticker,
            "cik": company.cik,
            "company_name": company.name,
            "record_type": "companyfacts",
            "fiscal_year": None,
            "report_date": None,
            "filing_date": None,
            "accession_number": None,
            "source_url": facts_url,
            "local_path": facts_path.as_posix(),
            "size_bytes": facts_path.stat().st_size,
            "downloaded_at": now_iso,
        }
    )

    # 2. Submissions JSON -> 3 most recent 10-K filings
    subs_url = SEC_SUBMISSIONS_URL.format(cik=company.cik)
    logger.info("Fetching submissions list for %s from %s", company.ticker, subs_url)
    subs_resp = _fetch_with_retry(client, subs_url, delay_seconds=delay_seconds)
    recent_10ks = extract_recent_10k_filings(subs_resp.json(), limit=num_years)
    if len(recent_10ks) < num_years:
        logger.warning(
            "Expected %d 10-K filings for %s, found %d",
            num_years,
            company.ticker,
            len(recent_10ks),
        )

    cik_int = int(company.cik)
    for filing in recent_10ks:
        acc_no_dashes = filing["accession_number"].replace("-", "")
        filing_url = SEC_ARCHIVES_URL.format(
            cik_int=cik_int,
            accession_no_dashes=acc_no_dashes,
            primary_doc=filing["primary_document"],
        )
        fy = filing["fiscal_year"]
        filing_path = filings_dir / f"{company.ticker}_FY{fy}_10k.htm"

        if force or not filing_path.exists() or filing_path.stat().st_size == 0:
            logger.info("Downloading %s FY%d 10-K from %s", company.ticker, fy, filing_url)
            filing_resp = _fetch_with_retry(client, filing_url, delay_seconds=delay_seconds)
            filing_path.write_bytes(filing_resp.content)
        else:
            logger.info("Using cached %s FY%d 10-K at %s", company.ticker, fy, filing_path)

        records.append(
            {
                "ticker": company.ticker,
                "cik": company.cik,
                "company_name": company.name,
                "record_type": "10-K",
                "fiscal_year": fy,
                "report_date": filing["report_date"],
                "filing_date": filing["filing_date"],
                "accession_number": filing["accession_number"],
                "source_url": filing_url,
                "local_path": filing_path.as_posix(),
                "size_bytes": filing_path.stat().st_size,
                "downloaded_at": now_iso,
            }
        )

    return records


def download_all(
    tickers: list[str],
    output_dir: Path,
    user_agent: str,
    num_years: int = 3,
    delay_seconds: float = 0.35,
    force: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Download SEC data for all requested tickers and write `manifest.jsonl`."""
    valid_ua = validate_user_agent(user_agent)
    output_dir.mkdir(parents=True, exist_ok=True)

    headers = {
        "User-Agent": valid_ua,
        "Accept-Encoding": "gzip, deflate",
    }

    all_records: list[dict[str, Any]] = []
    with httpx.Client(
        headers=headers,
        timeout=60.0,
        follow_redirects=True,
        transport=transport,
    ) as client:
        for ticker in tickers:
            key = ticker.upper()
            if key not in COMPANIES:
                raise ValueError(f"Unsupported ticker: {ticker}. Supported: {sorted(COMPANIES)}")
            company = COMPANIES[key]
            company_records = download_company_sec_data(
                company=company,
                output_dir=output_dir,
                client=client,
                num_years=num_years,
                delay_seconds=delay_seconds,
                force=force,
            )
            all_records.extend(company_records)

    manifest_path = output_dir / "manifest.jsonl"
    with manifest_path.open("w", encoding="utf-8") as fh:
        for rec in all_records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    logger.info("Wrote %d manifest records to %s", len(all_records), manifest_path)
    return all_records


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Download SEC EDGAR 10-K filings and XBRL facts.")
    parser.add_argument(
        "--tickers",
        nargs="+",
        default=DEFAULT_TICKERS,
        help="Tickers to download (default: 10 S&P 500 companies).",
    )
    parser.add_argument(
        "--years",
        type=int,
        default=3,
        help="Number of most recent 10-K filings per company (default: 3).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.35,
        help="Delay between SEC HTTP requests in seconds (default: 0.35).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download files even if they already exist locally.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    output_dir = settings.data_dir / "raw" / "sec"
    download_all(
        tickers=args.tickers,
        output_dir=output_dir,
        user_agent=settings.sec_user_agent,
        num_years=args.years,
        delay_seconds=args.delay,
        force=args.force,
    )


if __name__ == "__main__":
    main()
