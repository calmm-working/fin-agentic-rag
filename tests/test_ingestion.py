"""Unit tests for SEC XBRL extraction, 10-K HTML parsing, chunking, and ingestion CLI (T03)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fin_agent.ingestion.chunker import build_filing_chunks, chunk_text
from fin_agent.ingestion.cli import run_ingestion
from fin_agent.ingestion.sec_10k import extract_10k_sections
from fin_agent.ingestion.sec_xbrl import extract_annual_financials


def _sample_companyfacts() -> dict:
    return {
        "entityName": "NVIDIA Corporation",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            # Q4 quarterly entry (must be ignored by duration filter)
                            {
                                "start": "2023-10-30",
                                "end": "2024-01-28",
                                "val": 22_103_000_000,
                                "form": "10-K",
                                "fp": "FY",
                                "filed": "2024-02-21",
                            },
                            # Full FY2024 entry
                            {
                                "start": "2023-01-30",
                                "end": "2024-01-28",
                                "val": 60_922_000_000,
                                "form": "10-K",
                                "fp": "FY",
                                "filed": "2024-02-21",
                            },
                            # 10-Q entry (must be ignored)
                            {
                                "start": "2024-01-29",
                                "end": "2024-04-28",
                                "val": 26_044_000_000,
                                "form": "10-Q",
                                "fp": "Q1",
                                "filed": "2024-05-29",
                            },
                        ]
                    }
                },
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2023-01-30",
                                "end": "2024-01-28",
                                "val": 29_760_000_000,
                                "form": "10-K",
                                "fp": "FY",
                                "filed": "2024-02-21",
                            }
                        ]
                    }
                },
                "EarningsPerShareDiluted": {
                    "units": {
                        "USD/shares": [
                            {
                                "start": "2023-01-30",
                                "end": "2024-01-28",
                                "val": 11.93,
                                "form": "10-K",
                                "fp": "FY",
                                "filed": "2024-02-21",
                            }
                        ]
                    }
                },
                "Assets": {
                    "units": {
                        "USD": [
                            {
                                "end": "2024-01-28",
                                "val": 65_728_000_000,
                                "form": "10-K",
                                "fp": "FY",
                                "filed": "2024-02-21",
                            }
                        ]
                    }
                },
            }
        },
    }


def _sample_10k_html() -> str:
    risk_body = (
        "Supply chain concentration in Taiwan poses material operational risk. "
        "We rely on third-party foundries such as TSMC for advanced wafer fabrication. "
    ) * 8
    mda_body = (
        "Data Center revenue grew substantially in fiscal 2024 driven by Hopper GPU demand. "
        "Gross margin expanded due to strong software and AI infrastructure adoption. "
    ) * 8
    return f"""
    <html>
      <head><style>body {{ color: black; }}</style><script>var x = 1;</script></head>
      <body>
        <div>Table of Contents</div>
        <div>Item 1A. Risk Factors .... 12</div>
        <div>Item 1B. Unresolved Staff Comments .... 30</div>
        <div>Item 7. Management's Discussion and Analysis .... 35</div>
        <div>Item 7A. Quantitative and Qualitative Disclosures .... 55</div>

        <h2>Item 1A. Risk Factors</h2>
        <p>{risk_body}</p>
        <table>
          <tr><td>2024</td><td>60,922</td><td>29,760</td><td>11.93</td><td>65,728</td></tr>
          <tr><td>2023</td><td>26,974</td><td>4,368</td><td>1.74</td><td>41,182</td></tr>
        </table>
        <h2>Item 1B. Unresolved Staff Comments</h2>
        <p>None.</p>

        <h2>Item 7. Management's Discussion and Analysis of Financial Condition</h2>
        <p>{mda_body}</p>
        <h2>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</h2>
        <p>Interest rate sensitivity discussion.</p>
      </body>
    </html>
    """


def test_extract_annual_financials_filters_duration_and_keeps_nulls() -> None:
    rows = extract_annual_financials(_sample_companyfacts(), ticker="NVDA", fiscal_years=[2024])
    assert len(rows) == 1
    row = rows[0]
    assert row.ticker == "NVDA"
    assert row.fiscal_year == 2024
    assert row.period_end_date == "2024-01-28"
    assert row.revenue_musd == 60922.0
    assert row.net_income_musd == 29760.0
    assert row.eps_diluted == 11.93
    assert row.total_assets_musd == 65728.0
    # Missing metrics must stay None (NULL), never 0.
    assert row.rd_expense_musd is None
    assert row.total_liabilities_musd is None


def test_extract_10k_sections_skips_toc_and_numeric_tables() -> None:
    sections = extract_10k_sections(_sample_10k_html(), min_chars=100)
    assert set(sections.keys()) == {"item_1a_risks", "item_7_mda"}
    assert "Supply chain concentration" in sections["item_1a_risks"]
    assert "60,922" not in sections["item_1a_risks"]
    assert "var x = 1" not in sections["item_1a_risks"]
    assert "Hopper GPU demand" in sections["item_7_mda"]


def test_chunk_text_and_build_filing_chunks_deterministic_ids() -> None:
    para = "NVIDIA designs GPUs for AI and accelerated computing. " * 20
    text = f"{para}\n\n{para}\n\n{para}"
    chunks = build_filing_chunks(
        ticker="nvda",
        fiscal_year=2024,
        section="item_1a_risks",
        text=text,
        source_url="https://www.sec.gov/example.htm",
        max_chars=600,
        overlap_chars=100,
    )
    assert len(chunks) >= 3
    assert chunks[0].chunk_id == "NVDA_2024_item_1a_risks::0000"
    assert chunks[1].chunk_id == "NVDA_2024_item_1a_risks::0001"
    assert all(c.text.strip() for c in chunks)
    assert all(len(c.text) <= 600 for c in chunks)
    assert chunk_text("   \n\n  ") == []


def test_run_ingestion_builds_sqlite_and_chunks_jsonl(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw" / "sec"
    (raw_dir / "companyfacts").mkdir(parents=True)
    (raw_dir / "filings").mkdir(parents=True)

    facts_path = raw_dir / "companyfacts" / "NVDA.json"
    facts_path.write_text(json.dumps(_sample_companyfacts()), encoding="utf-8")

    filing_path = raw_dir / "filings" / "NVDA_FY2024_10k.htm"
    filing_path.write_text(_sample_10k_html(), encoding="utf-8")

    manifest_records = [
        {
            "ticker": "NVDA",
            "record_type": "companyfacts",
            "local_path": facts_path.as_posix(),
        },
        {
            "ticker": "NVDA",
            "record_type": "10-K",
            "fiscal_year": 2024,
            "report_date": "2024-01-28",
            "source_url": "https://www.sec.gov/example.htm",
            "local_path": filing_path.as_posix(),
        },
    ]
    (raw_dir / "manifest.jsonl").write_text(
        "\n".join(json.dumps(r) for r in manifest_records) + "\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "processed" / "financials.db"
    chunks_path = tmp_path / "processed" / "chunks.jsonl"
    financials, chunks = run_ingestion(raw_dir, db_path, chunks_path)

    assert len(financials) == 1
    assert len(chunks) >= 2
    assert db_path.exists()
    assert chunks_path.exists()

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT ticker, fiscal_year, revenue_musd FROM annual_financials"
        ).fetchone()
    assert row == ("NVDA", 2024, 60922.0)

    lines = chunks_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(chunks)
    first_chunk = json.loads(lines[0])
    assert first_chunk["ticker"] == "NVDA"
    assert first_chunk["fiscal_year"] == 2024
