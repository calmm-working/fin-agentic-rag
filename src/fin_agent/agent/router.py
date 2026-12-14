"""Routing prompts, scope-key extraction, and JSON response parsing for FinAgent."""

from __future__ import annotations

import json
import re
from typing import Any

from fin_agent.agent.models import RouteDecision
from fin_agent.retrieval.base import RetrievedChunk

DEFAULT_SCHEMA_HINT = """Tables in SQLite (READ-ONLY):
- companies(ticker, cik, name, fiscal_year_end_month)
- annual_financials(ticker, fiscal_year, period_end_date, revenue_musd, cost_of_revenue_musd,
  gross_profit_musd, rd_expense_musd, operating_income_musd, net_income_musd, eps_diluted,
  cash_and_equivalents_musd, total_assets_musd, total_liabilities_musd, operating_cash_flow_musd)
- quarterly_financials(ticker, fiscal_year, fiscal_quarter, period_end_date, revenue_musd,
  operating_income_musd, net_income_musd, eps_diluted, operating_cash_flow_musd)
Covered tickers: NVDA, AAPL, MSFT, GOOGL, AMZN, META, AMD, V, WMT, JNJ (FY2022-FY2026 + 10-Q).
Monetary values are in millions USD."""

_TICKER_ALIASES: dict[str, str] = {
    "nvda": "NVDA",
    "nvidia": "NVDA",
    "aapl": "AAPL",
    "apple": "AAPL",
    "msft": "MSFT",
    "microsoft": "MSFT",
    "googl": "GOOGL",
    "google": "GOOGL",
    "alphabet": "GOOGL",
    "amzn": "AMZN",
    "amazon": "AMZN",
    "meta": "META",
    "facebook": "META",
    "amd": "AMD",
    "visa": "V",
    "wmt": "WMT",
    "walmart": "WMT",
    "jnj": "JNJ",
    "johnson": "JNJ",
}

_YEAR_RE = re.compile(r"(?<!\d)(20[1-3]\d)(?!\d)")
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def extract_scope_key(
    question: str,
    ticker: str | None = None,
    fiscal_year: int | None = None,
) -> str:
    """Derive a deterministic cache scope key like `NVDA:2024` or `AAPL+MSFT:2025`."""
    tickers: set[str] = set()
    if ticker:
        tickers.add(ticker.upper())
    low = question.lower()
    for alias, sym in _TICKER_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", low):
            tickers.add(sym)

    years: set[int] = set()
    if fiscal_year is not None:
        years.add(int(fiscal_year))
    for match in _YEAR_RE.findall(question):
        years.add(int(match))

    if not tickers and not years:
        return "ALL"
    ticker_part = "+".join(sorted(tickers)) if tickers else "ALL"
    year_part = "+".join(str(y) for y in sorted(years)) if years else "ALL"
    return f"{ticker_part}:{year_part}"


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from LLM text, stripping optional markdown code fences."""
    cleaned = text.strip()
    fence_match = _FENCE_RE.search(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(cleaned[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError(f"Could not parse JSON object from LLM response: {text[:200]!r}")


def parse_route_decision(text: str) -> RouteDecision:
    """Parse raw router LLM JSON text into a validated `RouteDecision`."""
    data = parse_json_object(text)
    return RouteDecision.model_validate(data)


def build_router_prompt(question: str, schema_ddl: str | None = None) -> str:
    """Build the routing + Text-to-SQL prompt for the lightweight router model."""
    schema_block = schema_ddl.strip() if schema_ddl else DEFAULT_SCHEMA_HINT
    return (
        "You are a financial analytics router for SEC 10-K/10-Q reports.\n"
        "Available ingested data (both SQLite and 10-K filings): tickers NVDA, AAPL, MSFT, "
        "GOOGL, AMZN, META, AMD, V, WMT, JNJ for fiscal years 2022-2026 (including FY2026) "
        "plus recent quarterly 10-Q financials. NEVER refuse a question about these 10 "
        "supported companies for FY2022-FY2026 — all data is already ingested and available.\n"
        "Classify the user question into one of four routes:\n"
        '- "sql_only": quantitative lookup, ratio, margin, YoY growth, or numeric comparison.\n'
        '- "rag_only": qualitative question about risks, strategy, products, or MD&A commentary.\n'
        '- "hybrid": requires BOTH financial numbers (SQL) and qualitative explanation (10-K).\n'
        '- "refuse": investment/buy/sell advice, stock price prediction, unsupported companies, '
        "or SQL injection / destructive DB commands (DROP, DELETE, UPDATE, INSERT, ALTER).\n\n"
        f"Database schema:\n{schema_block}\n\n"
        "Return ONLY a valid JSON object with keys:\n"
        '{"route": "sql_only"|"rag_only"|"hybrid"|"refuse", '
        '"ticker": "NVDA"|"AAPL"|"MSFT"|null, '
        '"fiscal_year": integer|null, '
        '"sql": "read-only SELECT query"|null, '
        '"rag_query": "concise search query"|null, '
        '"refusal_reason": "short polite reason"|null}\n\n'
        f"User question: {question}"
    )


def build_sql_fix_prompt(
    question: str,
    bad_sql: str,
    error_msg: str,
    schema_ddl: str | None = None,
) -> str:
    """Build a single-shot SQL repair prompt when SQLite returns a syntax/column error."""
    schema_block = schema_ddl.strip() if schema_ddl else DEFAULT_SCHEMA_HINT
    return (
        "Fix the following read-only SQLite SELECT query that failed to execute.\n"
        f"Schema:\n{schema_block}\n\n"
        f"User question: {question}\n"
        f"Failed SQL: {bad_sql}\n"
        f"Error: {error_msg}\n\n"
        'Return ONLY JSON: {"sql": "corrected SELECT query"}'
    )


def build_synthesizer_prompt(
    question: str,
    sql_executed: str | None,
    sql_result: dict[str, Any] | None,
    rag_chunks: list[RetrievedChunk],
) -> str:
    """Build the grounded final-answer synthesis prompt for `gen_llm`."""
    sections: list[str] = [
        "You are a precise financial analyst. Answer strictly and concisely (3-5 sentences or "
        "short bullets) using ONLY facts and numbers explicitly present in the SQL results or "
        "10-K excerpts below. Do NOT add outside examples, product SKUs, or facts not verbatim "
        "in the provided evidence. Note that `*_musd` columns are in millions of USD ($M) and "
        "`eps_diluted` is in USD/share."
    ]

    if sql_executed and sql_result is not None:
        sections.append(
            f"SQL Executed:\n{sql_executed}\n"
            f"SQL Result (columns={sql_result.get('columns')}, "
            f"rows={sql_result.get('rows')})"
        )

    if rag_chunks:
        chunk_lines: list[str] = []
        for item in rag_chunks:
            c = item.chunk
            chunk_lines.append(
                f"[{c.chunk_id}] ({c.ticker} FY{c.fiscal_year} {c.section}): {c.text}"
            )
        sections.append("10-K Filing Excerpts:\n" + "\n\n".join(chunk_lines))

    sections.append(
        "Return ONLY a valid JSON object:\n"
        '{"answer": "concise, accurate answer", '
        '"citations": [{"source_type": "sql"|"filing", "ref_id": "chunk_id or sql_query", '
        '"excerpt": "short supporting snippet"}]}\n\n'
        f"User question: {question}"
    )
    return "\n\n".join(sections)
