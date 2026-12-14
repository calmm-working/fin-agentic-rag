"""FastAPI async REST & SSE streaming server for FinAgentService (task T12).

Run locally:
    ./tasks.ps1 api
    uv run uvicorn fin_agent.api.app:app --reload
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from fin_agent.agent.models import AgentResponse
from fin_agent.agent.service import FinAgentService

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = "configs/v3_optimized.yaml"


class AskRequest(BaseModel):
    """Request payload for `/ask` and `/ask/stream`."""

    question: str = Field(..., min_length=1, max_length=2000)

    @field_validator("question")
    @classmethod
    def _strip_and_validate(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("question must not be blank")
        return cleaned


def _format_sse(event: str, data: Any) -> str:
    payload = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def create_app(
    *,
    service: FinAgentService | None = None,
    config_path: str | Path | None = None,
) -> FastAPI:
    """Create the FastAPI application, optionally injecting a pre-built `FinAgentService`."""
    resolved_config = Path(config_path or os.getenv("FIN_AGENT_CONFIG", DEFAULT_CONFIG_PATH))
    owns_service = service is None

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if application.state.service is None:
            logger.info("Initializing FinAgentService from %s", resolved_config)
            application.state.service = FinAgentService.from_config(resolved_config)
        try:
            yield
        finally:
            if owns_service and application.state.service is not None:
                application.state.service.close()
                application.state.service = None

    application = FastAPI(
        title="FinAgent — Financial Report & SQL Analytics API",
        version="0.1.0",
        description=(
            "Agentic RAG over SEC EDGAR 10-K filings (Hybrid BM25+Qdrant+Rerank) "
            "and XBRL financials (Read-Only SQLite via MCP)."
        ),
        lifespan=lifespan,
    )
    application.state.service = service

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _get_service() -> FinAgentService:
        svc: FinAgentService | None = application.state.service
        if svc is None:
            svc = FinAgentService.from_config(resolved_config)
            application.state.service = svc
        return svc

    @application.get("/health")
    async def health() -> dict[str, Any]:
        svc = _get_service()
        return await asyncio.to_thread(svc.health)

    @application.get("/companies")
    async def companies() -> dict[str, Any]:
        svc = _get_service()
        rows = await asyncio.to_thread(svc.list_companies)
        return {"companies": rows}

    @application.post("/ask", response_model=AgentResponse)
    async def ask(req: AskRequest) -> AgentResponse:
        svc = _get_service()
        try:
            return await asyncio.to_thread(svc.ask, req.question)
        except Exception as exc:
            logger.exception("Error handling /ask: %s", exc)
            raise HTTPException(status_code=500, detail="Internal server error") from exc

    @application.post("/ask/stream")
    async def ask_stream(req: AskRequest) -> StreamingResponse:
        svc = _get_service()
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, Any] | None] = asyncio.Queue()

        def _producer() -> None:
            try:
                stream_fn = getattr(svc, "ask_stream", None)
                if callable(stream_fn):
                    for kind, payload in stream_fn(req.question):
                        loop.call_soon_threadsafe(queue.put_nowait, (kind, payload))
                else:
                    response = svc.ask(req.question)
                    for sp in response.spans:
                        loop.call_soon_threadsafe(queue.put_nowait, ("span", sp))
                    loop.call_soon_threadsafe(queue.put_nowait, ("answer", response))
            except Exception as exc:
                logger.exception("Error handling /ask/stream: %s", exc)
                loop.call_soon_threadsafe(
                    queue.put_nowait, ("error", {"detail": "Internal server error"})
                )
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        async def event_generator() -> AsyncIterator[str]:
            worker = asyncio.create_task(asyncio.to_thread(_producer))
            cache_hit = False
            errored = False
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    kind, payload = item
                    if kind == "span":
                        yield _format_sse("span", payload.model_dump())
                    elif kind == "answer":
                        cache_hit = bool(payload.cache_hit)
                        yield _format_sse("answer", payload.model_dump())
                    elif kind == "error":
                        errored = True
                        yield _format_sse("error", payload)
                if not errored:
                    yield _format_sse("done", {"status": "ok", "cache_hit": cache_hit})
            finally:
                await worker

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return application


app = create_app()
