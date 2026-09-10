import json
import numpy as np
import pytest
from SKOPT.task.CVRP.data import load_instances
from SKOPT.task.CVRP.evaluation import validate_routes
from SKOPT.config import ROOT


def test_reads_real_beam_matrix_file():
    instances = load_instances(ROOT.parent / "BEAM/data/validation.json")
    assert len(instances) == 2
    assert all(x.distance_matrix.shape == (51, 51) for x in instances)
    assert all(x.reference_cost is None for x in instances)


def test_exact_matrix_cost_and_explicit_depot(dataset):
    instance = load_instances(dataset)[0]
    assert validate_routes(instance, [[0, 1, 2, 0]]) == 12
    assert validate_routes(instance, [[0, 1, 0], [0, 2, 0]]) == 18


@pytest.mark.parametrize("routes", [[[1, 2]], [[0, 1, 0, 2, 0]], [[0, 1, 1, 0]],
                                   [[0, 1, 0]], [[0, True, 2, 0]], [[0, 1.0, 2, 0]], [[0, 0]], None])
def test_invalid_routes_rejected(dataset, routes):
    with pytest.raises(ValueError):
        validate_routes(load_instances(dataset)[0], routes)


def test_capacity_and_data_validation(dataset):
    instance = load_instances(dataset)[0]
    instance.capacity = 1
    with pytest.raises(ValueError, match="capacity"):
        validate_routes(instance, [[0, 1, 2, 0]])
    raw = json.loads(dataset.read_text())
    raw["instances"][0]["distance_matrix"][0][1] = -1
    dataset.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="symmetric"):
        load_instances(dataset)


def test_reference_cost_optional_and_not_required_for_cost(dataset):
    raw = json.loads(dataset.read_text())
    row = raw["instances"][0]
    row["reference_cost"] = 6
    dataset.write_text(json.dumps(raw))
    instance = load_instances(dataset)[0]
    assert instance.reference_cost == 6
    assert validate_routes(instance, [[0, 1, 2, 0]]) == 12
    row.pop("reference_cost")
    dataset.write_text(json.dumps(raw))
    assert load_instances(dataset)[0].reference_cost is None
