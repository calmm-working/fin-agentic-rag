"""Contract tests for agent.graph.FinAgent (task T08). Uses FakeLLM + FakeTools only.

Router JSON returned by `light_llm`:
{"route": "sql_only"|"rag_only"|"hybrid"|"refuse", "ticker": str|null, "fiscal_year": int|null,
 "sql": str|null, "rag_query": str|null, "refusal_reason": str|null}
Synthesizer JSON returned by `gen_llm`:
{"answer": str, "citations": [{"source_type": "sql"|"filing", "ref_id": str, "excerpt": str}]}
"""

import json


def _api():
    from fin_agent.agent.graph import FinAgent
    from fin_agent.cache.semantic_cache import SemanticCache
    from fin_agent.llm.fake import FakeLLM
    from fin_agent.retrieval.base import RetrievedChunk

    return FinAgent, FakeLLM, SemanticCache, RetrievedChunk


class _FakeTools:
    def __init__(self, sql_result=None, rag_results=None, sql_error: Exception | None = None):
        self.sql_calls: list[str] = []
        self.rag_calls: list[dict] = []
        self._sql_result = sql_result or {
            "columns": ["revenue_musd"],
            "rows": [[60922.0]],
            "row_count": 1,
        }
        self._rag_results = rag_results or []
        self._sql_error = sql_error

    def run_sql(self, sql: str) -> dict:
        self.sql_calls.append(sql)
        if self._sql_error:
            raise self._sql_error
        return self._sql_result

    def search_filings(self, query: str, ticker=None, fiscal_year=None, k: int = 5):
        self.rag_calls.append(
            {"query": query, "ticker": ticker, "fiscal_year": fiscal_year, "k": k}
        )
        return self._rag_results


def _route_json(route: str, **kw) -> str:
    base = {
        "route": route,
        "ticker": None,
        "fiscal_year": None,
        "sql": None,
        "rag_query": None,
        "refusal_reason": None,
    }
    base.update(kw)
    return json.dumps(base)


def _synth_json(answer: str, citations: list[dict] | None = None) -> str:
    return json.dumps({"answer": answer, "citations": citations or []})


def test_sql_only_route_executes_sql_and_skips_rag():
    FinAgent, FakeLLM, _, _ = _api()
    sql = "SELECT revenue_musd FROM annual_financials WHERE ticker='NVDA' AND fiscal_year=2024"
    light = FakeLLM([_route_json("sql_only", ticker="NVDA", fiscal_year=2024, sql=sql)])
    gen = FakeLLM(
        [
            _synth_json(
                "NVIDIA FY2024 revenue was $60,922M.",
                [{"source_type": "sql", "ref_id": "sql_query", "excerpt": "60922.0"}],
            )
        ]
    )
    tools = _FakeTools()
    agent = FinAgent(light_llm=light, gen_llm=gen, tools=tools)
    res = agent.ask("What was NVIDIA's FY2024 revenue?")
    assert res.route == "sql_only"
    assert res.refused is False
    assert len(tools.sql_calls) == 1
    assert len(tools.rag_calls) == 0
    assert res.sql_executed
    assert res.spans


def test_rag_only_route_calls_search_and_skips_sql(make_chunk):
    FinAgent, FakeLLM, _, RC = _api()
    chunk = make_chunk("NVDA_2024_item_1a_risks::0000", "Foundry concentration is a key risk.")
    light = FakeLLM(
        [_route_json("rag_only", ticker="NVDA", fiscal_year=2024, rag_query="supply chain risk")]
    )
    gen = FakeLLM(
        [
            _synth_json(
                "Foundry concentration is a key risk.",
                [
                    {
                        "source_type": "filing",
                        "ref_id": chunk.chunk_id,
                        "excerpt": "Foundry concentration",
                    }
                ],
            )
        ]
    )
    tools = _FakeTools(rag_results=[RC(chunk=chunk, score=0.9)])
    agent = FinAgent(light_llm=light, gen_llm=gen, tools=tools)
    res = agent.ask("What is NVIDIA's supply chain risk in FY2024?")
    assert res.route == "rag_only"
    assert len(tools.rag_calls) == 1
    assert len(tools.sql_calls) == 0


def test_hybrid_route_calls_both_tools(make_chunk):
    FinAgent, FakeLLM, _, RC = _api()
    chunk = make_chunk("NVDA_2024_item_7_mda::0000", "Data center demand drove revenue growth.")
    sql = "SELECT revenue_musd FROM annual_financials WHERE ticker='NVDA'"
    light = FakeLLM(
        [
            _route_json(
                "hybrid", ticker="NVDA", fiscal_year=2024, sql=sql, rag_query="revenue drivers"
            )
        ]
    )
    gen = FakeLLM([_synth_json("Revenue reached $60,922M driven by Data Center demand.")])
    tools = _FakeTools(rag_results=[RC(chunk=chunk, score=0.9)])
    agent = FinAgent(light_llm=light, gen_llm=gen, tools=tools)
    res = agent.ask("How much was NVIDIA revenue in 2024 and why did it grow?")
    assert res.route == "hybrid"
    assert len(tools.sql_calls) == 1
    assert len(tools.rag_calls) == 1


def test_refuse_route_does_not_call_tools_or_gen_llm():
    FinAgent, FakeLLM, _, _ = _api()
    light = FakeLLM([_route_json("refuse", refusal_reason="Out of scope: investment advice.")])
    gen = FakeLLM([_synth_json("should not be called")])
    tools = _FakeTools()
    agent = FinAgent(light_llm=light, gen_llm=gen, tools=tools)
    res = agent.ask("Should I buy NVDA stock tomorrow?")
    assert res.refused is True
    assert res.route == "refuse"
    assert gen.calls == 0
    assert len(tools.sql_calls) == 0
    assert len(tools.rag_calls) == 0


def test_semantic_cache_hit_skips_llm_and_tools(fake_embedder):
    FinAgent, FakeLLM, SemanticCache, _ = _api()
    sql = "SELECT revenue_musd FROM annual_financials WHERE ticker='NVDA' AND fiscal_year=2024"
    light = FakeLLM([_route_json("sql_only", ticker="NVDA", fiscal_year=2024, sql=sql)])
    gen = FakeLLM([_synth_json("NVIDIA FY2024 revenue was $60,922M.")])
    tools = _FakeTools()
    cache = SemanticCache(embedder=fake_embedder, threshold=0.85, ttl_seconds=60)
    agent = FinAgent(light_llm=light, gen_llm=gen, tools=tools, cache=cache)

    r1 = agent.ask("NVIDIA revenue 2024")
    assert r1.cache_hit is False
    calls_after_first = (light.calls, gen.calls, len(tools.sql_calls))

    r2 = agent.ask("NVIDIA revenue 2024")
    assert r2.cache_hit is True
    assert r2.total_tokens == 0
    assert (light.calls, gen.calls, len(tools.sql_calls)) == calls_after_first
