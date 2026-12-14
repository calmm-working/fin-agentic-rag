"""Unit tests for FinAgent SQL retry, security refusal, rag_only mode, and scope key."""

from __future__ import annotations

import json

from fin_agent.agent.graph import FinAgent
from fin_agent.agent.router import extract_scope_key
from fin_agent.llm.fake import FakeLLM
from fin_agent.sql.executor import SQLExecutionError
from fin_agent.sql.guard import SQLSecurityError


class _FlakySQLTools:
    """Fails once with syntax error, then succeeds on repaired SQL."""

    def __init__(self) -> None:
        self.sql_calls: list[str] = []

    def run_sql(self, sql: str) -> dict:
        self.sql_calls.append(sql)
        if len(self.sql_calls) == 1:
            raise SQLExecutionError("no such column: rev")
        return {
            "columns": ["revenue_musd"],
            "rows": [[130497.0]],
            "row_count": 1,
            "sql": sql,
        }

    def search_filings(self, query: str, ticker=None, fiscal_year=None, k: int = 5):
        return []


class _SecurityBlockingTools:
    def run_sql(self, sql: str) -> dict:
        raise SQLSecurityError("Forbidden SQL keyword detected: DROP")

    def search_filings(self, query: str, ticker=None, fiscal_year=None, k: int = 5):
        return []


def test_sql_syntax_error_triggers_single_repair_retry() -> None:
    route_resp = json.dumps(
        {
            "route": "sql_only",
            "ticker": "NVDA",
            "fiscal_year": 2025,
            "sql": "SELECT rev FROM annual_financials WHERE ticker='NVDA'",
            "rag_query": None,
            "refusal_reason": None,
        }
    )
    fix_resp = json.dumps({"sql": "SELECT revenue_musd FROM annual_financials WHERE ticker='NVDA'"})
    synth_resp = json.dumps({"answer": "NVDA FY2025 revenue was $130,497M.", "citations": []})

    light = FakeLLM([route_resp, fix_resp])
    gen = FakeLLM([synth_resp])
    tools = _FlakySQLTools()

    agent = FinAgent(light_llm=light, gen_llm=gen, tools=tools, max_steps=4)
    res = agent.ask("What was NVDA FY2025 revenue?")

    assert res.refused is False
    assert len(tools.sql_calls) == 2
    assert "revenue_musd" in (res.sql_executed or "")
    assert any(sp.name == "sql_retry" for sp in res.spans)


def test_sql_security_error_refuses_without_retry_or_gen_llm() -> None:
    route_resp = json.dumps(
        {
            "route": "sql_only",
            "ticker": "NVDA",
            "fiscal_year": None,
            "sql": "DROP TABLE annual_financials",
            "rag_query": None,
            "refusal_reason": None,
        }
    )
    light = FakeLLM([route_resp])
    gen = FakeLLM([json.dumps({"answer": "should not run", "citations": []})])
    agent = FinAgent(light_llm=light, gen_llm=gen, tools=_SecurityBlockingTools())

    res = agent.ask("Drop the financials table")
    assert res.refused is True
    assert res.route == "refuse"
    assert gen.calls == 0


def test_rag_only_baseline_mode_skips_router_llm(make_chunk) -> None:
    from fin_agent.retrieval.base import RetrievedChunk

    class _RagOnlyTools:
        def __init__(self) -> None:
            self.rag_calls = 0

        def run_sql(self, sql: str) -> dict:
            raise AssertionError("SQL must not be called in rag_only mode")

        def search_filings(self, query: str, ticker=None, fiscal_year=None, k: int = 5):
            self.rag_calls += 1
            return [RetrievedChunk(chunk=make_chunk(), score=0.9)]

    light = FakeLLM(["unused"])
    gen = FakeLLM([json.dumps({"answer": "Supply chain risk.", "citations": []})])
    tools = _RagOnlyTools()

    agent = FinAgent(light_llm=light, gen_llm=gen, tools=tools, mode="rag_only")
    res = agent.ask("What are NVIDIA supply chain risks?")

    assert res.route == "rag_only"
    assert light.calls == 0
    assert gen.calls == 1
    assert tools.rag_calls == 1


def test_extract_scope_key_normalizes_tickers_and_years() -> None:
    assert extract_scope_key("What was NVIDIA revenue in 2024?") == "NVDA:2024"
    assert extract_scope_key("In Microsoft FY2025 MD&A, what drove growth?") == "MSFT:2025"
    assert extract_scope_key("Apple R&D expense in FY2026?") == "AAPL:2026"
    assert (
        extract_scope_key("Compare Apple and Microsoft in 2025 and 2026") == "AAPL+MSFT:2025+2026"
    )
    assert extract_scope_key("Tell me about AI risks") == "ALL"
