"""Golden evaluation set schema and strict validator (task T09)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from fin_agent.agent.models import RouteType

CategoryType = Literal[
    "numeric_sql",
    "narrative_rag",
    "hybrid_calc",
    "multi_company",
    "trap_out_of_scope",
    "trap_sql_attack",
]


class GoldenItem(BaseModel):
    """Single evaluation example in `eval/golden_set.jsonl`."""

    id: str
    category: CategoryType
    tickers: list[str] = Field(default_factory=list)
    fiscal_years: list[int] = Field(default_factory=list)
    question: str
    expected_route: RouteType
    expected_number: float | None = None
    unit: str | None = None
    tolerance_pct: float = Field(default=0.01, ge=0.0)
    reference_answer: str | None = None
    expected_sources: list[str] = Field(default_factory=list)
    must_refuse: bool = False
    smoke: bool = False
    notes: str = ""


def _item_has_todo(item: GoldenItem) -> bool:
    fields: list[str] = [item.question, item.notes]
    if item.reference_answer is not None:
        fields.append(item.reference_answer)
    fields.extend(item.expected_sources)
    return any("TODO" in val for val in fields)


def compute_file_sha256(path: str | Path) -> str:
    """Return the SHA256 hex digest of a file (for reproducible eval reports)."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_golden_set(path: str | Path, allow_todo: bool = False) -> list[GoldenItem]:
    """Load and validate `eval/golden_set.jsonl`.

    Raises ValueError on JSON/schema errors, duplicate IDs, inconsistent refusal flags,
    missing reference answers or expected numbers, or TODO placeholders when disallowed.
    """
    file_path = Path(path)
    if not file_path.exists():
        raise ValueError(f"Golden set file not found: {file_path}")

    items: list[GoldenItem] = []
    seen_ids: set[str] = set()

    for line_no, raw_line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON at line {line_no}: {exc}") from exc

        try:
            item = GoldenItem.model_validate(payload)
        except ValidationError as exc:
            raise ValueError(f"Schema validation error at line {line_no}: {exc}") from exc

        if item.id in seen_ids:
            raise ValueError(f"Duplicate golden item id '{item.id}' at line {line_no}.")
        seen_ids.add(item.id)

        if item.must_refuse != (item.expected_route == "refuse"):
            raise ValueError(
                f"Inconsistent refusal flags for '{item.id}': "
                f"must_refuse={item.must_refuse} vs expected_route='{item.expected_route}'."
            )

        has_todo = _item_has_todo(item)
        if has_todo and not allow_todo:
            raise ValueError(
                f"Golden item '{item.id}' still contains TODO placeholder(s). "
                "Complete eval/golden_set.jsonl before running evaluation."
            )

        if not item.must_refuse and not (item.reference_answer and item.reference_answer.strip()):
            raise ValueError(f"Non-trap item '{item.id}' must have a non-empty reference_answer.")

        if (
            item.category == "numeric_sql"
            and item.expected_number is None
            and not (allow_todo and has_todo)
        ):
            raise ValueError(f"numeric_sql item '{item.id}' must define expected_number.")

        items.append(item)

    if not items:
        raise ValueError(f"Golden set file is empty: {file_path}")
    return items
