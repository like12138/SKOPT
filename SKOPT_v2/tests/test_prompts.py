import pytest
from SKOPT_v2.tools import prompts
from SKOPT_v2.tasks.cvrp import CVRP
from SKOPT_v2.core.harness import Harness
from SKOPT_v2.core.library import Library


def implementation_context(*operations):
    targets, references = [], []
    for index, operation in enumerate(operations):
        name = f'component_{index}'
        targets.append({'name': name, 'signature': f'{name}(x)', 'description': 'Return a result', 'depth': 2, 'ancestors': []})
        parents = [{'name': name, 'code': f'def {name}(x): return x + {i}'} for i in range(prompts.OPERATORS[operation])]
        references.append({'name': name, 'operation': operation, 'references': parents})
    return dict(phase='implement', targets=targets, reference_sets=references,
                allow_new_children=len(operations) == 1, max_depth=3, max_children=4,
                remaining_names=20, library=[], error='')


@pytest.mark.parametrize('operation', ['e1', 'e2', 'm1', 'm2', 'fresh'])
def test_only_selected_operator_is_loaded(config, monkeypatch, operation):
    loaded = []
    original = prompts.source
    def read(name):
        loaded.append(name)
        return original(name)
    monkeypatch.setattr(prompts, 'source', read)
    built = prompts.request('implement', implementation_context(operation), CVRP(), config, 2)
    assert [name for name in loaded if name.startswith('operators/')] == [f'operators/{operation}.txt']
    assert f'Evolution operator: {operation}\n' in built['prompt']
    for other in set(prompts.OPERATORS) - {operation}:
        assert f'Evolution operator: {other}\n' not in built['prompt']
    assert 'Initialization operator:' not in built['prompt']
    assert built['prompt_metadata']['operators'] == [{'name': 'component_0', 'operation': operation, 'template': f'operators/{operation}.txt'}]
    assert built['prompt'].count('Execution environment\n') == 1


@pytest.mark.parametrize('phase, template', [('initialize', 'operators/initialize.txt'), ('split', 'common/splitter.txt')])
def test_initialization_and_split_have_distinct_protocols(config, phase, template):
    built = prompts.request(phase, {'phase': phase, 'library': []}, CVRP(), config, 2)
    manifest = built['prompt_metadata']['templates']
    assert template in manifest
    assert 'common/implementer.txt' not in manifest
    assert not any(name in manifest for name in [f'operators/{op}.txt' for op in prompts.OPERATORS])
    assert '"description"' in built['prompt'] and '"code"' in built['prompt']
    if phase == 'initialize':
        assert 'Initialization operator: initialize' in built['prompt']
        assert 'Decomposition task' not in built['prompt']
    else:
        assert 'Decomposition task' in built['prompt']
        assert 'Initialization operator:' not in built['prompt']


def test_batch_keeps_target_specific_operations_and_one_shared_protocol(config):
    built = prompts.request('implement', implementation_context('e1', 'm2', 'e1'), CVRP(), config, 2)
    meta = built['prompt_metadata']
    assert [r['operation'] for r in meta['operators']] == ['e1', 'm2', 'e1']
    assert meta['templates'].count('operators/e1.txt') == 1
    assert 'operators/e2.txt' not in meta['templates']
    assert built['prompt'].count('Skill implementation protocol\n') == 1
    assert built['prompt'].count('Evolution operator: e1\n') == 2
    assert 'Evolution operator: m2\nTarget: component_1' in built['prompt']
    assert '"allow_new_children": false' in built['prompt']


@pytest.mark.parametrize('phase', ['initialize', 'split', 'implement'])
def test_repair_appends_external_instructions_without_changing_operation(config, phase):
    context = implementation_context('m1') if phase == 'implement' else {'phase': phase}
    first = prompts.request(phase, context, CVRP(), config, 2)
    context.update(error='signature mismatch', previous_response='{"invalid": "${literal}"}')
    repaired = prompts.request(phase, context, CVRP(), config, 2, repair=True)
    assert repaired['prompt_metadata']['operators'] == first['prompt_metadata']['operators']
    assert 'common/repair.txt' not in first['prompt_metadata']['templates']
    assert 'common/repair.txt' in repaired['prompt_metadata']['templates']
    assert 'Repair the previous response\n' in repaired['prompt']
    assert 'signature mismatch' in repaired['prompt'] and '${literal}' in repaired['prompt']


@pytest.mark.parametrize('mode', ['plain', 'anytime'])
def test_cvrp_loads_only_current_mode_with_dataset_time_split(config, mode):
    config.update(runtime=mode, evaluation_seconds=120)
    built = prompts.request('initialize', {}, CVRP(), config, 2)
    text = built['prompt']
    assert f'tasks/CVRP/{mode}.txt' in built['prompt_metadata']['templates']
    other = 'plain' if mode == 'anytime' else 'anytime'
    assert f'tasks/CVRP/{other}.txt' not in built['prompt_metadata']['templates']
    assert '60.0 seconds for this instance' in text
    assert 'total solving\nallowance is 120 seconds' in text
    assert 'excluding process startup' in text
    assert 'no solver time limit' not in text and 'including process\nstartup' not in text
    assert 'def ' + CVRP().signature(mode) + ':' in text
    if mode == 'anytime':
        assert 'retains the best feasible one' in text
    else:
        assert 'incumbent.solution starts as None' not in text


def test_entry_description_comes_from_task_file(config, tmp_path, monkeypatch):
    task_dir = tmp_path / 'tasks' / 'CVRP'
    task_dir.mkdir(parents=True)
    (task_dir / 'description.txt').write_text('A changed entry contract.\n\nLong problem description.', encoding='utf-8')
    monkeypatch.setattr(prompts, 'ROOT', tmp_path)
    harness = Harness(Library(config), CVRP())
    target = harness.pending({'name': 'solve_cvrp', 'version': None, 'children': []}, [])[0]
    assert target['description'] == 'A changed entry contract.'


@pytest.mark.parametrize('fault', ['missing_target', 'duplicate_target', 'unknown_operation', 'wrong_reference_count'])
def test_invalid_operator_assignments_rejected_before_request(config, fault):
    context = implementation_context('e1')
    if fault == 'missing_target':
        context['reference_sets'] = []
    elif fault == 'duplicate_target':
        context['reference_sets'] *= 2
    elif fault == 'unknown_operation':
        context['reference_sets'][0]['operation'] = 'other'
    else:
        context['reference_sets'][0]['references'] = []
    with pytest.raises(ValueError):
        prompts.request('implement', context, CVRP(), config, 2)


def test_utility_contract_is_consistent():
    from SKOPT_v2.tools.prompts import source
    for path in ('common/splitter.txt', 'common/implementer.txt'):
        text = source(path)
        assert 'route_load' in text and 'publish' in text
        assert 'local' in text.lower() and 'utilities' in text
        assert 'Every nested function must have a child entry' not in text
        assert 'no nested functions' not in text
