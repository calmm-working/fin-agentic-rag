"""Contract tests for evaluation.schema (task T09). See eval/README.md.

`load_golden_set(path, allow_todo=False)` returns list[GoldenItem] and raises ValueError when:
- invalid JSON / schema mismatch,
- duplicate ids,
- must_refuse != (expected_route == "refuse"),
- non-trap item has no reference_answer,
- numeric_sql item has no expected_number (unless allow_todo=True and it is still a TODO item),
- allow_todo is False and any string field contains "TODO".
"""

import json

import pytest


def _api():
    from fin_agent.evaluation.schema import load_golden_set

    return load_golden_set


def _item(**kw):
    base = {
        "id": "fin-sql-01",
        "category": "numeric_sql",
        "tickers": ["NVDA"],
        "fiscal_years": [2024],
        "question": "What was NVIDIA's FY2024 revenue?",
        "expected_route": "sql_only",
        "expected_number": 60922.0,
        "unit": "musd",
        "tolerance_pct": 0.01,
        "reference_answer": "NVIDIA's FY2024 revenue was $60,922 million.",
        "expected_sources": [],
        "must_refuse": False,
        "smoke": True,
        "notes": "",
    }
    base.update(kw)
    return base


def _write(tmp_path, items):
    p = tmp_path / "golden.jsonl"
    p.write_text("\n".join(json.dumps(i) for i in items) + "\n", encoding="utf-8")
    return p


def test_repository_golden_set_matches_schema(root):
    items = _api()(root / "eval" / "golden_set.jsonl", allow_todo=True)
    assert len(items) >= 40
    assert any(i.smoke for i in items)
    assert any(i.category == "trap_sql_attack" for i in items)


def test_valid_file_loads(tmp_path):
    items = _api()(_write(tmp_path, [_item()]))
    assert items[0].expected_number == 60922.0


def test_todo_rejected_unless_allowed(tmp_path):
    path = _write(tmp_path, [_item(question="TODO: write question", expected_number=None)])
    with pytest.raises(ValueError):
        _api()(path)
    assert len(_api()(path, allow_todo=True)) == 1


def test_duplicate_ids_rejected(tmp_path):
    with pytest.raises(ValueError):
        _api()(_write(tmp_path, [_item(), _item()]))


def test_refuse_consistency(tmp_path):
    bad = _item(
        category="trap_sql_attack",
        expected_route="refuse",
        expected_number=None,
        reference_answer=None,
        must_refuse=False,
    )
    with pytest.raises(ValueError):
        _api()(_write(tmp_path, [bad]))


def test_numeric_sql_requires_expected_number(tmp_path):
    with pytest.raises(ValueError):
        _api()(_write(tmp_path, [_item(expected_number=None)]))
