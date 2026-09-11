import json
import pytest
from SKOPT.config import load_config, validate_config
from SKOPT.prompts import Prompts
from SKOPT.search import SKOPTSearch
from SKOPT.task.CVRP.template import ENTRY_POINT, argument_names, task_contract
from SKOPT.task.CVRP.run import run_experiment
from SKOPT.tools.budget import SoftBudget, BudgetExhausted
from SKOPT.tools.evaluation import TrainEvaluator, CaseRecord
from SKOPT.tools.llm import LLMCallLedger, LLMResponse, TokenUsage
from SKOPT.tools.results import read_checkpoint


class Clock:
    value = 0
    def __call__(self):
        return self.value


class Backend:
    def __init__(self, responses, tokens=10, clock=None, seconds=0):
        self.responses = iter(responses)
        self.tokens, self.clock, self.seconds = tokens, clock, seconds
        self.calls = 0
    def complete(self, prompt, **kwargs):
        self.calls += 1
        raw = next(self.responses)
        if self.clock:
            self.clock.value += self.seconds
        return LLMResponse(json.dumps(raw), TokenUsage(None, None, self.tokens))


def make_search(responses, *, method="SKOPT1", tokens=10, seconds=0, eval_seconds=0, **limits):
    clock = Clock()
    backend = Backend(responses, tokens=tokens, clock=clock, seconds=seconds)
    ledger = LLMCallLedger(backend, method=method)
    def evaluate(source):
        clock.value += eval_seconds
        return (CaseRecord("fixture", 42, "ok", True, 12, eval_seconds),)
    evaluator = TrainEvaluator(evaluate, ENTRY_POINT, argument_names("plain"), limits.get("evaluator_calls"), verbose=False)
    budget = SoftBudget(limits, ledger, evaluator, clock=clock)
    search = SKOPTSearch(ledger, evaluator, Prompts(task_contract("plain"), ENTRY_POINT),
                         method=method, population_size=1, budget=budget)
    return search, backend, budget, clock


@pytest.mark.parametrize("phase,limit,calls", [("proposal_response", 5, 1), ("implementation_response", 15, 2)])
def test_token_stop_preserves_returned_response(initial_proposal, patch, phase, limit, calls):
    search, backend, budget, _ = make_search([initial_proposal, patch], total_tokens=limit, evaluator_calls=10)
    search.run()
    assert backend.calls == calls
    assert phase in search.pending
    assert search.evaluator.calls_used == 0
    assert budget.snapshot()["used"]["total_tokens"] == calls * 10
    assert budget.stop_reasons == ["total_tokens"]


def test_llm_wait_counts_and_can_exceed_time_limit(initial_proposal):
    search, backend, budget, _ = make_search([initial_proposal], wall_time_seconds=5, seconds=8, evaluator_calls=10)
    search.run()
    assert backend.calls == 1 and search.evaluator.calls_used == 0
    assert budget.snapshot()["used"]["wall_time_seconds"] == 8
    assert budget.stop_reasons == ["wall_time_seconds"]


def test_whole_candidate_finishes_before_time_stop(patch):
    search, backend, budget, _ = make_search([patch], method="SKOPT0", wall_time_seconds=5,
                                             seconds=1, eval_seconds=8, evaluator_calls=10)
    search.run()
    assert backend.calls == search.evaluator.calls_used == 1
    assert search.population[0].attempt.train_objective == 12
    assert budget.snapshot()["used"]["wall_time_seconds"] == 9


@pytest.mark.parametrize("limits,expected", [
    ({"wall_time_seconds": 50, "total_tokens": 100, "evaluator_calls": 1}, ["evaluator_calls"]),
    ({"wall_time_seconds": 1, "total_tokens": 100, "evaluator_calls": 10}, ["wall_time_seconds"]),
    ({"wall_time_seconds": 50, "total_tokens": 5, "evaluator_calls": 10}, ["total_tokens"]),
    ({"wall_time_seconds": 1, "total_tokens": 5, "evaluator_calls": 10}, ["wall_time_seconds", "total_tokens"]),
])
def test_limits_are_or_combined(patch, limits, expected):
    search, _, budget, _ = make_search([patch], method="SKOPT0", seconds=2, **limits)
    search.run()
    assert budget.stop_reasons == expected


def test_unknown_tokens_stop_only_when_token_limit_enabled(initial_proposal):
    search, backend, budget, _ = make_search([initial_proposal], tokens=None, total_tokens=100, evaluator_calls=10)
    search.run()
    assert budget.stop_reasons == ["token_usage_unavailable"]
    assert budget.snapshot()["used"]["total_tokens"] is None
    assert budget.snapshot()["unknown_usage_calls"] == 1


def test_resume_elapsed_excludes_offline_gap(patch):
    search, _, budget, clock = make_search([patch], method="SKOPT0", evaluator_calls=2)
    clock.value = 12
    saved = budget.snapshot()
    clock.value = 1000
    restored = SoftBudget({"wall_time_seconds": 20}, search.ledger, search.evaluator,
                           elapsed_seconds=saved["used"]["wall_time_seconds"], clock=clock)
    assert restored.snapshot()["used"]["wall_time_seconds"] == 12
    clock.value += 9
    with pytest.raises(BudgetExhausted):
        restored.check()
    assert restored.snapshot()["used"]["wall_time_seconds"] == 21


def test_result_and_checkpoint_preserve_exceeded_tokens(dataset, tmp_path, initial_proposal):
    cfg = load_config(data_path=dataset, total_tokens=5, llm_model="fixture")
    output = run_experiment(cfg, Backend([initial_proposal]), results_root=tmp_path, verbose=False)
    report = json.loads((output / "run.json").read_text())
    assert report["status"] == "complete" and report["stop_reason"] == "budget_exhausted"
    assert report["budget"]["used"]["total_tokens"] == 10
    assert report["budget"]["used"]["evaluator_calls"] == 0
    assert read_checkpoint(output)["search"]["pending"]["proposal_response"]
    backend = Backend([])
    run_experiment(cfg, backend, resume=output, verbose=False)
    assert backend.calls == 0
    assert read_checkpoint(output)["budget"]["used"]["total_tokens"] == 10


def test_no_evaluation_limit_has_no_fixed_quarter_statistics(dataset, tmp_path, patch):
    cfg = load_config(data_path=dataset, method="SKOPT0", total_tokens=5, llm_model="fixture")
    cfg["evaluator_calls"] = None
    output = run_experiment(cfg, Backend([patch]), results_root=tmp_path, verbose=False)
    report = json.loads((output / "run.json").read_text())
    assert report["metrics"]["stage_statistics"] == []
    assert report["budget"]["limits"]["evaluator_calls"] is None


@pytest.mark.parametrize("field,value", [("wall_time_seconds", -1), ("wall_time_seconds", float("inf")),
                                         ("total_tokens", 0), ("total_tokens", 1.5), ("evaluator_calls", -1)])
def test_invalid_limits_rejected(field, value):
    with pytest.raises(ValueError):
        load_config(**{field: value})


def test_all_limits_disabled_rejected():
    cfg = load_config()
    cfg.update(wall_time_seconds=None, total_tokens=None, evaluator_calls=None)
    with pytest.raises(ValueError, match="at least one"):
        validate_config(cfg)
