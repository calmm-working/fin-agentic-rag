"""Offline unit tests for Streamlit UI SQL table & Trace Waterfall helpers (task T13)."""

from __future__ import annotations

from fin_agent.agent.models import AgentResponse
from fin_agent.observability.tracer import TraceSpan
from fin_agent.ui.streamlit_app import (
    build_waterfall_rows,
    format_sql_table_rows,
    render_waterfall_html,
)


def test_format_sql_table_rows_maps_columns_and_rows() -> None:
    sql_result = {
        "columns": ["ticker", "fiscal_year", "revenue_musd"],
        "rows": [["NVDA", 2025, 130497.0], ["AAPL", 2025, 416161.0]],
    }
    table = format_sql_table_rows(sql_result)
    assert len(table) == 2
    assert table[0] == {"ticker": "NVDA", "fiscal_year": 2025, "revenue_musd": 130497.0}
    assert format_sql_table_rows(None) == []


def test_build_waterfall_rows_computes_offsets_and_widths() -> None:
    spans = [
        TraceSpan(name="cache", latency_ms=10.0),
        TraceSpan(name="route", latency_ms=30.0, input_tokens=100, output_tokens=20),
        TraceSpan(name="tool_sql", latency_ms=10.0),
        TraceSpan(name="synthesize", latency_ms=50.0, input_tokens=200, output_tokens=80),
    ]
    rows = build_waterfall_rows(spans)
    assert [r["name"] for r in rows] == ["cache", "route", "tool_sql", "synthesize"]
    assert rows[0]["left_pct"] == 0.0
    assert rows[1]["left_pct"] == 10.0
    assert rows[2]["left_pct"] == 40.0
    assert rows[3]["left_pct"] == 50.0
    assert rows[3]["tokens"] == 280


def test_render_waterfall_html_shows_cache_hit_badge() -> None:
    resp = AgentResponse(
        answer="Cached answer",
        route="sql_only",
        cache_hit=True,
        total_latency_ms=24.5,
        total_tokens=0,
        spans=[TraceSpan(name="cache", latency_ms=24.5, cache_hit=True)],
    )
    html_out = render_waterfall_html(resp)
    assert "CACHE HIT" in html_out
    assert "24.50 ms" in html_out
    assert "cache [HIT]" in html_out
