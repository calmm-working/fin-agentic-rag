"""Unit tests for Observability Tracer, FakeLLM, and GeminiClient validation (task T06)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from fin_agent.llm.fake import FakeLLM
from fin_agent.llm.gemini import GeminiClient
from fin_agent.observability.tracer import Tracer, TraceRun


def test_tracer_records_spans_and_writes_jsonl(tmp_path: Path) -> None:
    log_path = tmp_path / "traces" / "spans.jsonl"
    tracer = Tracer(log_path=log_path)

    with tracer.span("route", metadata={"model": "light"}) as s:
        time.sleep(0.005)
        s.input_tokens = 120
        s.output_tokens = 30

    with tracer.span("synthesize", metadata={"model": "gen"}) as s:
        s.input_tokens = 400
        s.output_tokens = 80

    run = tracer.finish_run("What was NVDA FY2025 revenue?")

    assert len(run.spans) == 2
    assert run.spans[0].name == "route"
    assert run.spans[0].latency_ms >= 0.0
    assert run.total_tokens == 630
    assert run.cache_hit is False
    assert log_path.exists()

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    parsed = TraceRun.model_validate_json(lines[0])
    assert parsed.trace_id == run.trace_id
    assert len(parsed.spans) == 2


def test_tracer_forwards_to_optional_langfuse_without_crashing(tmp_path: Path) -> None:
    events: list[tuple[str, str]] = []

    class _FakeTrace:
        def span(self, *, name: str, metadata: dict) -> None:
            events.append(("span", name))

    class _FakeLangfuse:
        def trace(self, *, id: str, name: str, input: dict, metadata: dict) -> _FakeTrace:
            events.append(("trace", name))
            return _FakeTrace()

    tracer = Tracer(log_path=tmp_path / "spans.jsonl", langfuse_client=_FakeLangfuse())
    with tracer.span("cache") as s:
        s.cache_hit = True
    run = tracer.finish_run("NVDA revenue?")

    assert run.cache_hit is True
    assert events == [("trace", "fin_agent_ask"), ("span", "cache")]


def test_fake_llm_replays_responses_and_tracks_calls() -> None:
    llm = FakeLLM(["first", "second"])
    r1 = llm.generate("hello world")
    r2 = llm.generate("second prompt")
    r3 = llm.generate("third prompt")

    assert r1.text == "first"
    assert r2.text == "second"
    assert r3.text == "second"
    assert llm.calls == 3
    assert llm.prompts == ["hello world", "second prompt", "third prompt"]
    assert r1.usage.total_tokens > 0


@pytest.mark.parametrize(
    "bad_model", ["", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-pro"]
)
def test_gemini_client_rejects_deprecated_or_empty_models(bad_model: str) -> None:
    with pytest.raises(ValueError):
        GeminiClient(model=bad_model, api_key="dummy")
