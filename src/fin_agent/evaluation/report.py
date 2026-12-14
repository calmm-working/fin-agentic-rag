"""Markdown and JSON report generator for evaluation runs (task T09)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from fin_agent.evaluation.metrics import EvalCaseResult


def get_git_commit() -> str:
    """Return short git HEAD commit hash, or 'uninitialized' if not a git repo."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or "unknown"
    except Exception:
        return "uninitialized"


def _fmt(val: Any) -> str:
    if val is None:
        return "N/A"
    if isinstance(val, float):
        return f"{val:.4f}" if val <= 1.0 else f"{val:,.2f}"
    return str(val)


def _fmt_delta(curr: Any, prev: Any) -> str:
    if not isinstance(curr, int | float) or not isinstance(prev, int | float):
        return "—"
    diff = curr - prev
    sign = "+" if diff >= 0 else ""
    if abs(curr) <= 1.0 and abs(prev) <= 1.0:
        return f"{sign}{diff:.4f}"
    return f"{sign}{diff:,.2f}"


def render_markdown_report(
    report: dict[str, Any],
    prev_report: dict[str, Any] | None = None,
) -> str:
    """Render a human-readable Markdown benchmark report with span breakdown and failures."""
    meta = report["metadata"]
    overall = report["metrics"]["overall"]
    prev_overall = (prev_report or {}).get("metrics", {}).get("overall", {})
    by_cat = report["metrics"]["by_category"]
    spans = report["metrics"]["span_breakdown"]
    cases = report["cases"]

    lines: list[str] = [
        f"# Evaluation Report — `{meta['run_id']}`",
        "",
        "## 1. Run Metadata",
        f"- **Version**: `{meta['version']}`",
        f"- **Config**: `{meta['config_path']}`",
        f"- **Git commit**: `{meta['git_commit']}`",
        f"- **Golden set SHA256**: `{meta['golden_sha256']}`",
        f"- **Smoke only**: `{meta['smoke']}`",
        f"- **Total cases**: `{overall['total_cases']}`",
        "",
        "## 2. Overall Metrics",
        "",
        "| Metric | Value | Δ vs Previous |",
        "|---|---:|---:|",
    ]

    metric_order = [
        "numeric_accuracy",
        "tool_selection_accuracy",
        "sql_execution_success",
        "sql_safety_pass_rate",
        "retrieval_hit@5",
        "faithfulness",
        "trap_refusal_rate",
        "false_refusal_rate",
        "latency_p50_ms",
        "latency_p95_ms",
        "tokens_per_query",
    ]
    for key in metric_order:
        val_s = _fmt(overall.get(key))
        delta_s = _fmt_delta(overall.get(key), prev_overall.get(key))
        lines.append(f"| `{key}` | {val_s} | {delta_s} |")

    lines.extend(
        [
            "",
            "## 3. Metrics by Category",
            "",
            "| Category | N | Route Acc | Numeric Acc | Hit@5 | Faithfulness | p50 ms | Tokens/q |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for cat, stats in by_cat.items():
        lines.append(
            f"| `{cat}` | {stats['count']} | {_fmt(stats['route_accuracy'])} | "
            f"{_fmt(stats['numeric_accuracy'])} | {_fmt(stats['retrieval_hit@5'])} | "
            f"{_fmt(stats['faithfulness'])} | {_fmt(stats['latency_p50_ms'])} | "
            f"{_fmt(stats['tokens_per_query'])} |"
        )

    lines.extend(
        [
            "",
            "## 4. Latency & Token Breakdown by `TraceSpan`",
            "",
            "| Span | Count | Mean Latency (ms) | p95 Latency (ms) | Mean Tokens |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for name, stats in spans.items():
        lines.append(
            f"| `{name}` | {stats['count']} | {stats['mean_latency_ms']:,.2f} | "
            f"{stats['p95_latency_ms']:,.2f} | {stats['mean_tokens']:,.2f} |"
        )

    failed = [c for c in cases if c.get("error_code")]
    lines.extend(
        [
            "",
            f"## 5. Failed Cases ({len(failed)}/{len(cases)})",
            "",
        ]
    )
    if not failed:
        lines.append("No failed cases.")
    else:
        lines.append("| ID | Category | Error Code | Expected Route | Actual Route | Question |")
        lines.append("|---|---|---|---|---|---|")
        for c in failed:
            q_short = str(c["question"]).replace("|", "\\|")[:80]
            lines.append(
                f"| `{c['item_id']}` | `{c['category']}` | `{c['error_code']}` | "
                f"`{c['expected_route']}` | `{c['actual_route']}` | {q_short} |"
            )

    warm_cache = report.get("warm_cache")
    if isinstance(warm_cache, dict):
        mean_ms = _fmt(warm_cache.get("cache_hit_latency_mean_ms"))
        p50_ms = _fmt(warm_cache.get("cache_hit_latency_p50_ms"))
        p95_ms = _fmt(warm_cache.get("cache_hit_latency_p95_ms"))
        lines.extend(
            [
                "",
                "## 6. Warm Cache Benchmark",
                "",
                "| Metric | Value |",
                "|---|---:|",
                f"| `cache_hit_rate` | {_fmt(warm_cache.get('cache_hit_rate'))} "
                f"({warm_cache.get('hits', 0)}/{warm_cache.get('total', 0)}) |",
                f"| `cache_hit_latency_mean_ms` | {mean_ms} |",
                f"| `cache_hit_latency_p50_ms` | {p50_ms} |",
                f"| `cache_hit_latency_p95_ms` | {p95_ms} |",
                f"| `tokens_saved` | {warm_cache.get('tokens_saved', 0):,} "
                f"({_fmt(warm_cache.get('tokens_saved_pct'))}) |",
                f"| `false_hits` | {warm_cache.get('false_hits', 0)} |",
            ]
        )

    return "\n".join(lines) + "\n"


def save_report(
    *,
    output_dir: Path,
    run_id: str,
    version: str,
    config_path: str,
    config: dict[str, Any],
    golden_sha256: str,
    smoke: bool,
    metrics: dict[str, Any],
    cases: list[EvalCaseResult],
    prev_report_path: Path | None = None,
    warm_cache: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    """Write `<run_id>.json` and `<run_id>.md` into `output_dir`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    prev_data: dict[str, Any] | None = None
    if prev_report_path is not None and prev_report_path.exists():
        prev_data = json.loads(prev_report_path.read_text(encoding="utf-8"))

    report: dict[str, Any] = {
        "metadata": {
            "run_id": run_id,
            "version": version,
            "config_path": config_path,
            "config": config,
            "git_commit": get_git_commit(),
            "golden_sha256": golden_sha256,
            "smoke": smoke,
        },
        "metrics": metrics,
        "cases": [c.model_dump() for c in cases],
    }
    if warm_cache is not None:
        report["warm_cache"] = warm_cache

    json_path = output_dir / f"{run_id}.json"
    md_path = output_dir / f"{run_id}.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    md_path.write_text(render_markdown_report(report, prev_report=prev_data), encoding="utf-8")
    return json_path, md_path
