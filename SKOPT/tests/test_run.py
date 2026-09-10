import copy
import json
from pathlib import Path
import subprocess
import sys
import pytest

from SKOPT.config import ROOT, load_config
from SKOPT.__main__ import main
from SKOPT.task.CVRP.run import run_experiment
from SKOPT.tools.llm import ScriptedLLMBackend, OpenAICompatibleBackend
from SKOPT.tools.results import create_directory, read_checkpoint


def config(dataset, **values):
    return load_config(data_path=dataset, evaluator_calls=1, population_size=1, llm_model="fixture", **values)


@pytest.mark.parametrize("method", ["SKOPT0", "SKOPT1", "SKOPT2"])
@pytest.mark.parametrize("runtime", ["plain", "anytime"])
def test_end_to_end_method_and_runtime(dataset, tmp_path, make_patch, initial_proposal, method, runtime):
    cfg = config(dataset, method=method, runtime=runtime)
    patch = make_patch(runtime)
    responses = [patch] if method == "SKOPT0" else [initial_proposal, patch]
    output = run_experiment(cfg, ScriptedLLMBackend(responses), results_root=tmp_path / "results", verbose=False)
    relative = output.relative_to(tmp_path / "results")
    assert relative.parts[:4] == ("CVRP", runtime, method, "fixture")
    assert len(relative.parts) == 5 and not any(x.startswith("eval_") for x in relative.parts)
    report = json.loads((output / "run.json").read_text())
    assert report["status"] == "complete"
    assert report["metrics"]["best_train_objective"] == 18
    assert report["metrics"]["llm"]["total_tokens"] is None
    assert (output / "best.py").exists()
    assert len(list((output / "candidates").glob("*.py"))) == 1
    # Completed resume invokes neither LLM nor evaluation again.
    run_experiment(cfg, ScriptedLLMBackend([]), resume=output, verbose=False)
    assert len(read_checkpoint(output)["attempts"]) == 1


def test_resume_reuses_validated_proposal(dataset, tmp_path, patch, initial_proposal):
    cfg = config(dataset)
    with pytest.raises(RuntimeError, match="exhausted"):
        run_experiment(cfg, ScriptedLLMBackend([initial_proposal]), results_root=tmp_path, verbose=False)
    output = next(tmp_path.glob("CVRP/plain/SKOPT1/fixture/*"))
    payload = read_checkpoint(output)
    assert len(payload["llm_calls"]) == 1 and not payload["attempts"]
    run_experiment(cfg, ScriptedLLMBackend([patch]), resume=output, verbose=False)
    restored = read_checkpoint(output)
    assert [x.phase for x in restored["llm_calls"]] == ["target_proposal", "implementation"]
    assert len(restored["attempts"]) == 1
    assert restored["request_namespace"] == payload["request_namespace"]


def test_resume_rejects_changed_data_and_runtime(dataset, tmp_path, patch):
    cfg = config(dataset, method="SKOPT0")
    output = run_experiment(cfg, ScriptedLLMBackend([patch]), results_root=tmp_path, verbose=False)
    changed = dict(cfg, runtime="anytime", solver_timeout_seconds=20)
    with pytest.raises(ValueError, match="Cannot resume"):
        run_experiment(changed, ScriptedLLMBackend([]), resume=output)
    dataset.write_text(dataset.read_text() + "\n")
    with pytest.raises(ValueError, match="Cannot resume"):
        run_experiment(cfg, ScriptedLLMBackend([]), resume=output)


def test_resume_after_completed_candidate_keeps_selection_state(dataset, tmp_path, patch):
    cfg = load_config(data_path=dataset, evaluator_calls=2, population_size=1, method="SKOPT0", llm_model="fixture")
    with pytest.raises(RuntimeError, match="exhausted"):
        run_experiment(cfg, ScriptedLLMBackend([patch]), results_root=tmp_path, verbose=False)
    output = next(tmp_path.glob("CVRP/plain/SKOPT0/fixture/*"))
    payload = read_checkpoint(output)
    assert len(payload["attempts"]) == 1
    assert payload["search"]["pending"]["proposal"].target_ids == ("framework.solve@1",)
    run_experiment(cfg, ScriptedLLMBackend([patch]), resume=output, verbose=False)
    payload = read_checkpoint(output)
    assert [a.candidate_id for a in payload["attempts"]] == ["SKOPT0.algorithm.1", "SKOPT0.algorithm.2"]
    assert payload["search"]["schedule_cursor"] == 1


def test_unique_auto_directories_and_model_path_sanitization(dataset, tmp_path):
    cfg = config(dataset)
    cfg["llm_model"] = "provider/model"
    first = create_directory(cfg, tmp_path)
    second = create_directory(cfg, tmp_path)
    assert first != second
    assert first.parent.name == "provider_model"


def test_task_script_works_outside_repository(tmp_path):
    completed = subprocess.run([sys.executable, str(ROOT / "task/CVRP/run.py"), "--validate"],
                                cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert completed.returncode == 0, completed.stderr
    assert "synthetic-42-50-0" in completed.stdout


def test_llm_request_and_provider_usage(monkeypatch):
    captured = {}
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self):
            return json.dumps(dict(id="provider-id", choices=[{"message": {"content": "{}"}}],
                                   usage=dict(prompt_tokens=10, completion_tokens=3, total_tokens=13))).encode()
    def fake_open(request, timeout):
        captured.update(body=json.loads(request.data), timeout=timeout, url=request.full_url)
        return Response()
    monkeypatch.setattr("SKOPT.tools.llm.urlopen", fake_open)
    backend = OpenAICompatibleBackend(endpoint="https://example.invalid/v1", api_key="test-key", model="model", timeout=12)
    response = backend.complete("prompt")
    assert response.usage.total_tokens == 13 and response.response_id == "provider-id"
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert captured["body"]["temperature"] == 0
    assert captured["timeout"] == 12
    assert captured["url"].endswith("/v1/chat/completions")


def test_independent_imports():
    import ast
    forbidden = ("skill_agent", "BEAM", "cvrp_lab", "llm4ad", "api_general")
    for path in ROOT.rglob("*.py"):
        if "tests" in path.parts or "results" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [x.name for x in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not any(name.split(".")[0] in forbidden for name in names), path


def test_custom_config_resolves_data_relative_to_file(dataset, tmp_path):
    path = tmp_path / "custom.json"
    path.write_text(json.dumps(dict(data_path=dataset.name, method="SKOPT2", runtime="anytime",
                                    solver_timeout_seconds=7, seed=123)))
    cfg = load_config(path)
    assert cfg["data_path"] == str(dataset.resolve())
    assert cfg["method"] == "SKOPT2" and cfg["solver_timeout_seconds"] == 7
    assert cfg["seed"] == 123


def test_resume_reuses_implementation_and_materialized_graph(dataset, tmp_path, patch, initial_proposal, monkeypatch):
    import importlib
    module = importlib.import_module("SKOPT.task.CVRP.run")
    real_evaluate = module.evaluate
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt()
    monkeypatch.setattr(module, "evaluate", interrupted)
    cfg = config(dataset)
    with pytest.raises(KeyboardInterrupt):
        run_experiment(cfg, ScriptedLLMBackend([initial_proposal, patch]), results_root=tmp_path, verbose=False)
    output = next(tmp_path.glob("CVRP/plain/SKOPT1/fixture/*"))
    payload = read_checkpoint(output)
    assert len(payload["llm_calls"]) == 2
    assert payload["search"]["pending"]["artifact"].root_skill_id == "framework.solve@1"
    monkeypatch.setattr(module, "evaluate", real_evaluate)
    run_experiment(cfg, ScriptedLLMBackend([]), resume=output, verbose=False)
    restored = read_checkpoint(output)
    assert len(restored["llm_calls"]) == 2
    assert restored["search"]["population"][0].artifact.root_skill_id == "framework.solve@1"
    assert json.loads((output / "run.json").read_text())["status"] == "complete"
