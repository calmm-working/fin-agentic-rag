"""ToolExecutor adapters: DirectToolExecutor (in-process) and MCPToolExecutor (MCP protocol)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
from collections.abc import Coroutine
from typing import Any, TypeVar

from mcp import Client, StdioServerParameters
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

from fin_agent.retrieval.base import RetrievedChunk
from fin_agent.retrieval.hybrid_store import HybridRetriever
from fin_agent.sql.executor import SQLExecutor

T = TypeVar("T")


def _run_sync(coro: Coroutine[Any, Any, T]) -> T:
    """Run an async coroutine from sync code safely, even if an event loop is already active."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class MCPToolError(RuntimeError):
    """Raised when an MCP tool call returns an error response."""


class DirectToolExecutor:
    """Direct in-process ToolExecutor for fast unit tests and local benchmarks."""

    def __init__(
        self,
        sql_executor: SQLExecutor,
        retriever: HybridRetriever,
        *,
        use_rerank: bool = True,
        use_bm25: bool = True,
    ) -> None:
        self.sql_executor = sql_executor
        self.retriever = retriever
        self.use_rerank = use_rerank
        self.use_bm25 = use_bm25

    def get_schema(self) -> str:
        return self.sql_executor.get_schema()

    def run_sql(self, sql: str) -> dict[str, Any]:
        return self.sql_executor.execute(sql)

    def search_filings(
        self,
        query: str,
        ticker: str | None = None,
        fiscal_year: int | None = None,
        k: int = 5,
    ) -> list[RetrievedChunk]:
        return self.retriever.search(
            query=query,
            k=k,
            ticker=ticker,
            fiscal_year=fiscal_year,
            use_rerank=self.use_rerank,
            use_bm25=self.use_bm25,
        )


def _extract_tool_payload(result: CallToolResult) -> Any:
    """Extract structured or JSON/text payload from an MCP CallToolResult."""
    text_parts = [block.text for block in (result.content or []) if isinstance(block, TextContent)]
    joined_text = "\n".join(text_parts).strip()

    if result.is_error:
        raise MCPToolError(joined_text or "MCP tool execution failed.")

    structured = getattr(result, "structured_content", None)
    if structured is not None:
        if isinstance(structured, dict) and set(structured.keys()) == {"result"}:
            return structured["result"]
        return structured

    if not joined_text:
        return None
    try:
        return json.loads(joined_text)
    except json.JSONDecodeError:
        return joined_text


class MCPToolExecutor:
    """ToolExecutor communicating with an MCPServer via MCP protocol (in-process, stdio, or SSE)."""

    def __init__(
        self,
        server: MCPServer | StdioServerParameters | str,
        read_timeout_seconds: float = 30.0,
    ) -> None:
        self._server = server
        self._read_timeout_seconds = read_timeout_seconds

    async def alist_tools(self) -> list[str]:
        async with Client(self._server, read_timeout_seconds=self._read_timeout_seconds) as client:
            listed = await client.list_tools()
            return [tool.name for tool in listed.tools]

    async def _acall(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        async with Client(self._server, read_timeout_seconds=self._read_timeout_seconds) as client:
            result = await client.call_tool(name, arguments or {})
        return _extract_tool_payload(result)

    async def aget_schema(self) -> str:
        payload = await self._acall("get_schema")
        return str(payload or "")

    async def arun_sql(self, sql: str) -> dict[str, Any]:
        payload = await self._acall("query_financials", {"sql": sql})
        if not isinstance(payload, dict):
            raise MCPToolError(f"Unexpected query_financials payload type: {type(payload)}")
        return payload

    async def asearch_filings(
        self,
        query: str,
        ticker: str | None = None,
        fiscal_year: int | None = None,
        k: int = 5,
    ) -> list[RetrievedChunk]:
        args: dict[str, Any] = {"query": query, "k": k}
        if ticker is not None:
            args["ticker"] = ticker
        if fiscal_year is not None:
            args["fiscal_year"] = fiscal_year
        payload = await self._acall("search_filings", args)
        if not isinstance(payload, list):
            return []
        return [RetrievedChunk.model_validate(item) for item in payload]

    def get_schema(self) -> str:
        return _run_sync(self.aget_schema())

    def run_sql(self, sql: str) -> dict[str, Any]:
        return _run_sync(self.arun_sql(sql))

    def search_filings(
        self,
        query: str,
        ticker: str | None = None,
        fiscal_year: int | None = None,
        k: int = 5,
    ) -> list[RetrievedChunk]:
        return _run_sync(
            self.asearch_filings(query=query, ticker=ticker, fiscal_year=fiscal_year, k=k)
        )
