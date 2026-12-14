"""Step-level TraceSpan / TraceRun observability with JSONL persistence and optional Langfuse."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class TraceSpan(BaseModel):
    """Telemetry for a single agent execution step."""

    name: str  # "cache", "route", "tool_sql", "tool_rag", "synthesize"
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hit: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class TraceRun(BaseModel):
    """End-to-end trace record for a single user question."""

    trace_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    question: str
    started_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    total_latency_ms: float = 0.0
    total_tokens: int = 0
    cache_hit: bool = False
    spans: list[TraceSpan] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class _ActiveSpan:
    """Mutable handle yielded inside `Tracer.span(...)` to attach tokens/metadata."""

    def __init__(self, name: str, metadata: dict[str, Any] | None = None) -> None:
        self.name = name
        self.input_tokens: int = 0
        self.output_tokens: int = 0
        self.cache_hit: bool = False
        self.metadata: dict[str, Any] = dict(metadata) if metadata else {}


class Tracer:
    """Collects TraceSpans per run, persists JSONL logs, and optionally forwards to Langfuse."""

    def __init__(
        self,
        log_path: str | Path | None = None,
        langfuse_client: Any | None = None,
    ) -> None:
        self.log_path = Path(log_path) if log_path is not None else None
        self._langfuse = langfuse_client
        self._spans: list[TraceSpan] = []

    @classmethod
    def from_settings(cls) -> Tracer:
        """Construct a Tracer from application settings (with optional Langfuse if configured)."""
        from fin_agent.config import get_settings

        settings = get_settings()
        lf_client: Any | None = None
        if settings.langfuse_public_key and settings.langfuse_secret_key:
            try:
                from langfuse import Langfuse  # type: ignore[import-not-found]

                lf_client = Langfuse(
                    public_key=settings.langfuse_public_key,
                    secret_key=settings.langfuse_secret_key,
                    host=settings.langfuse_host or None,
                )
            except Exception as exc:  # pragma: no cover - optional dependency
                logger.warning("Langfuse configured but failed to initialize: %s", exc)
        return cls(log_path=settings.trace_log_path, langfuse_client=lf_client)

    @property
    def spans(self) -> list[TraceSpan]:
        return list(self._spans)

    def reset(self) -> None:
        """Clear accumulated spans for a new run."""
        self._spans.clear()

    def add_span(self, span: TraceSpan) -> None:
        """Record an already constructed TraceSpan."""
        self._spans.append(span)

    @contextmanager
    def span(
        self,
        name: str,
        metadata: dict[str, Any] | None = None,
    ) -> Iterator[_ActiveSpan]:
        """Measure latency of a code block and append a TraceSpan on exit."""
        active = _ActiveSpan(name=name, metadata=metadata)
        t0 = time.perf_counter()
        try:
            yield active
        finally:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self._spans.append(
                TraceSpan(
                    name=active.name,
                    latency_ms=elapsed_ms,
                    input_tokens=active.input_tokens,
                    output_tokens=active.output_tokens,
                    cache_hit=active.cache_hit,
                    metadata=active.metadata,
                )
            )

    def finish_run(
        self,
        question: str,
        *,
        total_latency_ms: float | None = None,
        cache_hit: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> TraceRun:
        """Finalize the current spans into a TraceRun, write JSONL, and emit to Langfuse."""
        spans_copy = list(self._spans)
        total_tokens = sum(s.input_tokens + s.output_tokens for s in spans_copy)
        computed_latency = (
            round(total_latency_ms, 2)
            if total_latency_ms is not None
            else round(sum(s.latency_ms for s in spans_copy), 2)
        )
        run = TraceRun(
            question=question,
            total_latency_ms=computed_latency,
            total_tokens=total_tokens,
            cache_hit=cache_hit or any(s.cache_hit for s in spans_copy),
            spans=spans_copy,
            metadata=dict(metadata) if metadata else {},
        )

        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(run.model_dump_json() + "\n")

        if self._langfuse is not None:
            self._emit_langfuse(run)

        return run

    def _emit_langfuse(self, run: TraceRun) -> None:
        try:
            trace = self._langfuse.trace(
                id=run.trace_id,
                name="fin_agent_ask",
                input={"question": run.question},
                metadata={
                    "cache_hit": run.cache_hit,
                    "total_tokens": run.total_tokens,
                    "total_latency_ms": run.total_latency_ms,
                    **run.metadata,
                },
            )
            for sp in run.spans:
                trace.span(
                    name=sp.name,
                    metadata={
                        "latency_ms": sp.latency_ms,
                        "input_tokens": sp.input_tokens,
                        "output_tokens": sp.output_tokens,
                        "cache_hit": sp.cache_hit,
                        **sp.metadata,
                    },
                )
        except Exception as exc:
            logger.warning("Failed to emit trace to Langfuse: %s", exc)
