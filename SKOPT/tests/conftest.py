import copy
import json
from pathlib import Path
import sys

# Allow pytest invocation from outside the repository too.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pytest


@pytest.fixture
def dataset(tmp_path):
    path = tmp_path / "train.json"
    path.write_text(json.dumps({"instances": [{"name": "matrix", "distance_matrix":
        [[0, 2, 7], [2, 0, 3], [7, 3, 0]], "demands": [0, 1, 1], "capacity": 2,
        "reference_cost": None}]}), encoding="utf-8")
    return path


@pytest.fixture
def patch():
    return {"root_skill_id": "framework.solve", "remove_skill_ids": [], "upsert_skills": [
        {"id": "operator.construct", "kind": "operator", "role": "construction", "symbol": "construct",
         "summary": "singleton routes", "interface": "demands -> routes", "parameters": {"stride": 1},
         "dependencies": [], "source": "def construct(demands):\n    stride = 1\n    return [[0, i, 0] for i in range(1, len(demands), stride)]\n"},
        {"id": "framework.solve", "kind": "framework", "role": "solver", "symbol": "solve_cvrp",
         "summary": "construct routes", "interface": "solver", "parameters": {},
         "dependencies": ["operator.construct"],
         "source": "def solve_cvrp(distance_matrix, demands, capacity):\n    return construct(demands)\n"}]}


@pytest.fixture
def make_patch(patch):
    def make(runtime="plain"):
        result = copy.deepcopy(patch)
        if runtime == "anytime":
            result["upsert_skills"][1]["source"] = (
                "def solve_cvrp(distance_matrix, demands, capacity, incumbent):\n"
                "    routes = construct(demands)\n    incumbent.solution = routes\n    return routes\n")
        return result
    return make


@pytest.fixture
def initial_proposal():
    return dict(base_algorithm_id=None, scope="new_skill", target_ids=[], action="create", source=None)
