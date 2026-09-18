import math
import random
from SKOPT_v2.core import credit
from SKOPT_v2.core.library import Library, edge_key
from SKOPT_v2.core.harness import Harness
from SKOPT_v2.core.sampling import references, Sampler, softmax
from SKOPT_v2.tasks.cvrp import CVRP
from .conftest import populate, leaf_spec


def test_std_and_virtual():
    info = credit.empty()
    credit.update(info, -10)
    assert credit.std(info) is None
    assert credit.exploitation(info, 7) == 7
    credit.update(info, -10)
    assert credit.std(info) == 0
    credit.update(info, -4)
    assert math.isclose(credit.std(info), math.sqrt(12))
    assert credit.virtual_values(info, 5, 3) == (-8, -8, 15)
    assert math.isclose(sum(softmax([-100000, -100001], 1)), 1)


def test_rank_selection_and_fallback(config):
    library, harness, specs, tree = populate(config)
    parents, record = references(library, 'construct', 'e1', random.Random(1))
    assert not parents and record['operation'] == 'fresh'
    assert references(library, 'construct', 'm1', random.Random(1))[0]
    second = harness.normalize(leaf_spec(' alternate'))
    import copy
    from SKOPT_v2.core.library import version_id
    new_tree = copy.deepcopy(tree)
    new_tree['children'][0]['version'] = version_id(second)
    library.commit([second], new_tree, -4)
    _, record = references(library, 'construct', 'e2', random.Random(2))
    assert len({p['version'] for p in record['parents']}) == 2
    first = record['parents'][0]
    assert math.isclose(first['probability'], (1 / first['rank']) / 1.5)


def test_edge_sampling_masks_conflicting_neighbors(config):
    config['sampling'] = 'edge'
    library = Library(config)
    harness = Harness(library, CVRP())
    names = ['a', 'b', 'c']
    children = [dict(name=n, signature=f'{n}(x)', description=n) for n in names]
    root = dict(name='solve_cvrp', signature='solve_cvrp(distance_matrix, demands, capacity)', description='root',
                code='def solve_cvrp(distance_matrix, demands, capacity):\n' + ''.join(f'    def {n}(x):\n        pass\n' for n in names) + '    return a(b(c(demands)))', children=children)
    specs = [harness.normalize(root)] + [harness.normalize(dict(**c, code=f'def {c["name"]}(x):\n    return x', children=[])) for c in children]
    tree = {'name': 'solve_cvrp', 'version': None, 'children': []}
    harness.bind(tree, specs, [], [])
    library.commit(specs, tree, -6)
    assert len(library.state['edges']) == 2
    for seed in range(20):
        sampler = Sampler(library, random.Random(seed))
        result = sampler.sample(chosen=tree['version'])
        choices = [e['selected'] for e in sampler.trace if e['kind'] == 'edge']
        assert len(choices) == 2
        mapping = {position: (left, right) for position, left, right in choices}
        assert mapping[0][1] == mapping[1][0]
        assert result['children'][1]['version'] == mapping[0][1]
