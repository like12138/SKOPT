import pytest
from SKOPT_v2.tasks.cvrp import CVRP
from SKOPT_v2.evaluation.evaluator import evaluate


def test_dataset_mean_and_equal_allowance(config):
    task = CVRP()
    result = evaluate('def solve_cvrp(distance_matrix, demands, capacity):\n return [[0,1,2,0]]', task, task.load(config['data']), config)
    assert result['feasible'] and result['fitness'] == -4
    assert len(result['cases']) == 2
    assert all(r['time_limit'] == 1 for r in result['cases'])


def test_anytime_keeps_best_feasible_before_timeout(config):
    config.update(runtime='anytime', evaluation_seconds=0.4)
    code = '''def solve_cvrp(distance_matrix, demands, capacity, incumbent):
    incumbent.solution = [[0, 1, 2, 0]]
    incumbent.solution = [[0, 1, 0], [0, 2, 0]]
    incumbent.solution = []
    while True:
        pass
'''
    task = CVRP()
    result = evaluate(code, task, task.load(config['data']), config)
    assert result['feasible'] and result['fitness'] == -4
    assert all(r['status'] == 'timeout' for r in result['cases'])


def test_plain_timeout_and_partial_failure(config):
    config['evaluation_seconds'] = 0.2
    task = CVRP()
    result = evaluate('def solve_cvrp(distance_matrix, demands, capacity):\n while True: pass', task, task.load(config['data']), config)
    assert not result['feasible'] and result['fitness'] is None
    assert len(result['cases']) == 2
    instance = task.load(config['data'])[0]
    for routes in ([[0, 1, 0]], [[0, True, 2, 0]], [[0, 1, 1, 2, 0]]):
        with pytest.raises(ValueError):
            task.validate(instance, routes)


def test_cache_ignores_comments_and_descriptions(config):
    from SKOPT_v2.evaluation.evaluator import cache_key
    first = 'def f(x):\n    "first description"\n    return x'
    second = 'def f(x):\n    "different description"\n    # comment\n    return x'
    assert cache_key(first, config, 'data') == cache_key(second, config, 'data')
