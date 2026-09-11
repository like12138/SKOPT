"""Post-hoc metrics; none of these summaries are exposed to proposal prompts."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

from .llm import LLMCallLedger
from .evaluation import CandidateAttempt, TrainEvaluator


def search_stage(used, total):
    if total <= 0 or not 0 <= used <= total:
        raise ValueError("invalid evaluator-call accounting")
    return min(4, 4 * used // total + 1)


def stage_statistics(attempts: Iterable[CandidateAttempt], evaluator_call_limit: int) -> list[dict[str, Any]]:
    if evaluator_call_limit is None:
        return []
    rows = list(attempts)
    incumbent_counts: Counter[int] = Counter()
    best: float | None = None
    for row in rows:
        if row.train_objective is not None and (best is None or row.train_objective < best):
            best = row.train_objective
            incumbent_counts[search_stage(row.evaluator_call - 1, evaluator_call_limit)] += 1
    output = []
    for stage in range(1, 5):
        selected = [
            row for row in rows
            if search_stage(row.evaluator_call - 1, evaluator_call_limit) == stage
        ]
        target_scopes = Counter(
            str(row.target.get("scope", "unspecified"))
            for row in selected if row.target is not None
        )
        actions = Counter(
            str(row.target.get("action", "unspecified"))
            for row in selected if row.target is not None
        )
        count = len(selected)
        output.append({
            "stage": stage, "range": f"{(stage - 1) * 25}-{stage * 25}%",
            "submitted": count,
            "compile_success_rate": sum(row.compile_success for row in selected) / count if count else None,
            "runtime_success_rate": sum(row.runtime_success for row in selected) / count if count else None,
            "feasible_rate": sum(row.feasible for row in selected) / count if count else None,
            "new_incumbents": incumbent_counts[stage],
            "target_scope_counts": dict(sorted(target_scopes.items())),
            "action_counts": dict(sorted(actions.items())),
        })
    return output


def run_metrics(evaluator: TrainEvaluator, ledger: LLMCallLedger) -> dict[str, Any]:
    base = evaluator.summary()
    llm = ledger.summary()
    valid = int(base["valid_algorithms"])
    total = llm["total_tokens"]
    base.update({
        "llm": llm,
        "tokens_per_valid_algorithm": (int(total) / valid) if total is not None and valid else None,
        "anytime_curve": evaluator.anytime_curve(),
        "stage_statistics": stage_statistics(evaluator.attempts, evaluator.evaluator_call_limit),
    })
    return base
