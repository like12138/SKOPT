import copy
import pytest
from SKOPT.skill_graph import GeneratedSkillLibrary

ARGS = ("distance_matrix", "demands", "capacity")


def library():
    return GeneratedSkillLibrary("solve_cvrp", ARGS)


def apply(lib, patch, method="SKOPT1", base=None):
    return lib.apply_patch(lib.materialize_model_patch(patch), base=base, algorithm_id="test", method=method)


def test_versions_and_unchanged_references(patch):
    lib = library()
    first = apply(lib, patch)
    second = apply(lib, patch, base=first)
    assert first.root_skill_id == "framework.solve@1"
    assert second.root_skill_id == "framework.solve@2"
    assert lib.require(second.root_skill_id).dependencies == ("operator.construct@2",)
    assert lib.require(first.root_skill_id).dependencies == ("operator.construct@1",)
    assert lib.compile(first).index("def construct") < lib.compile(first).index("def solve_cvrp")
    # A partial patch can reference the original unchanged operator.
    partial = copy.deepcopy(patch)
    partial["upsert_skills"] = [partial["upsert_skills"][1]]
    partial["upsert_skills"][0]["dependencies"] = ["operator.construct@1"]
    third = apply(lib, partial, base=second)
    assert lib.require(third.root_skill_id).dependencies == ("operator.construct@1",)


@pytest.mark.parametrize("method", ["SKOPT0", "SKOPT1"])
def test_fixed_graph_rejects_cross_operator_edge_even_at_shortest_depth_one(patch, method):
    helper = copy.deepcopy(patch["upsert_skills"][0])
    helper.update(id="operator.helper", symbol="helper", source="def helper():\n    return 1\n")
    patch["upsert_skills"].append(helper)
    patch["upsert_skills"][0]["dependencies"] = ["operator.helper"]
    patch["upsert_skills"][1]["dependencies"].append("operator.helper")
    lib = library()
    with pytest.raises(ValueError, match="empty dependencies"):
        apply(lib, patch, method)
    assert lib._skills == {}
    assert apply(lib, patch, "SKOPT2").skill_ids


def test_dag_subskills_and_cycle_rejection(patch):
    node = copy.deepcopy(patch["upsert_skills"][0])
    node.update(id="subskill.helper", kind="subskill", symbol="helper", source="def helper():\n    return 1\n")
    patch["upsert_skills"].append(node)
    patch["upsert_skills"][0]["dependencies"] = ["subskill.helper"]
    lib = library()
    graph = apply(lib, patch, "SKOPT2")
    assert max(x["depth"] for x in lib.outline(graph)) == 2
    node["dependencies"] = ["framework.solve"]
    with pytest.raises(ValueError, match="DAG"):
        apply(library(), patch, "SKOPT2")


def test_imports_normalized_and_old_signature_rejected(patch):
    patch["upsert_skills"][0]["source"] = "import numpy as np\n" + patch["upsert_skills"][0]["source"]
    lib = library()
    assert "import" not in lib.compile(apply(lib, patch))
    patch["upsert_skills"][1]["source"] = "def solve_cvrp(coordinates, demand, capacity, incumbent):\n    return []\n"
    with pytest.raises(ValueError, match="Required signature"):
        apply(library(), patch)


def test_missing_dependency_and_duplicate_symbols_rejected(patch):
    invalid = copy.deepcopy(patch)
    invalid["upsert_skills"][1]["dependencies"] = ["missing@1"]
    with pytest.raises(ValueError, match="missing dependency"):
        apply(library(), invalid)
    duplicate = copy.deepcopy(patch["upsert_skills"][0])
    duplicate["id"] = "operator.duplicate"
    patch["upsert_skills"].append(duplicate)
    patch["upsert_skills"][1]["dependencies"].append("operator.duplicate")
    with pytest.raises(ValueError, match="unique function symbols"):
        apply(library(), patch)
