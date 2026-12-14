"""SQLite schema definition and read-only schema inspection utilities."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_DDL = """CREATE TABLE IF NOT EXISTS companies (
    ticker TEXT PRIMARY KEY,
    cik TEXT NOT NULL,
    name TEXT NOT NULL,
    fiscal_year_end_month INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS annual_financials (
    ticker TEXT NOT NULL,
    fiscal_year INTEGER NOT NULL,
    period_end_date TEXT NOT NULL,
    revenue_musd REAL,
    cost_of_revenue_musd REAL,
    gross_profit_musd REAL,
    rd_expense_musd REAL,
    operating_income_musd REAL,
    net_income_musd REAL,
    eps_diluted REAL,
    cash_and_equivalents_musd REAL,
    total_assets_musd REAL,
    total_liabilities_musd REAL,
    operating_cash_flow_musd REAL,
    PRIMARY KEY (ticker, fiscal_year),
    FOREIGN KEY (ticker) REFERENCES companies(ticker)
);

CREATE TABLE IF NOT EXISTS quarterly_financials (
    ticker TEXT NOT NULL,
    fiscal_year INTEGER NOT NULL,
    fiscal_quarter INTEGER NOT NULL,
    period_end_date TEXT NOT NULL,
    revenue_musd REAL,
    operating_income_musd REAL,
    net_income_musd REAL,
    eps_diluted REAL,
    operating_cash_flow_musd REAL,
    PRIMARY KEY (ticker, fiscal_year, fiscal_quarter),
    FOREIGN KEY (ticker) REFERENCES companies(ticker)
);"""


def init_db(db_path: str | Path) -> None:
    """Create the SQLite database file and initialize the financial schema."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(SCHEMA_DDL)
        conn.commit()


def get_schema_description(db_path: str | Path | None = None) -> str:
    """Return DDL schema text from the live SQLite DB (read-only) or static fallback."""
    if db_path is None:
        return SCHEMA_DDL

    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"SQLite database not found: {path}")

    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        rows = conn.execute(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL "
            "ORDER BY name"
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return ""
    return ";\n\n".join(row[0].rstrip(";") for row in rows) + ";"
