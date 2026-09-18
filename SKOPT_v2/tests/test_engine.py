import json
from SKOPT_v2.engine import Engine
from .conftest import offline, initial_pair, root_spec, leaf_spec


def test_failed_algorithm_not_committed_and_initialization_retries(config, tmp_path):
    responses = offline(tmp_path / 'responses.json', initial_pair(invalid=True) + initial_pair(suffix=' good'))
    state = Engine(config, responses=responses).run()
    assert state['evaluations'] == 2
    assert state['initial_successes'] == 1
    assert state['library']['root']['n'] == 1
    assert len(state['library']['versions']) == 2
    assert state['counters']['new_version_failures'] == 1
    assert state['counters']['initialization_attempts'] == 2


def test_budget_counts_entire_dataset_and_successful_initialization(config, tmp_path):
    config.update(initial_algorithms=2, evaluations=2)
    responses = offline(tmp_path / 'responses.json', initial_pair() + initial_pair(suffix=' second'))
    engine = Engine(config, responses=responses)
    state = engine.run()
    assert state['initial_successes'] == 2 and state['evaluations'] == 2
    assert len(state['completed']) == 2
    assert all(len(c['cases']) == 2 for c in state['completed'])
    assert (engine.directory / 'best.py').exists()
    summary = json.loads((engine.directory / 'summary.json').read_text(encoding='utf-8'))
    assert summary['counters']['new_version_candidate_attempts'] == 2
    assert summary['unique_feasible_algorithms_by_origin']['new_version'] == 2


def test_duplicate_initialization_not_counted_as_new_success(config, tmp_path):
    config.update(initial_algorithms=2, evaluations=3)
    responses = offline(tmp_path / 'responses.json', initial_pair() + initial_pair())
    state = Engine(config, responses=responses).run()
    assert state['initial_successes'] == 1 and state['evaluations'] == 1
    assert state['counters']['cache_hits'] == 1
    assert state['library']['root']['n'] == 1


def test_single_target_recursively_creates_subcomponent(config, tmp_path, monkeypatch):
    import copy
    from SKOPT_v2.core.sampling import Sampler
    def select_component(self, forbidden):
        tree = self.lib.best_tree(self.lib.entry, 1)
        tree['children'][0] = {'name': 'construct', 'version': None, 'children': []}
        return tree
    monkeypatch.setattr(Sampler, 'sample_unique', select_component)
    middle = leaf_spec()
    middle.update(code='def construct(demands):\n    def join_routes(demands):\n        pass\n    return join_routes(demands)',
                  children=[{'name': 'join_routes', 'signature': 'join_routes(demands)', 'description': 'Join all customers into one route'}])
    leaf = {'name': 'join_routes', 'signature': 'join_routes(demands)', 'description': 'Join all customers into one route',
            'code': 'def join_routes(demands):\n    return [[0] + list(range(1, len(demands))) + [0]]', 'children': []}
    responses = offline(tmp_path / 'responses.json', initial_pair() + [{'implementations': [middle]}, {'implementations': [leaf]}])
    engine = Engine(config, responses=responses)
    state = engine.run()
    assert state['evaluations'] == 2 and state['best']['fitness'] == -4
    assert 'join_routes' in state['library']['names']
    assert state['library']['root']['n'] == 2
    assert state['counters']['new_version_candidate_attempts'] == 2
    calls = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((engine.directory / 'requests').glob('*.json'))]
    assert calls[0]['prompt_metadata']['operators'][0]['operation'] == 'initialize'
    assert calls[1]['prompt_metadata']['operators'] == []
    assert 'common/splitter.txt' in calls[1]['prompt_metadata']['templates']
    assert '"allow_new_children": true' in calls[2]['prompt']
    assert '"allow_new_children": false' in calls[3]['prompt']


def test_batch_implementation_and_repair(config, tmp_path, monkeypatch):
    from SKOPT_v2.core.sampling import Sampler
    root = root_spec()
    root['children'].append({'name': 'refine', 'signature': 'refine(routes)', 'description': 'Improve routes'})
    root['code'] = 'def solve_cvrp(distance_matrix, demands, capacity):\n    def construct(demands):\n        pass\n    def refine(routes):\n        pass\n    return refine(construct(demands))'
    refine = {'name': 'refine', 'signature': 'refine(routes)', 'description': 'Improve routes', 'code': 'def refine(routes):\n    return routes', 'children': []}
    init = initial_pair()
    init[1] = {'implementations': [root, leaf_spec(), refine]}
    def select_two(self, forbidden):
        tree = self.lib.best_tree(self.lib.entry, 1)
        for child in tree['children']:
            child['version'], child['children'] = None, []
        return tree
    monkeypatch.setattr(Sampler, 'sample_unique', select_two)
    bad = leaf_spec()
    bad.update(code='def construct(demands):\n    def extra(demands):\n        pass\n    return extra(demands)',
               children=[{'name': 'extra', 'signature': 'extra(demands)', 'description': 'new'}])
    good = leaf_spec('changed')
    responses = offline(tmp_path / 'responses.json', init + [{'implementations': [bad, refine]}, {'implementations': [good, refine]}])
    engine = Engine(config, responses=responses)
    state = engine.run()
    assert state['evaluations'] == 2 and state['counters']['repair_requests'] == 1
    assert 'extra' not in state['library']['names']
    assert state['library']['root']['n'] == 2
    calls = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((engine.directory / 'requests').glob('*.json'))]
    assert '"allow_new_children": false' in calls[2]['prompt']
    assert len(calls) == 4  # Two initialization calls, one batch, one batch repair.
    assert len(calls[2]['prompt_metadata']['operators']) == 2
    assert calls[3]['prompt_metadata']['operators'] == calls[2]['prompt_metadata']['operators']
    assert not calls[2]['prompt_metadata']['repair'] and calls[3]['prompt_metadata']['repair']
    assert 'common/repair.txt' in calls[3]['prompt_metadata']['templates']


def test_crossover_fallback_loads_fresh_template(config, tmp_path, monkeypatch):
    from SKOPT_v2.core.sampling import Sampler
    def select_component(self, forbidden):
        tree = self.lib.best_tree(self.lib.entry, 1)
        tree['children'][0] = {'name': 'construct', 'version': None, 'children': []}
        return tree
    monkeypatch.setattr(Sampler, 'sample_unique', select_component)
    responses = offline(tmp_path / 'responses.json', initial_pair() + [{'implementations': [leaf_spec('changed')]}])
    engine = Engine(config, responses=responses)
    monkeypatch.setattr(engine.rng, 'choice', lambda options: 'e1')
    state = engine.run()
    call = json.loads((engine.directory / 'requests' / '00000003.json').read_text(encoding='utf-8'))
    assert call['prompt_metadata']['operators'][0]['operation'] == 'fresh'
    assert 'operators/e1.txt' not in call['prompt_metadata']['templates']
    assert 'operators/fresh.txt' in call['prompt_metadata']['templates']
    assert state['counters']['crossover_fallbacks'] == 1


def test_duplicate_recombination_is_rejected_before_candidate_creation(config, tmp_path, monkeypatch):
    from SKOPT_v2.core.sampling import Sampler
    responses = offline(tmp_path / 'responses.json', initial_pair())
    engine = Engine(config, responses=responses)
    original = Sampler.weighted_order
    def existing_first(self, options, scores):
        ordered = list(original(self, options, scores))
        ordered.sort(key=lambda row: row[0] is None)
        return iter(ordered)
    monkeypatch.setattr(Sampler, 'weighted_order', existing_first)
    state = engine.run()
    # The successfully initialized composition is already absent from the
    # eligible recombination space, so sampling proceeds directly to the
    # unresolved new-version branch without creating a duplicate candidate.
    assert state['counters']['recombination_attempts'] == 0
    assert state['counters']['cache_hits'] == 0
    assert state['counters']['candidate_attempts'] == 2
    assert state['candidate']['kind'] == 'new_version'
    assert len(state['sampled_recombinations']) == 1
    assert state['library']['root']['n'] == 1
    assert state['evaluations'] == 1


def test_heartbeat_is_silent(config, tmp_path, capsys):
    responses = offline(tmp_path / 'responses.json', initial_pair())
    engine = Engine(config, responses=responses)
    capsys.readouterr()
    engine.heartbeat('waiting for LLM')
    assert capsys.readouterr().out == ''


def test_evaluation_prints_once_after_dataset_and_mirrors_log(config, tmp_path, capsys):
    config['evaluations'] = 1
    responses = offline(tmp_path / 'responses.json', initial_pair())
    engine = Engine(config, responses=responses)
    engine.run()
    output = capsys.readouterr().out
    log = (engine.directory / 'run.log').read_text(encoding='utf-8')
    marker = 'candidate=000001 initialization evaluation started'
    assert output.count(marker) == log.count(marker) == 1
    assert output.count('current_fitness=-6.000000 initialization') == 1
    assert log.count('current_fitness=-6.000000 initialization') == 1
    assert 'current_fitness=None initialization' not in output
    assert output == log


def test_initialization_with_local_utilities(config, tmp_path):
    config.update(evaluations=1)
    pair = initial_pair()
    root = pair[1]['implementations'][0]
    helpers = ''.join(f'    def helper{i}(routes):\n        return [r[:] for r in routes] if capacity > 0 else []\n' for i in range(6))
    root['code'] = root['code'].replace('    return construct(demands)', helpers + '    return helper5(construct(demands))')
    responses = offline(tmp_path / 'helpers.json', pair)
    state = Engine(config, responses=responses).run()
    assert state['initial_successes'] == 1
    assert state['best']['fitness'] == -6
    assert len(state['library']['versions']) == 2
    assert all(not name.startswith('helper') for name in state['library']['names'])
