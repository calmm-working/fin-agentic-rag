"""Unit tests for read-only SQLExecutor and schema utilities (task T01)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from fin_agent.sql.executor import SQLExecutionError, SQLExecutor, SQLTimeoutError
from fin_agent.sql.guard import SQLSecurityError
from fin_agent.sql.schema import get_schema_description, init_db


@pytest.fixture
def sample_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "financials.db"
    init_db(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO companies (ticker, cik, name, fiscal_year_end_month) VALUES (?, ?, ?, ?)",
            [
                ("NVDA", "0001045810", "NVIDIA Corporation", 1),
                ("AAPL", "0000320193", "Apple Inc.", 9),
                ("MSFT", "0000789019", "Microsoft Corporation", 6),
            ],
        )
        conn.executemany(
            """
            INSERT INTO annual_financials (
                ticker, fiscal_year, period_end_date, revenue_musd, net_income_musd
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [
                ("NVDA", 2024, "2024-01-28", 60922.0, 29760.0),
                ("NVDA", 2025, "2025-01-26", 130497.0, 72880.0),
                ("AAPL", 2024, "2024-09-28", 391035.0, 93736.0),
            ],
        )
        conn.commit()
    return db_path


def test_execute_select_returns_columns_rows_and_count(sample_db: Path) -> None:
    executor = SQLExecutor(sample_db)
    result = executor.execute(
        "SELECT ticker, fiscal_year, revenue_musd "
        "FROM annual_financials WHERE ticker = 'NVDA' ORDER BY fiscal_year"
    )
    assert result["columns"] == ["ticker", "fiscal_year", "revenue_musd"]
    assert result["rows"] == [
        ["NVDA", 2024, 60922.0],
        ["NVDA", 2025, 130497.0],
    ]
    assert result["row_count"] == 2
    assert "LIMIT 100" in result["sql"].upper()


def test_execute_applies_sql_guard_and_blocks_writes(sample_db: Path) -> None:
    executor = SQLExecutor(sample_db)
    with pytest.raises(SQLSecurityError):
        executor.execute("DELETE FROM companies WHERE ticker = 'NVDA'")

    check = executor.execute("SELECT COUNT(*) AS cnt FROM companies")
    assert check["rows"] == [[3]]


def test_connection_is_strictly_read_only(sample_db: Path) -> None:
    executor = SQLExecutor(sample_db)
    conn = executor._connect_ro()
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO companies VALUES ('TEST', '0000000000', 'Test Inc.', 12)")
    finally:
        conn.close()


def test_execute_enforces_max_rows_limit(sample_db: Path) -> None:
    executor = SQLExecutor(sample_db, max_rows=2)
    result = executor.execute("SELECT ticker FROM companies ORDER BY ticker")
    assert result["row_count"] == 2
    assert result["rows"] == [["AAPL"], ["MSFT"]]


def test_execute_timeout_interrupts_long_query(sample_db: Path) -> None:
    executor = SQLExecutor(sample_db, timeout_seconds=0.02, max_rows=10)
    heavy_sql = (
        "WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 10000000) "
        "SELECT SUM(x) FROM cnt"
    )
    with pytest.raises(SQLTimeoutError):
        executor.execute(heavy_sql)


def test_execute_invalid_table_raises_sql_execution_error(sample_db: Path) -> None:
    executor = SQLExecutor(sample_db)
    with pytest.raises(SQLExecutionError):
        executor.execute("SELECT * FROM nonexistent_table")


def test_get_schema_returns_tables(sample_db: Path) -> None:
    executor = SQLExecutor(sample_db)
    schema = executor.get_schema()
    assert "CREATE TABLE companies" in schema
    assert "CREATE TABLE annual_financials" in schema
    assert "revenue_musd" in get_schema_description()


def test_missing_db_raises_file_not_found(tmp_path: Path) -> None:
    executor = SQLExecutor(tmp_path / "does_not_exist.db")
    with pytest.raises(FileNotFoundError):
        executor.execute("SELECT 1")


def test_validate_sql_clamps_excessive_limit() -> None:
    from fin_agent.sql.guard import validate_sql

    clamped = validate_sql("SELECT ticker FROM companies LIMIT 999999", max_rows=100)
    assert clamped.endswith("LIMIT 100")
    kept = validate_sql("SELECT ticker FROM companies LIMIT 10", max_rows=100)
    assert kept.endswith("LIMIT 10")
