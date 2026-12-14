"""Evaluation CLI runner executing golden set against FinAgentService and writing reports.

Usage:
    uv run python -m fin_agent.evaluation.runner --config configs/v1_baseline.yaml --smoke
    uv run python -m fin_agent.evaluation.runner --config configs/v1_baseline.yaml
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fin_agent.agent.service import FinAgentService
from fin_agent.config import get_settings
from fin_agent.evaluation.judge import FaithfulnessJudge, GeminiFaithfulnessJudge
from fin_agent.evaluation.metrics import (
    EvalCaseResult,
    aggregate_metrics,
    evaluate_case,
    percentile,
)
from fin_agent.evaluation.report import save_report
from fin_agent.evaluation.schema import GoldenItem, compute_file_sha256, load_golden_set
from fin_agent.llm.gemini import GeminiClient

logger = logging.getLogger(__name__)


def run_evaluation(
    *,
    service: FinAgentService,
    items: list[GoldenItem],
    judge: FaithfulnessJudge | None = None,
) -> tuple[list[EvalCaseResult], dict]:
    """Execute `service.ask` across `items` and compute aggregated metrics."""
    results: list[EvalCaseResult] = []
    for idx, item in enumerate(items, start=1):
        logger.info("[%d/%d] Evaluating %s (%s)", idx, len(items), item.id, item.category)
        response = service.ask(item.question)

        faith_score: float | None = None
        if (
            judge is not None
            and item.category in ("narrative_rag", "hybrid_calc")
            and not response.refused
        ):
            evidence_parts: list[str] = []
            if response.sql_executed:
                sql_block = f"SQL: {response.sql_executed}"
                if response.sql_result is not None:
                    sql_block += (
                        f"\nSQL Result (columns={response.sql_result.get('columns')}, "
                        f"rows={response.sql_result.get('rows')})"
                    )
                evidence_parts.append(sql_block)
            if response.retrieved_contexts:
                evidence_parts.extend(response.retrieved_contexts)
            else:
                evidence_parts.extend(
                    f"[{c.source_type}:{c.ref_id}] {c.excerpt}" for c in response.citations
                )
            faith_score = judge.score_faithfulness(
                question=item.question,
                answer=response.answer,
                evidence="\n\n".join(evidence_parts),
            )

        results.append(evaluate_case(item, response, faithfulness=faith_score))

    return results, aggregate_metrics(results)


def run_warm_cache_benchmark(
    *,
    service: FinAgentService,
    paraphrases_path: Path,
    cold_cases: list[EvalCaseResult],
) -> dict[str, Any]:
    """Run paraphrased queries against an already-warmed service to measure Semantic Cache."""
    cold_by_id = {c.item_id: c for c in cold_cases}
    raw_lines = [
        line.strip()
        for line in paraphrases_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    items = [json.loads(line) for line in raw_lines]

    records: list[dict[str, Any]] = []
    hit_latencies: list[float] = []
    cold_tokens_total = 0
    warm_tokens_total = 0
    false_hits = 0

    for idx, item in enumerate(items, start=1):
        logger.info(
            "[Warm Cache %d/%d] %s -> %s",
            idx,
            len(items),
            item["id"],
            item.get("source_id"),
        )
        resp = service.ask(item["question"])
        source_case = cold_by_id.get(str(item.get("source_id", "")))
        cold_tokens = source_case.total_tokens if source_case is not None else 0
        cold_tokens_total += cold_tokens
        warm_tokens_total += resp.total_tokens

        scope_key = None
        for sp in resp.spans:
            if sp.name == "cache":
                scope_key = sp.metadata.get("scope_key")
                break

        is_false_hit = False
        if resp.cache_hit:
            hit_latencies.append(resp.total_latency_ms)
            if source_case is not None and resp.answer.strip() != source_case.answer.strip():
                is_false_hit = True
                false_hits += 1

        records.append(
            {
                "id": item["id"],
                "source_id": item.get("source_id"),
                "question": item["question"],
                "expected_scope_key": item.get("expected_scope_key"),
                "actual_scope_key": scope_key,
                "cache_hit": resp.cache_hit,
                "false_hit": is_false_hit,
                "latency_ms": resp.total_latency_ms,
                "warm_tokens": resp.total_tokens,
                "cold_tokens": cold_tokens,
            }
        )

    total = len(records)
    hits = sum(1 for r in records if r["cache_hit"])
    tokens_saved = max(0, cold_tokens_total - warm_tokens_total)
    return {
        "total": total,
        "hits": hits,
        "cache_hit_rate": round(hits / total, 4) if total else 0.0,
        "cache_hit_latency_mean_ms": (
            round(sum(hit_latencies) / len(hit_latencies), 2) if hit_latencies else None
        ),
        "cache_hit_latency_p50_ms": (
            round(percentile(hit_latencies, 50), 2) if hit_latencies else None
        ),
        "cache_hit_latency_p95_ms": (
            round(percentile(hit_latencies, 95), 2) if hit_latencies else None
        ),
        "cold_tokens_total": cold_tokens_total,
        "warm_tokens_total": warm_tokens_total,
        "tokens_saved": tokens_saved,
        "tokens_saved_pct": (
            round(tokens_saved / cold_tokens_total, 4) if cold_tokens_total > 0 else 0.0
        ),
        "false_hits": false_hits,
        "cases": records,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run FinAgent evaluation suite.")
    parser.add_argument(
        "--config",
        required=True,
        help="Path to YAML config (e.g. configs/v1_baseline.yaml).",
    )
    parser.add_argument(
        "--golden",
        default="eval/golden_set.jsonl",
        help="Path to golden set JSONL (default: eval/golden_set.jsonl).",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Run only items with smoke=true.",
    )
    parser.add_argument(
        "--prev",
        default=None,
        help="Optional previous report JSON path for delta comparison.",
    )
    parser.add_argument(
        "--no-judge",
        action="store_true",
        help="Skip LLM faithfulness judge.",
    )
    parser.add_argument(
        "--paraphrases",
        default=None,
        help="Optional JSONL path (e.g. eval/cache_paraphrases.jsonl) for Warm Cache benchmark.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    golden_path = Path(args.golden)
    items = load_golden_set(golden_path, allow_todo=False)
    if args.smoke:
        items = [i for i in items if i.smoke]
    golden_sha = compute_file_sha256(golden_path)

    service = FinAgentService.from_config(args.config, settings=settings)
    judge: FaithfulnessJudge | None = None
    if not args.no_judge and settings.gemini_api_key:
        fallback_judge_llm = GeminiClient(
            model=settings.judge_model,
            api_key=settings.gemini_api_key,
        )
        judge = GeminiFaithfulnessJudge(
            api_key=settings.gemini_api_key,
            decision_model=settings.decision_model,
            fallback_llm=fallback_judge_llm,
        )

    warm_cache: dict[str, Any] | None = None
    try:
        cases, metrics = run_evaluation(service=service, items=items, judge=judge)
        if args.paraphrases:
            warm_cache = run_warm_cache_benchmark(
                service=service,
                paraphrases_path=Path(args.paraphrases),
                cold_cases=cases,
            )
    finally:
        service.close()

    version = str(service.config.get("version", Path(args.config).stem))
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    suffix = "_smoke" if args.smoke else ""
    run_id = f"{version}{suffix}_{stamp}"

    json_path, md_path = save_report(
        output_dir=Path("eval/reports"),
        run_id=run_id,
        version=version,
        config_path=args.config,
        config=service.config,
        golden_sha256=golden_sha,
        smoke=args.smoke,
        metrics=metrics,
        cases=cases,
        prev_report_path=Path(args.prev) if args.prev else None,
        warm_cache=warm_cache,
    )
    logger.info("Saved evaluation reports: %s and %s", json_path, md_path)


if __name__ == "__main__":
    main()
