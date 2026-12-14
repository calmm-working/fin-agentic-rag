"""Typed LangGraph state definition for FinAgent."""

from __future__ import annotations

from typing import Any, TypedDict

from fin_agent.agent.models import AgentResponse, Citation, RouteType
from fin_agent.observability.tracer import TraceSpan
from fin_agent.retrieval.base import RetrievedChunk


class AgentState(TypedDict, total=False):
    """Mutable state passed across LangGraph nodes."""

    question: str
    scope_key: str
    cache_hit: bool
    cached_response_json: str | None

    route: RouteType
    ticker: str | None
    fiscal_year: int | None
    sql_query: str | None
    sql_result: dict[str, Any] | None
    sql_error: str | None
    sql_retries: int
    rag_query: str | None
    rag_chunks: list[RetrievedChunk]
    refusal_reason: str | None

    answer: str
    citations: list[Citation]
    refused: bool
    steps: int
    spans: list[TraceSpan]
    response: AgentResponse
