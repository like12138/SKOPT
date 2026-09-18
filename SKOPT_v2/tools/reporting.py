from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from .persistence import atomic_json

BEIJING = timezone(timedelta(hours=8))


def now():
    return datetime.now(BEIJING).isoformat(timespec='seconds')


def append(path, value):
    with Path(path).open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + '\n')


def event(directory, event_name, **data):
    append(Path(directory) / 'events.jsonl', {'time': now(), 'event': event_name, **data})


def emit(directory, message):
    line = f'[{now()}] {message}'
    with (Path(directory) / 'run.log').open('a', encoding='utf-8') as stream:
        stream.write(line + '\n')
    print(line, flush=True)


def progress(directory, state, budget, current=None, error='', phase=''):
    best = state.get('best')
    best_fitness = f'{best["fitness"]:.6f}' if best else 'N/A'
    fitness = f'{current:.6f}' if current is not None else 'None'
    eta = budget.eta()
    eta_text = f'{eta:.1f}s' if eta is not None else 'unknown'
    emit(directory, f'elapsed={budget.elapsed():.1f}s ETA≈{eta_text} eval={state["evaluations"]}/{state["config"]["evaluations"]} best_fitness={best_fitness} current_fitness={fitness} {phase}' + (f' error={error[:200]}' if error else ''))


def evaluation_started(directory, candidate_id, kind):
    emit(directory, f'candidate={candidate_id} {kind} evaluation started')


def llm_call(directory, role):
    emit(directory, f'LLM role={role}')


def llm_retry(directory, role, retry, limit, error):
    maximum = 'unlimited' if limit is None else str(limit)
    emit(directory, f'LLM role={role} retry={retry}/{maximum} error={error}')


def summary(directory, state, budget):
    from ..tasks import get_task
    entry = get_task(state['config']['task']).entry
    result = dict(schema=state['schema'], status=state['status'], stop_reasons=budget.reasons(),
                  initialization_successes=state['initial_successes'], initialization_target=state['config']['initial_algorithms'],
                  evaluations=state['evaluations'], counters=state['counters'], elapsed_seconds=budget.elapsed(),
                  tokens=state['tokens'], unknown_token_usage=state.get('unknown_usage', False),
                  budget_limits={k: state['config'][k] for k in ('evaluations', 'wall_seconds', 'tokens')},
                  best=state.get('best'), library_names=len(set(state['library']['names']) - {entry}),
                  library_versions=len(state['library']['versions']), improvement_history=state['improvements'],
                  resume_count=state['resume_count'], operator_statistics=state['operator_statistics'],
                  failure_reasons=state['failure_reasons'], last_error=state.get('last_error'),
                  llm_calls=state['llm_calls'],
                  backend='offline' if state['responses_fingerprint'] else 'endpoint',
                  actual_evaluations_by_origin={kind: sum(row['kind'] == kind and row['evaluated'] and not row['cached'] for row in state['completed']) for kind in ('new_version', 'recombination')},
                  unique_feasible_algorithms_by_origin={kind: sum(row['kind'] == kind and row['evaluated'] and not row['cached'] and row['feasible'] for row in state['completed']) for kind in ('new_version', 'recombination')},
                  solver_process_wall_seconds=sum(case['elapsed'] for row in state['completed'] if row['evaluated'] and not row['cached'] for case in row['cases']))
    atomic_json(Path(directory) / 'summary.json', result)
