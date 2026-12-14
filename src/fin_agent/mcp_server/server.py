"""MCP Server exposing read-only SQL and 10-K Hybrid RAG tools.

Tools exposed:
- `get_schema`: Return SQLite schema DDL for companies and annual_financials.
- `query_financials`: Execute a validated read-only SELECT query on financials.db.
- `search_filings`: Hybrid BM25 + Vector + Rerank search over SEC 10-K filings.

Usage:
    uv run python -m fin_agent.mcp_server.server
"""

from __future__ import annotations

import argparse
import logging
from typing import Any

from mcp.server.mcpserver import MCPServer

from fin_agent.config import get_settings
from fin_agent.retrieval.embedder import HFEmbedder
from fin_agent.retrieval.hybrid_store import HybridRetriever
from fin_agent.retrieval.reranker import HFReranker
from fin_agent.sql.executor import SQLExecutor

logger = logging.getLogger(__name__)


def create_mcp_server(
    sql_executor: SQLExecutor,
    retriever: HybridRetriever,
    *,
    use_rerank: bool = True,
    use_bm25: bool = True,
) -> MCPServer:
    """Create an MCPServer instance wrapping `SQLExecutor` and `HybridRetriever`."""
    server = MCPServer(
        name="fin-agent-tools",
        instructions=(
            "Read-only financial analytics tools backed by SEC EDGAR XBRL (SQLite) "
            "and 10-K narrative filings (Hybrid BM25 + Qdrant Vector + Reranker)."
        ),
    )

    @server.tool()
    def get_schema() -> str:
        """Return the read-only SQLite table schema for companies and annual_financials."""
        return sql_executor.get_schema()

    @server.tool()
    def query_financials(sql: str) -> dict[str, Any]:
        """Run a read-only SELECT SQL query against financials.db (enforced by sql_guard)."""
        return sql_executor.execute(sql)

    @server.tool()
    def search_filings(
        query: str,
        ticker: str | None = None,
        fiscal_year: int | None = None,
        k: int = 5,
    ) -> list[dict[str, Any]]:
        """Search SEC 10-K Item 1A (Risk Factors) and Item 7 (MD&A) chunks."""
        items = retriever.search(
            query=query,
            k=k,
            ticker=ticker,
            fiscal_year=fiscal_year,
            use_rerank=use_rerank,
            use_bm25=use_bm25,
        )
        return [item.model_dump() for item in items]

    return server


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the FinAgent MCP Server.")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio).",
    )
    parser.add_argument(
        "--no-rerank",
        action="store_true",
        help="Disable Hugging Face cross-encoder reranker.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    sql_executor = SQLExecutor(db_path=settings.db_path)
    embedder = HFEmbedder(model_name=settings.hf_embed_model)
    reranker = None if args.no_rerank else HFReranker(model_name=settings.hf_rerank_model)
    retriever = HybridRetriever(
        embedder=embedder,
        reranker=reranker,
        qdrant_path=settings.index_dir / "qdrant",
        bm25_path=settings.index_dir / "bm25.pkl",
    )

    server = create_mcp_server(
        sql_executor=sql_executor,
        retriever=retriever,
        use_rerank=not args.no_rerank,
    )
    logger.info("Starting MCPServer 'fin-agent-tools' on transport=%s", args.transport)
    try:
        server.run(transport=args.transport)
    finally:
        retriever.close()


if __name__ == "__main__":
    main()
