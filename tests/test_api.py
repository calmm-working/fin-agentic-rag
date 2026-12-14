"""Offline unit tests for FastAPI REST and SSE streaming endpoints (task T12)."""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from fin_agent.agent.models import AgentResponse, Citation
from fin_agent.api.app import create_app
from fin_agent.observability.tracer import TraceSpan


class _FakeFinAgentService:
    """In-memory stub implementing the FinAgentService interface for API tests."""

    def __init__(self, responses: list[AgentResponse] | None = None) -> None:
        self._responses = list(responses or [])
        self.questions: list[str] = []

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "v3_optimized",
            "mode": "agentic",
            "cache_enabled": True,
        }

    def list_companies(self) -> list[dict[str, Any]]:
        return [
            {
                "ticker": "NVDA",
                "name": "NVIDIA Corp.",
                "min_fy": 2024,
                "max_fy": 2026,
                "years": 3,
            },
            {
                "ticker": "AAPL",
                "name": "Apple Inc.",
                "min_fy": 2024,
                "max_fy": 2026,
                "years": 3,
            },
        ]

    def ask(self, question: str) -> AgentResponse:
        self.questions.append(question)
        if self._responses:
            return self._responses.pop(0)
        return AgentResponse(
            answer="NVIDIA FY2025 revenue was $130,497 million.",
            route="sql_only",
            sql_executed="SELECT revenue_musd FROM annual_financials WHERE ticker='NVDA' LIMIT 100",
            citations=[
                Citation(
                    source_type="sql",
                    ref_id="sql_query",
                    excerpt="revenue_musd=130497.0",
                )
            ],
            refused=False,
            cache_hit=False,
            total_latency_ms=42.5,
            total_tokens=310,
            spans=[
                TraceSpan(name="cache", latency_ms=5.0, cache_hit=False),
                TraceSpan(name="route", latency_ms=15.0, input_tokens=120, output_tokens=40),
                TraceSpan(name="tool_sql", latency_ms=2.5),
                TraceSpan(name="synthesize", latency_ms=20.0, input_tokens=100, output_tokens=50),
            ],
        )

    def close(self) -> None:
        return None


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
        events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def test_health_endpoint() -> None:
    app = create_app(service=_FakeFinAgentService())  # type: ignore[arg-type]
    with TestClient(app) as client:
        res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["version"] == "v3_optimized"
    assert body["cache_enabled"] is True


def test_companies_endpoint() -> None:
    app = create_app(service=_FakeFinAgentService())  # type: ignore[arg-type]
    with TestClient(app) as client:
        res = client.get("/companies")
    assert res.status_code == 200
    companies = res.json()["companies"]
    assert len(companies) == 2
    assert companies[0]["ticker"] == "NVDA"
    assert companies[0]["max_fy"] == 2026


def test_ask_endpoint_returns_agent_response() -> None:
    svc = _FakeFinAgentService()
    app = create_app(service=svc)  # type: ignore[arg-type]
    with TestClient(app) as client:
        res = client.post("/ask", json={"question": "  What was NVDA FY2025 revenue?  "})
    assert res.status_code == 200
    parsed = AgentResponse.model_validate(res.json())
    assert parsed.route == "sql_only"
    assert parsed.total_tokens == 310
    assert len(parsed.spans) == 4
    assert svc.questions == ["What was NVDA FY2025 revenue?"]


def test_ask_endpoint_rejects_blank_question() -> None:
    app = create_app(service=_FakeFinAgentService())  # type: ignore[arg-type]
    with TestClient(app) as client:
        res = client.post("/ask", json={"question": "   "})
    assert res.status_code == 422


def test_ask_stream_sse_emits_spans_answer_and_done() -> None:
    app = create_app(service=_FakeFinAgentService())  # type: ignore[arg-type]
    with TestClient(app) as client:
        res = client.post("/ask/stream", json={"question": "What was NVDA FY2025 revenue?"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(res.text)
    names = [name for name, _ in events]
    assert names == ["span", "span", "span", "span", "answer", "done"]

    span_names = [payload["name"] for name, payload in events if name == "span"]
    assert span_names == ["cache", "route", "tool_sql", "synthesize"]

    answer_payload = next(payload for name, payload in events if name == "answer")
    parsed_answer = AgentResponse.model_validate(answer_payload)
    assert "130,497" in parsed_answer.answer
    assert parsed_answer.sql_executed is not None

    done_payload = next(payload for name, payload in events if name == "done")
    assert done_payload["status"] == "ok"


def test_ask_stream_propagates_cache_hit() -> None:
    cached_resp = AgentResponse(
        answer="Cached answer",
        route="sql_only",
        cache_hit=True,
        total_latency_ms=18.2,
        total_tokens=0,
        spans=[TraceSpan(name="cache", latency_ms=18.2, cache_hit=True)],
    )
    app = create_app(service=_FakeFinAgentService([cached_resp]))  # type: ignore[arg-type]
    with TestClient(app) as client:
        res = client.post("/ask/stream", json={"question": "NVDA FY2025 revenue?"})
    assert res.status_code == 200
    events = _parse_sse(res.text)
    assert events[-1] == ("done", {"status": "ok", "cache_hit": True})
    assert events[0][0] == "span"
    assert events[0][1]["cache_hit"] is True


def test_ask_stream_uses_incremental_service_ask_stream() -> None:
    class _StreamingService(_FakeFinAgentService):
        def ask_stream(self, question: str):
            yield ("span", TraceSpan(name="cache", latency_ms=2.0, cache_hit=False))
            yield ("span", TraceSpan(name="route", latency_ms=10.0, input_tokens=50))
            yield (
                "answer",
                AgentResponse(
                    answer="Streamed live",
                    route="sql_only",
                    total_latency_ms=12.0,
                    total_tokens=50,
                    spans=[
                        TraceSpan(name="cache", latency_ms=2.0, cache_hit=False),
                        TraceSpan(name="route", latency_ms=10.0, input_tokens=50),
                    ],
                ),
            )

    app = create_app(service=_StreamingService())  # type: ignore[arg-type]
    with TestClient(app) as client:
        res = client.post("/ask/stream", json={"question": "NVDA revenue?"})
    assert res.status_code == 200
    events = _parse_sse(res.text)
    assert [name for name, _ in events] == ["span", "span", "answer", "done"]
    assert events[2][1]["answer"] == "Streamed live"


def test_ask_hides_internal_exception_details() -> None:
    class _FailingService(_FakeFinAgentService):
        def ask(self, question: str) -> AgentResponse:
            raise RuntimeError("secret-db-connection-string")

    app = create_app(service=_FailingService())  # type: ignore[arg-type]
    with TestClient(app) as client:
        res = client.post("/ask", json={"question": "NVDA revenue?"})
    assert res.status_code == 500
    assert res.json()["detail"] == "Internal server error"
