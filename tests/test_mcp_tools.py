"""Unit and end-to-end MCP protocol tests for DirectToolExecutor and MCPToolExecutor (T07)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from fin_agent.mcp_server.client import DirectToolExecutor, MCPToolError, MCPToolExecutor
from fin_agent.mcp_server.server import create_mcp_server
from fin_agent.retrieval.hybrid_store import HybridRetriever
from fin_agent.sql.executor import SQLExecutor
from fin_agent.sql.guard import SQLSecurityError
from fin_agent.sql.schema import init_db


@pytest.fixture
def temp_backend(tmp_path: Path, fake_embedder, make_chunk):
    db_path = tmp_path / "financials.db"
    init_db(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO companies (ticker, cik, name, fiscal_year_end_month) VALUES (?, ?, ?, ?)",
            ("NVDA", "0001045810", "NVIDIA Corporation", 1),
        )
        conn.execute(
            """
            INSERT INTO annual_financials (
                ticker, fiscal_year, period_end_date, revenue_musd, net_income_musd
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("NVDA", 2025, "2025-01-26", 130497.0, 72880.0),
        )
        conn.commit()

    sql_executor = SQLExecutor(db_path=db_path)
    retriever = HybridRetriever(embedder=fake_embedder)
    retriever.add(
        [
            make_chunk(
                "NVDA_2025_item_1a_risks::0000",
                "NVIDIA supply chain concentration risk with foundry partners.",
                ticker="NVDA",
                fiscal_year=2025,
            ),
            make_chunk(
                "AAPL_2025_item_7_mda::0000",
                "Apple iPhone revenue grew in fiscal 2025.",
                ticker="AAPL",
                fiscal_year=2025,
                section="item_7_mda",
            ),
        ]
    )
    yield sql_executor, retriever
    retriever.close()


def test_direct_tool_executor_sql_and_rag(temp_backend) -> None:
    sql_executor, retriever = temp_backend
    tools = DirectToolExecutor(sql_executor=sql_executor, retriever=retriever)

    assert "annual_financials" in tools.get_schema()
    res = tools.run_sql("SELECT ticker, revenue_musd FROM annual_financials WHERE ticker = 'NVDA'")
    assert res["row_count"] == 1
    assert res["rows"] == [["NVDA", 130497.0]]

    with pytest.raises(SQLSecurityError):
        tools.run_sql("DROP TABLE annual_financials")

    chunks = tools.search_filings("supply chain risk", ticker="NVDA", fiscal_year=2025, k=3)
    assert len(chunks) == 1
    assert chunks[0].chunk.ticker == "NVDA"


@pytest.mark.asyncio
async def test_mcp_tool_executor_end_to_end_in_process(temp_backend) -> None:
    sql_executor, retriever = temp_backend
    server = create_mcp_server(sql_executor=sql_executor, retriever=retriever, use_rerank=False)
    mcp_tools = MCPToolExecutor(server)

    tool_names = await mcp_tools.alist_tools()
    assert set(tool_names) == {"get_schema", "query_financials", "search_filings"}

    schema = await mcp_tools.aget_schema()
    assert "CREATE TABLE annual_financials" in schema

    sql_res = await mcp_tools.arun_sql(
        "SELECT ticker, fiscal_year, revenue_musd FROM annual_financials"
    )
    assert sql_res["columns"] == ["ticker", "fiscal_year", "revenue_musd"]
    assert sql_res["rows"] == [["NVDA", 2025, 130497.0]]
    assert sql_res["row_count"] == 1

    # Dangerous SQL must be rejected by sql_guard behind the MCP tool
    with pytest.raises(MCPToolError):
        await mcp_tools.arun_sql("DELETE FROM annual_financials")

    # Verify DB rows remain intact
    verify = await mcp_tools.arun_sql("SELECT COUNT(*) FROM annual_financials")
    assert verify["rows"] == [[1]]

    rag_res = await mcp_tools.asearch_filings(
        "supply chain risk", ticker="NVDA", fiscal_year=2025, k=2
    )
    assert len(rag_res) == 1
    assert rag_res[0].chunk.chunk_id == "NVDA_2025_item_1a_risks::0000"


def test_mcp_tool_executor_sync_interface(temp_backend) -> None:
    sql_executor, retriever = temp_backend
    server = create_mcp_server(sql_executor=sql_executor, retriever=retriever, use_rerank=False)
    mcp_tools = MCPToolExecutor(server)

    assert "companies" in mcp_tools.get_schema()
    sql_res = mcp_tools.run_sql("SELECT revenue_musd FROM annual_financials WHERE ticker='NVDA'")
    assert sql_res["rows"] == [[130497.0]]
    rag_res = mcp_tools.search_filings("iPhone revenue", ticker="AAPL", fiscal_year=2025, k=2)
    assert len(rag_res) == 1
    assert rag_res[0].chunk.ticker == "AAPL"
