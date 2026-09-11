"""Assemble a CVRP experiment; supports both module and direct-script execution."""
from functools import partial
from pathlib import Path
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "SKOPT.task.CVRP"

from ...tools.budget import SoftBudget
from ...config import validate_config
from ...prompts import Prompts
from ...search import SKOPTSearch
from ...tools.evaluation import TrainEvaluator
from ...tools.llm import LLMCallLedger
from ...tools.results import create_directory, input_identity, read_checkpoint, save
from .data import load_instances
from .evaluation import evaluate
from .template import ENTRY_POINT, argument_names, task_contract


def run_experiment(config, backend, *, resume=None, results_root=None, verbose=True):
    started = time.monotonic()
    validate_config(config)
    identity = input_identity(config)
    instances = load_instances(config["data_path"])
    contract = task_contract(config["runtime"], config["solver_timeout_seconds"])
    prompts = Prompts(contract, ENTRY_POINT)
    evaluate_train = partial(evaluate, instances=instances, runtime=config["runtime"], seed=config["seed"],
                             timeout=config["solver_timeout_seconds"])
    evaluator = TrainEvaluator(evaluate_train, ENTRY_POINT, argument_names(config["runtime"]),
                               config["evaluator_calls"], verbose=verbose)
    payload = read_checkpoint(resume) if resume is not None else None
    if payload is not None and payload["identity"] != identity:
        raise ValueError("Cannot resume: configuration, dataset or prompt content has changed")
    output = Path(resume).resolve() if resume is not None else create_directory(config, results_root)
    ledger = LLMCallLedger(backend, method=config["method"], request_namespace=f"{config['method']}.{output.name}")
    elapsed_before = payload["budget"]["used"]["wall_time_seconds"] if payload else 0.0
    budget = SoftBudget(config, ledger, evaluator, elapsed_seconds=elapsed_before)
    budget.started = started
    search = SKOPTSearch(ledger, evaluator, prompts, method=config["method"],
                         population_size=config["population_size"], selection_num=config["selection_num"], seed=config["seed"], budget=budget)
    if payload is not None:
        evaluator.attempts = payload["attempts"]
        ledger.calls = payload["llm_calls"]
        ledger.request_namespace = payload["request_namespace"]
        search.restore(payload["search"])
    search.checkpoint = lambda: save(output, config, identity, search, status="running")
    print(f"Results: {output}", flush=True)
    try:
        search._save()
        search.run()
    except BaseException as exc:
        save(output, config, identity, search, status="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
             error=f"{type(exc).__name__}: {exc}")
        raise
    status = "stopped" if "token_usage_unavailable" in budget.stop_reasons else "complete"
    save(output, config, identity, search, status=status)
    print(f"Stopped: {', '.join(budget.stop_reasons)}; usage={budget.snapshot()['used']}", flush=True)
    return output


if __name__ == "__main__":
    from SKOPT.__main__ import main
    main()
