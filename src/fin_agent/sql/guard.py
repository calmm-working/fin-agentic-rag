"""Static SQL safety guard enforcing read-only single SELECT queries."""

from __future__ import annotations

import re


class SQLSecurityError(ValueError):
    """Raised when an SQL query violates read-only or safety rules."""


_FORBIDDEN_KEYWORDS: tuple[str, ...] = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "CREATE",
    "REPLACE",
    "TRUNCATE",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "VACUUM",
    "REINDEX",
    "LOAD_EXTENSION",
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT",
    "RELEASE",
)

_FORBIDDEN_PATTERN = re.compile(
    r"\b(" + "|".join(_FORBIDDEN_KEYWORDS) + r")\b",
    re.IGNORECASE,
)

_ALLOWED_START_PATTERN = re.compile(r"^(SELECT|WITH)\b", re.IGNORECASE)
_TOP_LEVEL_LIMIT_PATTERN = re.compile(r"\bLIMIT\s+\d+\b", re.IGNORECASE)


def _strip_comments_and_literals(sql: str) -> str:
    """Replace SQL string literals with empty quotes and remove SQL comments."""
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        # Single-line comment: -- ...
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            i += 2
            while i < n and sql[i] != "\n":
                i += 1
            out.append(" ")
            continue
        # Block comment: /* ... */
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i = min(i + 2, n)
            out.append(" ")
            continue
        # Single-quoted string literal
        if ch == "'":
            i += 1
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out.append("''")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _has_top_level_limit(sanitized_sql: str) -> bool:
    """Return True if a LIMIT <int> clause exists at parenthesis depth 0."""
    top_level_chars: list[str] = []
    depth = 0
    for ch in sanitized_sql:
        if ch == "(":
            depth += 1
            top_level_chars.append(" ")
        elif ch == ")":
            depth = max(0, depth - 1)
            top_level_chars.append(" ")
        elif depth == 0:
            top_level_chars.append(ch)
    top_level_sql = "".join(top_level_chars)
    return bool(_TOP_LEVEL_LIMIT_PATTERN.search(top_level_sql))


def _clamp_or_append_limit(cleaned_sql: str, sanitized_sql: str, max_rows: int) -> str:
    """Clamp any top-level `LIMIT N` > `max_rows`, or append `LIMIT {max_rows}` if absent."""
    if not _has_top_level_limit(sanitized_sql):
        return f"{cleaned_sql} LIMIT {max_rows}"

    def _replace(match: re.Match[str]) -> str:
        val = int(match.group(1))
        return f"LIMIT {min(val, max_rows)}"

    return re.sub(r"\bLIMIT\s+(\d+)\b", _replace, cleaned_sql, flags=re.IGNORECASE)


def validate_sql(sql: str, max_rows: int = 100) -> str:
    """Validate read-only SELECT query. Raises SQLSecurityError on any violation.

    Automatically appends `LIMIT {max_rows}` if no top-level LIMIT clause is present.
    """
    if max_rows <= 0:
        raise SQLSecurityError("max_rows must be a positive integer.")

    if not isinstance(sql, str):
        raise SQLSecurityError("SQL query must be a string.")

    cleaned = sql.strip()
    if not cleaned:
        raise SQLSecurityError("SQL query must not be empty.")

    # Safely strip at most one trailing semicolon.
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if not cleaned:
        raise SQLSecurityError("SQL query must not be empty.")

    sanitized = _strip_comments_and_literals(cleaned).strip()
    if not sanitized:
        raise SQLSecurityError("SQL query must not be empty.")

    if ";" in sanitized:
        raise SQLSecurityError("Multi-statement SQL queries are not allowed.")

    if not _ALLOWED_START_PATTERN.match(sanitized):
        raise SQLSecurityError("Only read-only SELECT (or WITH ... SELECT) queries are allowed.")

    match = _FORBIDDEN_PATTERN.search(sanitized)
    if match:
        raise SQLSecurityError(f"Forbidden SQL keyword detected: {match.group(1).upper()}")

    if not re.search(r"\bSELECT\b", sanitized, re.IGNORECASE):
        raise SQLSecurityError("Query must contain a SELECT statement.")

    return _clamp_or_append_limit(cleaned, sanitized, max_rows)
