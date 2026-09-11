"""Automatic result directories and durable per-run state."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import pickle
import re
import sys
import numpy as np

from ..config import ROOT
from .metrics import run_metrics

SCHEMA = "skopt-checkpoint-v2"


def create_directory(config, results_root=None):
    base = Path(results_root) if results_root is not None else ROOT / "results"
    model = re.sub(r"[^A-Za-z0-9_.-]+", "_", config["llm_model"] or "offline").strip(".") or "model"
    base = base / config["task"] / config["runtime"] / config["method"] / model
    stamp = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d_%H%M%S_%f")
    for index in range(1000):
        directory = base / (stamp if index == 0 else f"{stamp}_{index}")
        try:
            directory.mkdir(parents=True, exist_ok=False)
            return directory.resolve()
        except FileExistsError:
            continue
    raise RuntimeError("Could not allocate a unique result directory")


def input_identity(config):
    prompt_files = list((ROOT / "prompt").rglob("*.txt")) + list((ROOT / "task" / config["task"] / "prompt").rglob("*.txt"))
    prompt_hash = hashlib.sha256()
    for path in sorted(prompt_files):
        prompt_hash.update(path.relative_to(ROOT).as_posix().encode())
        prompt_hash.update(path.read_bytes())
    return dict(config=config, data_sha256=hashlib.sha256(Path(config["data_path"]).read_bytes()).hexdigest(),
                prompts_sha256=prompt_hash.hexdigest())


def read_checkpoint(directory):
    with (Path(directory) / "checkpoint.pkl").open("rb") as handle:
        payload = pickle.load(handle)
    if payload.get("schema_version") != SCHEMA:
        raise ValueError("Unsupported checkpoint schema; old method checkpoints cannot be resumed")
    return payload


def _write_json(path, value):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def save(directory, config, identity, search, *, status, error=None):
    directory = Path(directory)
    ledger, evaluator = search.ledger, search.evaluator
    budget = search.budget.snapshot()
    payload = dict(budget=budget, schema_version=SCHEMA, identity=identity, search=search.state(),
                   attempts=evaluator.attempts, llm_calls=ledger.calls,
                   request_namespace=ledger.request_namespace)
    temporary = directory / "checkpoint.pkl.tmp"
    with temporary.open("wb") as handle:
        pickle.dump(payload, handle, protocol=pickle.HIGHEST_PROTOCOL)
    temporary.replace(directory / "checkpoint.pkl")
    candidates = directory / "candidates"
    candidates.mkdir(exist_ok=True)
    attempts = []
    for attempt in evaluator.attempts:
        relative = f"candidates/{attempt.evaluator_call:04d}-{attempt.candidate_id}.py"
        path = directory / relative
        if not path.exists():
            path.write_text(attempt.source, encoding="utf-8")
        row = attempt.to_dict(include_routes=config["record_level"] == "detail")
        row.pop("source")
        row["source_file"] = relative
        attempts.append(row)
    valid = [a for a in evaluator.attempts if a.valid_algorithm]
    if valid:
        best = min(valid, key=lambda a: a.train_objective)
        (directory / "best.py").write_text(best.source, encoding="utf-8")
    _write_json(directory / "run.json", dict(
        schema_version=SCHEMA, run_id=directory.name, config=config, identity=identity,
        status=status, error=error, budget=budget,
        stop_reason=("token_usage_unavailable" if "token_usage_unavailable" in budget["stop_reasons"]
                     else "budget_exhausted" if budget["stop_reasons"] else None), execution_environment=dict(python=sys.version, numpy=np.__version__,
        entry_point=evaluator.entry_point, argument_names=evaluator.argument_names,
        runtime=config["runtime"], seed=config["seed"]), metrics=run_metrics(evaluator, ledger),
        attempts=attempts, llm_calls=ledger.to_dict(), proposal_rejections=search.proposal_rejections,
        population=[dict(algorithm_id=x.algorithm_id, root_skill_id=x.artifact.root_skill_id,
                        skill_ids=x.artifact.skill_ids, train_objective=x.attempt.train_objective)
                    for x in search.population]))
