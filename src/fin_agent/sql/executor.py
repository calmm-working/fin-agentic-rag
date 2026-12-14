"""Read-only SQLite query executor with static SQL guard and timeout enforcement."""

from __future__ import annotations

import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

from fin_agent.sql.guard import validate_sql
from fin_agent.sql.schema import get_schema_description

logger = logging.getLogger(__name__)


class SQLExecutionError(RuntimeError):
    """Raised when a validated SQL query fails during execution."""


class SQLTimeoutError(SQLExecutionError):
    """Raised when an SQL query exceeds its configured execution timeout."""


class SQLExecutor:
    """Executes validated read-only SELECT queries against a SQLite database."""

    def __init__(
        self,
        db_path: str | Path,
        timeout_seconds: float = 5.0,
        max_rows: int = 100,
    ) -> None:
        self.db_path = Path(db_path)
        self.timeout_seconds = timeout_seconds
        self.max_rows = max_rows

    def _connect_ro(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(f"SQLite database not found: {self.db_path}")
        uri = f"{self.db_path.resolve().as_uri()}?mode=ro"
        return sqlite3.connect(uri, uri=True, timeout=self.timeout_seconds)

    def get_schema(self) -> str:
        """Return the database table definitions."""
        return get_schema_description(self.db_path)

    def execute(self, sql: str) -> dict[str, Any]:
        """Validate and execute a read-only SQL query.

        Returns a dict with keys: `columns`, `rows`, `row_count`, and `sql`.
        """
        safe_sql = validate_sql(sql, max_rows=self.max_rows)
        conn = self._connect_ro()
        timed_out = False
        deadline = time.monotonic() + self.timeout_seconds

        def _progress_handler() -> int:
            nonlocal timed_out
            if time.monotonic() > deadline:
                timed_out = True
                return 1
            return 0

        try:
            conn.set_progress_handler(_progress_handler, 1000)
            cursor = conn.execute(safe_sql)
            columns = [desc[0] for desc in (cursor.description or [])]
            rows = [list(row) for row in cursor.fetchall()]
        except sqlite3.OperationalError as exc:
            if timed_out or "interrupted" in str(exc).lower():
                raise SQLTimeoutError(
                    f"SQL query exceeded timeout of {self.timeout_seconds:.2f}s."
                ) from exc
            raise SQLExecutionError(f"SQL execution failed: {exc}") from exc
        except sqlite3.Error as exc:
            raise SQLExecutionError(f"SQL execution failed: {exc}") from exc
        finally:
            conn.set_progress_handler(None, 0)
            conn.close()

        logger.debug("Executed read-only SQL (%d rows): %s", len(rows), safe_sql)
        return {
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "sql": safe_sql,
        }
