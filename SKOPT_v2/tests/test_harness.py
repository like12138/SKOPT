import copy
import pytest
from SKOPT_v2.core.harness import Harness
from SKOPT_v2.core.library import Library, version_id
from SKOPT_v2.tasks.cvrp import CVRP
from .conftest import populate, root_spec, leaf_spec


def test_nested_assembly_and_authoritative_child_metadata(config):
    library, harness, specs, tree = populate(config)
    raw = root_spec()
    raw['code'] = raw['code'].replace('construct(demands):', 'wrong(x):').replace('return construct(demands)', 'return wrong(demands)')
    normalized = harness.normalize(raw)
    assert 'def construct(demands)' in normalized['code']
    tree2 = {'name': 'solve_cvrp', 'version': None, 'children': []}
    harness.bind(tree2, [normalized], [], [])
    code = harness.assemble(tree2, [normalized])
    env = {}
    exec(code, env)
    assert env['solve_cvrp'](None, [0, 1, 1], 2) == [[0, 1, 0], [0, 2, 0]]


def test_closure_interface_and_depth_rejected(config):
    library, harness, specs, tree = populate(config)
    bad = leaf_spec()
    bad['code'] = 'def construct(demands):\n return capacity'
    with pytest.raises(ValueError, match='Undeclared'):
        harness.normalize(bad)
    wrong = leaf_spec()
    wrong['signature'] = 'construct(other)'
    with pytest.raises(ValueError):
        harness.normalize(wrong)
    target = {'name': 'solve_cvrp', 'signature': root_spec()['signature'], 'depth': 3}
    with pytest.raises(ValueError, match='depth'):
        harness.parse({'implementations': [root_spec()]}, [target])


def test_existing_best_binding_does_not_override_sample(config):
    library, harness, specs, tree = populate(config)
    second = harness.normalize(leaf_spec(' better'))
    tree2 = copy.deepcopy(tree)
    tree2['children'][0]['version'] = version_id(second)
    library.commit([second], tree2, -4)
    assert tree['children'][0]['version'] != tree2['children'][0]['version']
    preserved = copy.deepcopy(tree)
    harness.bind(preserved, [], [], [])
    assert preserved == tree
    fresh_root = {'name': 'solve_cvrp', 'version': None, 'children': []}
    trace = []
    harness.bind(fresh_root, [specs[0]], [], trace, existing_first=True)
    assert fresh_root['children'][0]['version'] == version_id(second)
    assert trace[0]['event'] == 'best_binding'


def test_helpers_preserved_with_closures_and_nested_helpers(config):
    library, harness, specs, tree = populate(config)
    raw = root_spec()
    raw['code'] = """def solve_cvrp(distance_matrix, demands, capacity):
    def route_load(route):
        def demand(x):
            return demands[x]
        return sum(demand(x) for x in route)
    def construct(demands):
        pass
    def route_cost(route):
        return sum(distance_matrix[a][b] for a, b in zip(route, route[1:]))
    def total_cost(routes):
        return sum(route_cost(r) for r in routes)
    def copy_routes(routes):
        return [r[:] for r in routes]
    def feasible(routes):
        return all(route_load(r) <= capacity for r in routes)
    routes = copy_routes(construct(demands))
    return routes if feasible(routes) and total_cost(routes) >= 0 else []
"""
    root = harness.normalize(raw)
    fresh = {'name': 'solve_cvrp', 'version': None, 'children': []}
    harness.bind(fresh, [root], [], [])
    code = harness.assemble(fresh, [root])
    env = {}
    exec(code, env)
    assert env['solve_cvrp']([[0, 1], [1, 0]], [0, 1], 1) == [[0, 1, 0]]
    assert len(root['children']) == 1
    assert 'def demand(x)' in code and 'def total_cost(routes)' in code


def test_leaf_helpers_at_max_depth_and_hidden_dependency(config):
    library, harness, specs, tree = populate(config)
    raw = leaf_spec()
    raw['code'] = 'def construct(demands):\n    def customers():\n        return range(1, len(demands))\n    return [[0, i, 0] for i in customers()]'
    harness.parse({'implementations': [raw]}, [{**raw, 'depth': config['max_depth']}])
    raw['code'] = raw['code'].replace('len(demands)', 'capacity')
    with pytest.raises(ValueError, match='Undeclared'):
        harness.normalize(raw)


@pytest.mark.parametrize('kind', ['duplicate', 'missing', 'hidden', 'too_many'])
def test_invalid_slots(config, kind):
    library, harness, specs, tree = populate(config)
    raw = root_spec()
    if kind == 'duplicate':
        raw['children'] *= 2
    elif kind == 'missing':
        raw['code'] = raw['code'].replace('    def construct(demands):\n        pass\n', '')
    elif kind == 'hidden':
        raw['code'] = raw['code'].replace('    return construct', '    def helper():\n        def hidden():\n            pass\n        return 0\n    return construct')
    else:
        raw['children'] = [dict(name=f'op{i}', signature=f'op{i}()', description='operator') for i in range(5)]
    with pytest.raises(ValueError):
        harness.normalize(raw)


def test_assembled_child_cannot_capture_shadowed_global(config):
    library, harness, specs, tree = populate(config)
    raw = root_spec()
    raw['code'] = raw['code'].replace('    return construct', '    np = 42\n    return construct')
    root = harness.normalize(raw)
    leaf = leaf_spec()
    leaf['code'] = 'def construct(demands):\n    def helper():\n        return np\n    return helper()'
    leaf = harness.normalize(leaf)
    fresh = {'name': 'solve_cvrp', 'version': None, 'children': []}
    harness.bind(fresh, [root, leaf], [], [])
    with pytest.raises(ValueError, match='Implicit closure'):
        harness.assemble(fresh, [root, leaf])


def test_four_slots_plus_helpers_and_publication(config):
    library, harness, specs, tree = populate(config)
    raw = dict(name='operator', signature='operator(incumbent)', description='Publish a solution', children=[])
    body = ['def operator(incumbent):']
    for i in range(4):
        raw['children'].append(dict(name=f'op{i}', signature=f'op{i}(x)', description='Transform x'))
        body.extend([f'    def op{i}(x):', '        pass', f'    def helper{i}(x):', '        return x[:]'])
    body.extend(['    def publish(routes):', '        incumbent.solution = routes', "        if hasattr(incumbent, 'submit'):", '            try:', '                incumbent.submit(routes)', '            except Exception:', '                pass', '    publish([])', '    return []'])
    raw['code'] = '\n'.join(body)
    result = harness.normalize(raw)
    assert len(result['children']) == 4
    assert 'incumbent.submit(routes)' in result['code']
