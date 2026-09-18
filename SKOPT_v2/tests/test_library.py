import copy
import pytest
from SKOPT_v2.core.library import version_id
from .conftest import populate, leaf_spec


def test_success_only_transaction_and_name_capacity(config):
    config['max_names'] = 1
    library, harness, specs, tree = populate(config)
    assert len(library.state['names']) == 2
    assert library.state['root']['n'] == 1
    before = copy.deepcopy(library.state)
    extra = dict(name='extra', signature='extra(x)', description='x', code='def extra(x):\n return x', children=[])
    with pytest.raises(ValueError, match='capacity'):
        library.commit([extra], tree, -5)
    assert library.state == before


def test_versions_and_per_algorithm_dedup(config):
    library, harness, specs, tree = populate(config)
    second = harness.normalize(leaf_spec(' another'))
    new_tree = copy.deepcopy(tree)
    new_tree['children'][0]['version'] = version_id(second)
    library.commit([second], new_tree, -4)
    assert library.state['root']['n'] == 2
    assert len(library.state['names']['construct']['versions']) == 2
    assert library.state['names']['construct']['evaluation_info']['average'] == -5


def test_cycle_rejected(config):
    library, harness, specs, tree = populate(config)
    circular = copy.deepcopy(specs[1])
    circular['children'] = [{'name': 'solve_cvrp', 'signature': specs[0]['signature'], 'description': 'root'}]
    with pytest.raises(ValueError, match='Cyclic'):
        library.validate_additions([circular])
