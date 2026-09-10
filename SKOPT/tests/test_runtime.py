import pytest
from SKOPT.task.CVRP.data import load_instances
from SKOPT.task.CVRP.evaluation import evaluate
from SKOPT.tools.code import validate_source, normalize_source


def run(dataset, body, runtime="anytime", timeout=2):
    signature = "distance_matrix, demands, capacity" + (", incumbent" if runtime == "anytime" else "")
    source = f"def solve_cvrp({signature}):\n" + "\n".join("    " + line for line in body.splitlines()) + "\n"
    validate_source(source, "solve_cvrp", signature.split(", "))
    return evaluate(source, load_instances(dataset), runtime=runtime, seed=42, timeout=timeout)[0]


def test_plain_return_only_without_timeout_or_incumbent(dataset):
    record = run(dataset, "time.sleep(0.1)\nreturn [[0, 1, 2, 0]]", runtime="plain", timeout=0.001)
    assert record.status == "ok" and record.cost == 12
    failure = run(dataset, "incumbent.solution = [[0, 1, 2, 0]]\nreturn []", runtime="plain")
    assert failure.status == "error"
    assert "NameError" in str(failure.errors)


def test_anytime_uses_better_return_or_published_snapshot(dataset):
    record = run(dataset, "incumbent.solution = [[0, 1, 2, 0]]\nreturn [[0, 1, 0], [0, 2, 0]]")
    assert record.status == "ok" and record.cost == 12
    record = run(dataset, "incumbent.solution = [[0, 1, 0], [0, 2, 0]]\nreturn [[0, 1, 2, 0]]")
    assert record.status == "ok" and record.cost == 12


def test_anytime_timeout_recovers_copied_snapshot(dataset):
    record = run(dataset, "routes = [[0, 1, 2, 0]]\nincumbent.solution = routes\nroutes[0].clear()\nwhile True:\n    pass")
    assert record.status == "truncated" and record.cost == 12
    assert record.routes == ((0, 1, 2, 0),)


def test_anytime_without_snapshot_times_out(dataset):
    record = run(dataset, "while True:\n    pass")
    assert record.status == "timeout" and not record.feasible


def test_anytime_uses_last_snapshot_not_historical_best(dataset):
    record = run(dataset, "incumbent.solution = [[0, 1, 2, 0]]\nincumbent.solution = []\nwhile True:\n    pass")
    assert record.status == "timeout" and not record.feasible


def test_worker_exception_is_failure_even_with_snapshot(dataset):
    record = run(dataset, "incumbent.solution = [[0, 1, 2, 0]]\nraise ValueError('failed')")
    assert record.status == "error" and not record.feasible


def test_solver_cannot_mutate_reference_inputs(dataset):
    record = run(dataset, "distance_matrix[:] = 0\ndemands[:] = 0\nreturn [[0, 1, 2, 0]]", runtime="plain")
    assert record.cost == 12


def test_signature_and_source_checks():
    with pytest.raises(ValueError, match="Required signature"):
        validate_source("def solve_cvrp(coordinates, demand, capacity):\n    return []", "solve_cvrp",
                        ("distance_matrix", "demands", "capacity"))
    normalized = normalize_source("def solve_cvrp(a):\n    import math\n    return math.sqrt(a)")
    assert "import" not in normalized
    with pytest.raises(ValueError, match="disallowed call"):
        validate_source("def solve_cvrp(a):\n    return open(a)", "solve_cvrp", ("a",))
