import json
import pytest
from SKOPT_v2.config import load
from SKOPT_v2.core.library import Library
from SKOPT_v2.core.harness import Harness
from SKOPT_v2.tasks.cvrp import CVRP


@pytest.fixture
def config(tmp_path):
    data = tmp_path / 'validation.json'
    row = {'name': 'tiny', 'distance_matrix': [[0, 1, 2], [1, 0, 1], [2, 1, 0]], 'demands': [0, 1, 1], 'capacity': 2}
    data.write_text(json.dumps({'instances': [row, {**row, 'name': 'tiny2'}]}), encoding='utf-8')
    c = load(overrides={'data': str(data), 'results': str(tmp_path / 'results'), 'runtime': 'plain', 'initial_algorithms': 1,
                        'evaluation_seconds': 2, 'evaluations': 2, 'wall_seconds': 60, 'tokens': 10000})
    return c


def root_spec(mode='plain', suffix=''):
    signature = 'solve_cvrp(distance_matrix, demands, capacity' + (', incumbent' if mode == 'anytime' else '') + ')'
    return {'name': 'solve_cvrp', 'signature': signature, 'description': 'Solve routes' + suffix,
            'code': 'def ' + signature + ':\n    def construct(demands):\n        pass\n    return construct(demands)\n',
            'children': [{'name': 'construct', 'signature': 'construct(demands)', 'description': 'Return singleton routes for customer demands'}]}


def leaf_spec(suffix='', invalid=False):
    order = 'reversed(range(1, len(demands)))' if suffix else 'range(1, len(demands))'
    body = '[]' if invalid else f'[[0, i, 0] for i in {order}]'
    return {'name': 'construct', 'signature': 'construct(demands)', 'description': 'Return singleton routes for customer demands' + suffix,
            'code': 'def construct(demands):\n    return ' + body, 'children': []}


def populate(config, suffix='', fitness=-6):
    library = Library(config)
    harness = Harness(library, CVRP())
    specs = [harness.normalize(root_spec(config['runtime'], suffix)), harness.normalize(leaf_spec(suffix))]
    tree = {'name': 'solve_cvrp', 'version': None, 'children': []}
    harness.bind(tree, specs, [], [])
    library.commit(specs, tree, fitness)
    return library, harness, specs, tree


def offline(path, responses):
    path.write_text(json.dumps([{'response': r, 'usage': {'prompt_tokens': 5, 'completion_tokens': 5, 'total_tokens': 10}} for r in responses]), encoding='utf-8')
    return path


def initial_pair(invalid=False, suffix=''):
    return [{'description': 'Singleton routes', 'code': 'def solve_cvrp(distance_matrix, demands, capacity):\n    return [[0, i, 0] for i in range(1, len(demands))]'},
            {'implementations': [root_spec(suffix=suffix), leaf_spec(suffix, invalid)]}]
