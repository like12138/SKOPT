import json
import pytest
from urllib.error import URLError, HTTPError
from SKOPT_v2.tools.budget import Budget, BudgetExhausted
from SKOPT_v2.tools.llm import Client, parse_usage
from SKOPT_v2.engine import Engine
from .conftest import offline, initial_pair


def test_budget_and_usage(config):
    state = {'elapsed': 0, 'evaluations': 0, 'tokens': 0}
    budget = Budget(config, state)
    assert not budget.reasons()
    state['evaluations'] = 2
    with pytest.raises(BudgetExhausted):
        budget.check()
    assert parse_usage({'prompt_tokens': 3, 'completion_tokens': 4})['total_tokens'] == 7
    state.update(evaluations=0, unknown_usage=True)
    assert budget.reasons() == ['token_usage_unavailable']


def test_endpoint_retry_limit(config, tmp_path, monkeypatch, capsys):
    config.update(endpoint='http://localhost/v1', model='test', api_max_retries=1)
    monkeypatch.setenv('SKOPT_API_KEY', 'test-key')
    state = {'elapsed': 0, 'evaluations': 0, 'tokens': 0, 'counters': {'endpoint_retries': 0}}
    client = Client(config, state, Budget(config, state), tmp_path)
    calls = []
    def fail(*a, **k):
        calls.append(1)
        raise URLError('offline')
    monkeypatch.setattr('SKOPT_v2.tools.llm.urlopen', fail)
    with pytest.raises(RuntimeError, match='retry limit'):
        client.complete('test', '1', lambda _: None,
                        prompt_metadata={'phase': 'split', 'repair': True})
    assert len(calls) == 2 and state['counters']['endpoint_retries'] == 1
    output = capsys.readouterr().out
    assert 'LLM role=splitter repair\n' in output
    assert 'LLM role=splitter repair retry=1/1 error=Endpoint connection failed or timed out' in output
    log = (tmp_path / 'run.log').read_text(encoding='utf-8')
    assert 'LLM role=splitter repair retry=1/1 error=Endpoint connection failed or timed out' in log


def test_resume_reuses_response_and_completed_evaluation(config, tmp_path, monkeypatch):
    config['evaluations'] = 1
    responses = offline(tmp_path / 'responses.json', initial_pair())
    engine = Engine(config, responses=responses)
    original = engine.process_response
    def interrupt(candidate):
        if candidate['phase'] == 'split':
            raise KeyboardInterrupt
        return original(candidate)
    monkeypatch.setattr(engine, 'process_response', interrupt)
    state = engine.run()
    assert state['status'] == 'interrupted' and state['llm_calls'] == 2
    resumed = Engine(resume=engine.directory, responses=responses)
    state = resumed.run()
    assert state['evaluations'] == 1 and state['llm_calls'] == 2
    assert state['library']['root']['n'] == 1 and state['tokens'] == 20
    again = Engine(resume=engine.directory, responses=responses).run()
    assert again['evaluations'] == 1 and again['library']['root']['n'] == 1


def test_resume_partial_instances(config, tmp_path, monkeypatch):
    config['evaluations'] = 1
    responses = offline(tmp_path / 'responses.json', initial_pair())
    import SKOPT_v2.evaluation.evaluator as module
    original = module.execute
    calls = []
    def interrupt(source, task, instance, *args, **kwargs):
        calls.append(instance['name'])
        if len(calls) == 2:
            raise KeyboardInterrupt
        return original(source, task, instance, *args, **kwargs)
    monkeypatch.setattr(module, 'execute', interrupt)
    engine = Engine(config, responses=responses)
    state = engine.run()
    assert len(state['candidate']['cases']) == 1
    monkeypatch.setattr(module, 'execute', original)
    state = Engine(resume=engine.directory, responses=responses).run()
    assert state['evaluations'] == 1 and state['library']['root']['n'] == 1


def test_unknown_usage_stops_before_more_calls(config, tmp_path):
    path = tmp_path / 'raw.json'
    path.write_text(json.dumps(initial_pair()), encoding='utf-8')
    state = Engine(config, responses=path).run()
    assert state['status'] == 'budget_exhausted'
    assert state['llm_calls'] == 1 and state['unknown_usage']
    assert state['evaluations'] == 0


def test_unlimited_retry_eventually_recovers(config, tmp_path, monkeypatch, capsys):
    config.update(endpoint='http://localhost/v1', model='test')
    monkeypatch.setenv('SKOPT_API_KEY', 'test-key')
    state = {'elapsed': 0, 'evaluations': 0, 'tokens': 0, 'counters': {'endpoint_retries': 0}}
    client = Client(config, state, Budget(config, state), tmp_path)
    calls = []
    class Reply:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self):
            return json.dumps({'choices': [{'message': {'content': '{}'}}], 'usage': {'prompt_tokens': 3, 'completion_tokens': 4}}).encode()
    def eventual(*args, **kwargs):
        calls.append(1)
        if len(calls) <= 2:
            raise URLError('offline')
        return Reply()
    monkeypatch.setattr('SKOPT_v2.tools.llm.urlopen', eventual)
    result = client.complete('test', '1', lambda _: None,
                             prompt_metadata={'phase': 'implement', 'repair': False})
    assert len(calls) == 3 and result['retries'] == 2
    assert result['usage']['total_tokens'] == 7
    output = capsys.readouterr().out
    assert 'LLM role=implementer\n' in output
    assert 'LLM role=implementer retry=1/unlimited error=Endpoint connection failed or timed out' in output
    assert 'LLM role=implementer retry=2/unlimited error=Endpoint connection failed or timed out' in output
    log = (tmp_path / 'run.log').read_text(encoding='utf-8')
    assert 'LLM role=implementer retry=1/unlimited error=Endpoint connection failed or timed out' in log
    assert 'LLM role=implementer retry=2/unlimited error=Endpoint connection failed or timed out' in log


def test_response_journal_closes_checkpoint_gap(config, tmp_path):
    config['evaluations'] = 1
    responses = offline(tmp_path / 'responses.json', initial_pair())
    engine = Engine(config, responses=responses)
    engine.new_candidate()
    candidate = engine.state['candidate']
    engine.prepare_request(candidate)
    pending = candidate['pending_request']
    record = engine.client.complete(pending['prompt'], pending['id'], lambda _: None,
                                    prompt_metadata=pending['prompt_metadata'])
    # Simulate a crash before obtain_response accounts for the returned response.
    assert engine.state['llm_calls'] == 0
    state = Engine(resume=engine.directory, responses=responses).run()
    assert state['llm_calls'] == 2 and state['tokens'] == 20
    assert state['evaluations'] == 1
    restored = json.loads((engine.directory / 'requests' / (pending['id'] + '.json')).read_text(encoding='utf-8'))
    assert restored['prompt_metadata'] == record['prompt_metadata'] == pending['prompt_metadata']


def test_soft_time_budget_finishes_whole_dataset(config, tmp_path, monkeypatch):
    responses = offline(tmp_path / 'responses.json', initial_pair())
    engine = Engine(config, responses=responses)
    import SKOPT_v2.evaluation.evaluator as module
    original = module.execute
    calls = []
    def cross_budget(*args, **kwargs):
        row = original(*args, **kwargs)
        calls.append(1)
        engine.budget.previous = 1000
        return row
    monkeypatch.setattr(module, 'execute', cross_budget)
    state = engine.run()
    assert len(calls) == 2 and state['evaluations'] == 1
    assert state['library']['root']['n'] == 1
    assert state['status'] == 'budget_exhausted'


def test_token_limit_retains_pending_response(config, tmp_path):
    config['tokens'] = 15
    responses = offline(tmp_path / 'responses.json', initial_pair())
    state = Engine(config, responses=responses).run()
    assert state['tokens'] == 20 and state['llm_calls'] == 2
    assert state['evaluations'] == 0
    assert state['candidate']['phase'] == 'split' and state['candidate']['response'] is not None


def test_resume_last_case_commits_even_after_time_budget(config, tmp_path, monkeypatch):
    responses = offline(tmp_path / 'responses.json', initial_pair())
    engine = Engine(config, responses=responses)
    original = engine.save
    interrupted = []
    def save_then_interrupt():
        candidate = engine.state['candidate']
        if not interrupted and candidate and len(candidate['cases']) == 2 and candidate.get('result') is None:
            interrupted.append(True)
            engine.budget.previous = 1000
            original()
            raise KeyboardInterrupt
        original()
    monkeypatch.setattr(engine, 'save', save_then_interrupt)
    state = engine.run()
    assert state['evaluations'] == 0 and len(state['candidate']['cases']) == 2
    state = Engine(resume=engine.directory, responses=responses).run()
    assert state['evaluations'] == 1 and state['library']['root']['n'] == 1
    assert state['status'] == 'budget_exhausted'


@pytest.mark.parametrize('change', ['edit', 'add', 'remove'])
def test_resume_checks_nested_prompt_fingerprints(config, tmp_path, monkeypatch, change):
    import shutil
    from SKOPT_v2.tools import prompts
    from SKOPT_v2.tools.persistence import load_checkpoint
    copied = tmp_path / 'prompts'
    shutil.copytree(prompts.ROOT, copied)
    monkeypatch.setattr(prompts, 'ROOT', copied)
    responses = offline(tmp_path / 'responses.json', initial_pair())
    engine = Engine(config, responses=responses)
    changed = copied / 'operators' / 'e1.txt'
    if change == 'edit':
        changed.write_text(changed.read_text(encoding='utf-8') + '\nModified operation.\n', encoding='utf-8')
    elif change == 'add':
        (copied / 'operators' / 'extra.txt').write_text('extra', encoding='utf-8')
    else:
        changed.unlink()
    with pytest.raises(ValueError, match='Dataset or prompt changed'):
        load_checkpoint(engine.directory)


def test_pending_template_selection_cannot_change(config, tmp_path):
    responses = offline(tmp_path / 'responses.json', initial_pair())
    engine = Engine(config, responses=responses)
    engine.new_candidate()
    engine.prepare_request(engine.state['candidate'])
    pending = engine.state['candidate']['pending_request']
    engine.client.complete(pending['prompt'], pending['id'], lambda _: None, prompt_metadata=pending['prompt_metadata'])
    with pytest.raises(ValueError, match='template selection changed'):
        engine.client.complete(pending['prompt'], pending['id'], lambda _: None, prompt_metadata={})
