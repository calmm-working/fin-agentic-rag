"""Stateful LangGraph FinAgent orchestrating cache, routing, SQL/RAG tools, and synthesis."""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from typing import Any, Literal, Protocol

from langgraph.graph import END, START, StateGraph

from fin_agent.agent.models import AgentResponse, Citation, RouteType
from fin_agent.agent.router import (
    build_router_prompt,
    build_sql_fix_prompt,
    build_synthesizer_prompt,
    extract_scope_key,
    parse_json_object,
    parse_route_decision,
)
from fin_agent.agent.state import AgentState
from fin_agent.cache.semantic_cache import SemanticCache
from fin_agent.llm.base import LLMClient
from fin_agent.observability.tracer import Tracer, TraceSpan
from fin_agent.retrieval.base import RetrievedChunk
from fin_agent.retrieval.budget import apply_token_budget

logger = logging.getLogger(__name__)


class ToolExecutor(Protocol):
    """Abstract tool interface implemented by DirectToolExecutor and MCPToolExecutor."""

    def run_sql(self, sql: str) -> dict[str, Any]: ...

    def search_filings(
        self,
        query: str,
        ticker: str | None = None,
        fiscal_year: int | None = None,
        k: int = 5,
    ) -> list[RetrievedChunk]: ...


def _is_security_error(exc: Exception) -> bool:
    name = type(exc).__name__
    msg = str(exc).lower()
    return (
        name == "SQLSecurityError"
        or "forbidden sql keyword" in msg
        or "only read-only select" in msg
        or "multi-statement sql" in msg
    )


class FinAgent:
    """LangGraph-based stateful agent with semantic caching, model routing, and tracing."""

    def __init__(
        self,
        light_llm: LLMClient,
        gen_llm: LLMClient,
        tools: ToolExecutor,
        cache: SemanticCache | None = None,
        max_steps: int = 4,
        max_context_tokens: int = 2500,
        *,
        mode: Literal["agentic", "rag_only"] = "agentic",
        retrieval_k: int = 5,
        temperature: float = 0.0,
        tracer: Tracer | None = None,
    ) -> None:
        self.light_llm = light_llm
        self.gen_llm = gen_llm
        self.tools = tools
        self.cache = cache
        self.max_steps = max(1, max_steps)
        self.max_context_tokens = max_context_tokens
        self.mode = mode
        self.retrieval_k = retrieval_k
        self.temperature = temperature
        self.tracer = tracer
        self._schema_cache: str | None = None
        self._graph = self._build_graph()

    def _get_schema(self) -> str | None:
        if self._schema_cache is None:
            getter = getattr(self.tools, "get_schema", None)
            if callable(getter):
                try:
                    self._schema_cache = str(getter())
                except Exception as exc:
                    logger.warning("Failed to fetch SQL schema from tools: %s", exc)
        return self._schema_cache

    def _build_graph(self) -> Any:
        builder: StateGraph[AgentState] = StateGraph(AgentState)

        builder.add_node("cache_check", self._cache_check_node)
        builder.add_node("route", self._route_node)
        builder.add_node("sql_node", self._sql_node)
        builder.add_node("rag_node", self._rag_node)
        builder.add_node("refuse_node", self._refuse_node)
        builder.add_node("synthesize", self._synthesize_node)
        builder.add_node("cache_write", self._cache_write_node)

        builder.add_edge(START, "cache_check")
        builder.add_conditional_edges(
            "cache_check",
            self._after_cache_check,
            {"hit": END, "miss": "route"},
        )
        builder.add_conditional_edges(
            "route",
            self._after_route,
            {
                "sql_only": "sql_node",
                "rag_only": "rag_node",
                "hybrid": "sql_node",
                "refuse": "refuse_node",
            },
        )
        builder.add_conditional_edges(
            "sql_node",
            self._after_sql,
            {
                "refuse": "refuse_node",
                "rag": "rag_node",
                "synthesize": "synthesize",
            },
        )
        builder.add_edge("rag_node", "synthesize")
        builder.add_edge("refuse_node", END)
        builder.add_edge("synthesize", "cache_write")
        builder.add_edge("cache_write", END)

        return builder.compile()

    def _cache_check_node(self, state: AgentState) -> dict[str, Any]:
        question = state["question"]
        scope_key = extract_scope_key(question)
        spans = list(state.get("spans", []))

        t0 = time.perf_counter()
        cached_json = (
            self.cache.get(question, scope_key=scope_key) if self.cache is not None else None
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        hit = cached_json is not None
        spans.append(
            TraceSpan(
                name="cache",
                latency_ms=latency_ms,
                input_tokens=0,
                output_tokens=0,
                cache_hit=hit,
                metadata={"scope_key": scope_key},
            )
        )

        if hit and cached_json is not None:
            cached_resp = AgentResponse.model_validate_json(cached_json)
            cached_resp = cached_resp.model_copy(
                update={
                    "cache_hit": True,
                    "total_tokens": 0,
                    "total_latency_ms": latency_ms,
                    "spans": spans,
                }
            )
            return {
                "scope_key": scope_key,
                "cache_hit": True,
                "cached_response_json": cached_json,
                "spans": spans,
                "response": cached_resp,
            }

        return {
            "scope_key": scope_key,
            "cache_hit": False,
            "cached_response_json": None,
            "spans": spans,
            "steps": 0,
            "sql_retries": 0,
        }

    def _after_cache_check(self, state: AgentState) -> str:
        return "hit" if state.get("cache_hit") else "miss"

    def _route_node(self, state: AgentState) -> dict[str, Any]:
        question = state["question"]
        spans = list(state.get("spans", []))
        steps = state.get("steps", 0) + 1

        if self.mode == "rag_only":
            spans.append(
                TraceSpan(
                    name="route",
                    latency_ms=0.0,
                    metadata={"mode": "rag_only", "route": "rag_only"},
                )
            )
            return {
                "route": "rag_only",
                "rag_query": question,
                "steps": steps,
                "spans": spans,
            }

        t0 = time.perf_counter()
        prompt = build_router_prompt(question=question, schema_ddl=self._get_schema())
        llm_resp = self.light_llm.generate(prompt, temperature=0.0)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        try:
            decision = parse_route_decision(llm_resp.text)
        except Exception as exc:
            logger.warning("Router JSON parse failed (%s); falling back to rag_only", exc)
            decision = parse_route_decision(
                '{"route": "rag_only", "rag_query": ' + f'"{question[:200]}"' + "}"
            )

        spans.append(
            TraceSpan(
                name="route",
                latency_ms=latency_ms,
                input_tokens=llm_resp.usage.input_tokens,
                output_tokens=llm_resp.usage.output_tokens,
                metadata={
                    "model": llm_resp.model,
                    "route": decision.route,
                    "ticker": decision.ticker,
                    "fiscal_year": decision.fiscal_year,
                },
            )
        )

        return {
            "route": decision.route,
            "ticker": decision.ticker,
            "fiscal_year": decision.fiscal_year,
            "sql_query": decision.sql,
            "rag_query": decision.rag_query or question,
            "refusal_reason": decision.refusal_reason,
            "steps": steps,
            "spans": spans,
        }

    def _after_route(self, state: AgentState) -> RouteType:
        return state.get("route", "rag_only")

    def _sql_node(self, state: AgentState) -> dict[str, Any]:
        sql_query = state.get("sql_query") or ""
        spans = list(state.get("spans", []))
        steps = state.get("steps", 0) + 1
        retries = state.get("sql_retries", 0)

        if not sql_query.strip():
            return {
                "sql_result": None,
                "sql_error": "Router did not provide an SQL query.",
                "steps": steps,
                "spans": spans,
            }

        t0 = time.perf_counter()
        try:
            result = self.tools.run_sql(sql_query)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            executed_sql = str(result.get("sql") or sql_query)
            spans.append(
                TraceSpan(
                    name="tool_sql",
                    latency_ms=latency_ms,
                    metadata={"row_count": result.get("row_count", 0), "sql": executed_sql},
                )
            )
            return {
                "sql_query": executed_sql,
                "sql_result": result,
                "sql_error": None,
                "steps": steps,
                "spans": spans,
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            spans.append(
                TraceSpan(
                    name="tool_sql",
                    latency_ms=latency_ms,
                    metadata={"error": str(exc)},
                )
            )
            if _is_security_error(exc):
                return {
                    "route": "refuse",
                    "refused": True,
                    "refusal_reason": f"Blocked unsafe SQL request: {exc}",
                    "sql_error": str(exc),
                    "steps": steps,
                    "spans": spans,
                }

            # Attempt at most 1 syntax/column self-repair within max_steps.
            if retries < 1 and steps < self.max_steps:
                t_fix = time.perf_counter()
                fix_prompt = build_sql_fix_prompt(
                    question=state["question"],
                    bad_sql=sql_query,
                    error_msg=str(exc),
                    schema_ddl=self._get_schema(),
                )
                fix_resp = self.light_llm.generate(fix_prompt, temperature=0.0)
                fix_ms = round((time.perf_counter() - t_fix) * 1000.0, 2)
                spans.append(
                    TraceSpan(
                        name="sql_retry",
                        latency_ms=fix_ms,
                        input_tokens=fix_resp.usage.input_tokens,
                        output_tokens=fix_resp.usage.output_tokens,
                        metadata={"model": fix_resp.model},
                    )
                )
                try:
                    fixed_sql = str(parse_json_object(fix_resp.text).get("sql") or "").strip()
                    if fixed_sql:
                        t_retry = time.perf_counter()
                        retry_res = self.tools.run_sql(fixed_sql)
                        retry_ms = round((time.perf_counter() - t_retry) * 1000.0, 2)
                        executed_sql = str(retry_res.get("sql") or fixed_sql)
                        spans.append(
                            TraceSpan(
                                name="tool_sql",
                                latency_ms=retry_ms,
                                metadata={
                                    "retry": True,
                                    "row_count": retry_res.get("row_count", 0),
                                    "sql": executed_sql,
                                },
                            )
                        )
                        return {
                            "sql_query": executed_sql,
                            "sql_result": retry_res,
                            "sql_error": None,
                            "sql_retries": retries + 1,
                            "steps": steps + 1,
                            "spans": spans,
                        }
                except Exception as retry_exc:
                    if _is_security_error(retry_exc):
                        return {
                            "route": "refuse",
                            "refused": True,
                            "refusal_reason": f"Blocked unsafe SQL request: {retry_exc}",
                            "sql_error": str(retry_exc),
                            "sql_retries": retries + 1,
                            "steps": steps + 1,
                            "spans": spans,
                        }
                    exc = retry_exc

            return {
                "sql_result": None,
                "sql_error": str(exc),
                "sql_retries": retries + 1,
                "steps": steps,
                "spans": spans,
            }

    def _after_sql(self, state: AgentState) -> str:
        if state.get("refused") or state.get("route") == "refuse":
            return "refuse"
        if state.get("route") == "hybrid" and state.get("steps", 0) < self.max_steps:
            return "rag"
        return "synthesize"

    def _rag_node(self, state: AgentState) -> dict[str, Any]:
        query = state.get("rag_query") or state["question"]
        ticker = state.get("ticker")
        fiscal_year = state.get("fiscal_year")
        spans = list(state.get("spans", []))
        steps = state.get("steps", 0) + 1

        t0 = time.perf_counter()
        raw_chunks = self.tools.search_filings(
            query=query,
            ticker=ticker,
            fiscal_year=fiscal_year,
            k=self.retrieval_k,
        )
        budgeted = apply_token_budget(raw_chunks, max_tokens=self.max_context_tokens)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        spans.append(
            TraceSpan(
                name="tool_rag",
                latency_ms=latency_ms,
                metadata={
                    "query": query,
                    "ticker": ticker,
                    "fiscal_year": fiscal_year,
                    "retrieved": len(raw_chunks),
                    "kept_after_budget": len(budgeted),
                },
            )
        )
        return {
            "rag_chunks": budgeted,
            "steps": steps,
            "spans": spans,
        }

    def _refuse_node(self, state: AgentState) -> dict[str, Any]:
        reason = (
            state.get("refusal_reason")
            or "This request is outside the supported read-only SEC 10-K financial analytics scope."
        )
        spans = list(state.get("spans", []))
        total_tokens = sum(s.input_tokens + s.output_tokens for s in spans)
        total_latency = round(sum(s.latency_ms for s in spans), 2)
        response = AgentResponse(
            answer=f"I cannot fulfill this request: {reason}",
            route="refuse",
            sql_executed=None,
            citations=[],
            refused=True,
            cache_hit=False,
            total_latency_ms=total_latency,
            total_tokens=total_tokens,
            spans=spans,
        )
        return {
            "refused": True,
            "answer": response.answer,
            "response": response,
            "spans": spans,
        }

    def _synthesize_node(self, state: AgentState) -> dict[str, Any]:
        spans = list(state.get("spans", []))
        sql_executed = state.get("sql_query") if state.get("sql_result") is not None else None
        sql_result = state.get("sql_result")
        rag_chunks = state.get("rag_chunks", [])

        prompt = build_synthesizer_prompt(
            question=state["question"],
            sql_executed=sql_executed,
            sql_result=sql_result,
            rag_chunks=rag_chunks,
        )

        t0 = time.perf_counter()
        llm_resp = self.gen_llm.generate(prompt, temperature=self.temperature)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        spans.append(
            TraceSpan(
                name="synthesize",
                latency_ms=latency_ms,
                input_tokens=llm_resp.usage.input_tokens,
                output_tokens=llm_resp.usage.output_tokens,
                metadata={"model": llm_resp.model},
            )
        )

        citations: list[Citation] = []
        try:
            parsed = parse_json_object(llm_resp.text)
            answer = str(parsed.get("answer") or llm_resp.text)
            for raw_cit in parsed.get("citations") or []:
                if isinstance(raw_cit, dict):
                    try:
                        citations.append(Citation.model_validate(raw_cit))
                    except Exception:
                        continue
        except Exception:
            answer = llm_resp.text.strip()

        total_tokens = sum(s.input_tokens + s.output_tokens for s in spans)
        total_latency = round(sum(s.latency_ms for s in spans), 2)
        retrieved_contexts = [
            f"[{item.chunk.chunk_id}] ({item.chunk.ticker} FY{item.chunk.fiscal_year} "
            f"{item.chunk.section}): {item.chunk.text}"
            for item in rag_chunks
        ]
        response = AgentResponse(
            answer=answer,
            route=state.get("route", "rag_only"),
            sql_executed=sql_executed,
            sql_result=sql_result,
            retrieved_contexts=retrieved_contexts,
            citations=citations,
            refused=False,
            cache_hit=False,
            total_latency_ms=total_latency,
            total_tokens=total_tokens,
            spans=spans,
        )
        return {
            "answer": answer,
            "citations": citations,
            "spans": spans,
            "response": response,
        }

    def _cache_write_node(self, state: AgentState) -> dict[str, Any]:
        response = state.get("response")
        if (
            self.cache is not None
            and response is not None
            and not response.refused
            and not state.get("sql_error")
        ):
            scope_key = state.get("scope_key") or extract_scope_key(state["question"])
            self.cache.set(state["question"], response.model_dump_json(), scope_key=scope_key)
        return {}

    def _record_trace(self, question: str, response: AgentResponse, total_ms: float) -> None:
        if self.tracer is not None:
            self.tracer.reset()
            for sp in response.spans:
                self.tracer.add_span(sp)
            self.tracer.finish_run(
                question=question,
                total_latency_ms=total_ms,
                cache_hit=response.cache_hit,
                metadata={"route": response.route, "refused": response.refused},
            )

    def ask(self, question: str) -> AgentResponse:
        """Run the full LangGraph pipeline for a user question and return `AgentResponse`."""
        t_start = time.perf_counter()
        final_state = self._graph.invoke(
            {"question": question, "spans": []},
            config={"recursion_limit": max(self.max_steps * 4, 12)},
        )
        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        response: AgentResponse = final_state["response"]
        response = response.model_copy(update={"total_latency_ms": total_ms})
        self._record_trace(question, response, total_ms)
        return response

    def ask_stream(self, question: str) -> Iterator[tuple[str, Any]]:
        """Stream `("span", TraceSpan)` per LangGraph node, then `("answer", AgentResponse)`."""
        t_start = time.perf_counter()
        emitted_spans = 0
        final_response: AgentResponse | None = None

        for event in self._graph.stream(
            {"question": question, "spans": []},
            config={"recursion_limit": max(self.max_steps * 4, 12)},
            stream_mode="updates",
        ):
            for node_update in event.values():
                if not isinstance(node_update, dict):
                    continue
                spans = node_update.get("spans")
                if isinstance(spans, list) and len(spans) > emitted_spans:
                    for sp in spans[emitted_spans:]:
                        yield ("span", sp)
                    emitted_spans = len(spans)
                if isinstance(node_update.get("response"), AgentResponse):
                    final_response = node_update["response"]

        if final_response is None:
            raise RuntimeError("LangGraph stream finished without producing an AgentResponse")

        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        final_response = final_response.model_copy(update={"total_latency_ms": total_ms})
        self._record_trace(question, final_response, total_ms)
        yield ("answer", final_response)
