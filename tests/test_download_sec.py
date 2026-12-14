"""Unit tests for SEC EDGAR downloader using mocked HTTP transport (task T02)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.download_sec import (  # noqa: E402
    download_all,
    extract_recent_10k_filings,
    validate_user_agent,
)


def _sample_submissions(ticker: str) -> dict:
    return {
        "cik": "0001045810",
        "filings": {
            "recent": {
                "form": ["10-Q", "10-K", "10-K", "8-K", "10-K", "10-K"],
                "accessionNumber": [
                    "0001045810-25-000099",
                    "0001045810-25-000023",
                    "0001045810-24-000029",
                    "0001045810-23-000050",
                    "0001045810-23-000017",
                    "0001045810-22-000036",
                ],
                "primaryDocument": [
                    f"{ticker.lower()}-q1.htm",
                    f"{ticker.lower()}-2025.htm",
                    f"{ticker.lower()}-2024.htm",
                    f"{ticker.lower()}-8k.htm",
                    f"{ticker.lower()}-2023.htm",
                    f"{ticker.lower()}-2022.htm",
                ],
                "filingDate": [
                    "2025-05-28",
                    "2025-02-26",
                    "2024-02-21",
                    "2023-08-10",
                    "2023-02-24",
                    "2022-03-18",
                ],
                "reportDate": [
                    "2025-04-27",
                    "2025-01-26",
                    "2024-01-28",
                    "2023-08-01",
                    "2023-01-29",
                    "2022-01-30",
                ],
            }
        },
    }


def test_validate_user_agent_rejects_empty_or_placeholder() -> None:
    with pytest.raises(ValueError):
        validate_user_agent("")
    with pytest.raises(ValueError):
        validate_user_agent("FinAgenticRAG your.email@example.com")
    with pytest.raises(ValueError):
        validate_user_agent("FinAgenticRAG no-email")

    valid = "FinAgenticRAG alice@company.org"
    assert validate_user_agent(valid) == valid


def test_extract_recent_10k_filings_picks_top_3_by_filing_date() -> None:
    filings = extract_recent_10k_filings(_sample_submissions("NVDA"), limit=3)
    assert [f["fiscal_year"] for f in filings] == [2025, 2024, 2023]
    assert filings[0]["accession_number"] == "0001045810-25-000023"
    assert filings[0]["primary_document"] == "nvda-2025.htm"


def test_download_all_writes_files_and_manifest_with_sec_header(tmp_path: Path) -> None:
    seen_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers.get("User-Agent", ""))
        url = str(request.url)
        if "/api/xbrl/companyfacts/" in url:
            return httpx.Response(200, json={"entityName": "Mock Corp", "facts": {"us-gaap": {}}})
        if "/submissions/" in url:
            ticker = "NVDA" if "1045810" in url else "AAPL"
            return httpx.Response(200, json=_sample_submissions(ticker))
        if "/Archives/edgar/data/" in url:
            return httpx.Response(
                200,
                text="<html><body><h1>Item 1A. Risk Factors</h1><p>Sample text.</p></body></html>",
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    records = download_all(
        tickers=["NVDA", "AAPL"],
        output_dir=tmp_path,
        user_agent="FinAgenticRAG alice@company.org",
        num_years=3,
        delay_seconds=0.0,
        transport=transport,
    )

    # 2 companies * (1 companyfacts + 3 10-Ks) = 8 records
    assert len(records) == 8
    assert all(ua == "FinAgenticRAG alice@company.org" for ua in seen_headers)

    # Verify directory layout matches DATA_SPEC.md section 5
    assert (tmp_path / "companyfacts" / "NVDA.json").exists()
    assert (tmp_path / "companyfacts" / "AAPL.json").exists()
    assert (tmp_path / "filings" / "NVDA_FY2025_10k.htm").exists()
    assert (tmp_path / "filings" / "NVDA_FY2024_10k.htm").exists()
    assert (tmp_path / "filings" / "NVDA_FY2023_10k.htm").exists()
    assert (tmp_path / "filings" / "AAPL_FY2025_10k.htm").exists()

    manifest_lines = (tmp_path / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(manifest_lines) == 8
    parsed = [json.loads(line) for line in manifest_lines]
    ten_k_records = [r for r in parsed if r["record_type"] == "10-K"]
    assert len(ten_k_records) == 6
    assert all(r["size_bytes"] > 0 for r in parsed)


def test_download_all_rejects_unsupported_ticker(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unsupported ticker"):
        download_all(
            tickers=["TSLA"],
            output_dir=tmp_path,
            user_agent="FinAgenticRAG alice@company.org",
            delay_seconds=0.0,
        )
