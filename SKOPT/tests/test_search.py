import copy
import pytest
from SKOPT.search import SKOPTSearch
from SKOPT.prompts import Prompts
from SKOPT.task.CVRP.template import ENTRY_POINT, argument_names, task_contract
from SKOPT.tools.evaluation import TrainEvaluator, CaseRecord
from SKOPT.tools.llm import LLMCallLedger, ScriptedLLMBackend
from SKOPT.target_proposal import TargetProposal, validate_target_proposal


def search(method, responses, calls=1):
    evaluator = TrainEvaluator(lambda source: (CaseRecord("stub", 42, "ok", True, 18, 0),),
                               ENTRY_POINT, argument_names("plain"), calls, verbose=False)
    ledger = LLMCallLedger(ScriptedLLMBackend(responses), method=method)
    return SKOPTSearch(ledger, evaluator, Prompts(task_contract("plain"), ENTRY_POINT),
                       method=method, population_size=1, selection_num=2)


@pytest.mark.parametrize("method", ["SKOPT0", "SKOPT1", "SKOPT2"])
def test_initialization_phases_and_ids(method, patch, initial_proposal):
    s = search(method, [patch] if method == "SKOPT0" else [initial_proposal, patch])
    s.run()
    assert [x.phase for x in s.ledger.calls] == (["implementation"] if method == "SKOPT0" else ["target_proposal", "implementation"])
    assert s.population[0].algorithm_id == f"{method}.algorithm.1"
    assert s.evaluator.calls_used == 1


def test_fixed_schedule_order(patch):
    s = search("SKOPT0", [patch] * 5, calls=5)
    s.run()
    targets = [a.target for a in s.evaluator.attempts[1:]]
    assert [x["action"] for x in targets] == ["edit_code", "edit_code", "edit_parameter", "edit_parameter"]
    assert [x["target_ids"][0].split("@")[0] for x in targets] == ["framework.solve", "operator.construct"] * 2
    assert all(c.phase == "implementation" for c in s.ledger.calls)


@pytest.mark.parametrize("method", ["SKOPT1", "SKOPT2"])
def test_operation_cycle_and_parameter_target(method, patch, initial_proposal):
    base = f"{method}.algorithm.1"
    edit = dict(base_algorithm_id=base, scope="node", target_ids=["operator.construct@1"], action="edit_code", source=None)
    parameter = dict(edit, action="edit_parameter")
    responses = [initial_proposal, patch] + [edit, patch] * 3 + [parameter, patch]
    s = search(method, responses, calls=5)
    s.run()
    assert [a.proposal_operator for a in s.evaluator.attempts] == ["i1", "e1", "e2", "m1", "m2"]
    assert all("search_stage" not in c.prompt and "25%" not in c.prompt for c in s.ledger.calls)


def test_invalid_proposals_do_not_consume_budget(patch, initial_proposal):
    s = search("SKOPT1", [dict(initial_proposal, target_ids=["bad"]), initial_proposal, patch])
    s.run()
    assert s.evaluator.calls_used == 1
    assert len(s.ledger.calls) == 3
    assert len(s.proposal_rejections) == 1


def test_generation_failures_consume_budget_and_stop_repetition():
    s = search("SKOPT0", ["invalid", "invalid"], calls=3)
    with pytest.raises(RuntimeError, match="same invalid response twice"):
        s.run()
    assert s.evaluator.calls_used == 2
    assert all(x.failure_reason.startswith("generation_failure") for x in s.evaluator.attempts)


def test_invalid_proposal_stall_protection():
    s = search("SKOPT1", ["bad"] * 20)
    with pytest.raises(RuntimeError, match="Too many invalid target"):
        s.run()
    assert s.evaluator.calls_used == 0


def test_parameter_mode_requires_parameter_owner(patch):
    s = search("SKOPT0", [patch])
    s.run()
    base = s.population[0]
    selected = [dict(algorithm_id=base.algorithm_id, graph_outline=s.library.outline(base.artifact))]
    proposal = TargetProposal(base.algorithm_id, "root", (base.artifact.root_skill_id,), "edit_parameter", None)
    with pytest.raises(ValueError, match="parameter-owning"):
        validate_target_proposal(proposal, selected, method="SKOPT1", mode="m2")


def test_runtime_failure_artifact_remains_available(patch):
    s = search("SKOPT0", [patch])
    s.evaluator.evaluate = lambda src: (CaseRecord("stub", 42, "error", False, None, 0),)
    s.run()
    assert len(s.population) == 1
    assert not s.population[0].attempt.valid_algorithm
    assert s._select() == s.population[0]


def test_template_substitution_preserves_source_braces(patch):
    s = search("SKOPT0", [])
    proposal = TargetProposal(None, "new_skill", (), "create", None)
    code = 'def helper():\n    return {"$variable": "{unchanged}"}'
    prompt = s.prompts.implementation("SKOPT0", proposal, [{"id": "x", "kind": "operator", "source": code}], [])
    assert "$variable" in prompt and "{unchanged}" in prompt
    assert "$task_contract" not in prompt
