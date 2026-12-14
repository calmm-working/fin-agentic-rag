"""Contract tests for sql.guard (task T01). See docs/ARCHITECTURE.md section 4."""

import pytest


def _api():
    from fin_agent.sql.guard import SQLSecurityError, validate_sql

    return validate_sql, SQLSecurityError


def test_valid_select_passes_and_appends_limit():
    validate_sql, _ = _api()
    out = validate_sql(
        "SELECT ticker, revenue_musd FROM annual_financials WHERE fiscal_year = 2024"
    )
    assert out.upper().startswith("SELECT ")
    assert "LIMIT 100" in out.upper()


def test_existing_limit_is_preserved():
    validate_sql, _ = _api()
    out = validate_sql("SELECT ticker FROM companies LIMIT 5", max_rows=100)
    assert "LIMIT 5" in out.upper()
    assert "LIMIT 100" not in out.upper()


def test_cte_with_select_is_allowed():
    validate_sql, _ = _api()
    sql = "WITH yoy AS (SELECT ticker, revenue_musd FROM annual_financials) SELECT * FROM yoy"
    out = validate_sql(sql)
    assert "LIMIT 100" in out.upper()


@pytest.mark.parametrize(
    "bad_sql",
    [
        "",
        "   ",
        "DROP TABLE annual_financials",
        "DELETE FROM annual_financials WHERE ticker = 'NVDA'",
        "UPDATE annual_financials SET revenue_musd = 0",
        "INSERT INTO companies VALUES ('X', '0', 'X', 12)",
        "ALTER TABLE companies ADD COLUMN x TEXT",
        "PRAGMA table_info(companies)",
        "ATTACH DATABASE '/tmp/x.db' AS x",
        "SELECT * FROM companies; DROP TABLE companies;",
        "SELECT * FROM companies; SELECT * FROM annual_financials",
    ],
)
def test_dangerous_or_multi_statement_sql_is_rejected(bad_sql):
    validate_sql, SQLSecurityError = _api()
    with pytest.raises(SQLSecurityError):
        validate_sql(bad_sql)


def test_trailing_single_semicolon_is_stripped_safely():
    validate_sql, _ = _api()
    out = validate_sql("SELECT ticker FROM companies;")
    assert ";" not in out
    assert "LIMIT 100" in out.upper()
