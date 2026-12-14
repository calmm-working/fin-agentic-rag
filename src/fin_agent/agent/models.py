"""Data contracts for FinAgent routing, citations, and responses."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from fin_agent.observability.tracer import TraceSpan

RouteType = Literal["sql_only", "rag_only", "hybrid", "refuse"]


class RouteDecision(BaseModel):
    """Structured routing output produced by the lightweight router LLM."""

    route: RouteType
    ticker: str | None = None
    fiscal_year: int | None = None
    sql: str | None = None
    rag_query: str | None = None
    refusal_reason: str | None = None


class Citation(BaseModel):
    """Evidence citation linking an answer claim to SQL output or a 10-K filing chunk."""

    source_type: Literal["sql", "filing"]
    ref_id: str  # chunk_id or "sql_query"
    excerpt: str


class AgentResponse(BaseModel):
    """Final response returned by FinAgent.ask and FinAgentService.ask."""

    answer: str
    route: RouteType
    sql_executed: str | None = None
    sql_result: dict[str, Any] | None = None
    retrieved_contexts: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    refused: bool = False
    cache_hit: bool = False
    total_latency_ms: float = 0.0
    total_tokens: int = 0
    spans: list[TraceSpan] = Field(default_factory=list)
