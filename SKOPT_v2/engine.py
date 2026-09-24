"""Resumable candidate state machine. Only successful evaluations mutate skills."""
import ast
from datetime import datetime
import hashlib
import json
from pathlib import Path
import random
import re

from .core.library import Library
from .core.harness import Harness, check_source
from .core.sampling import Sampler, references, tree_signature
from .evaluation.evaluator import evaluate, cache_key
from .tasks import get_task
from .tools.budget import Budget, BudgetExhausted
from .tools.llm import Client, ResponseExhausted
from .tools.persistence import atomic_json, fingerprints, load_checkpoint, tuple_state
from .tools.prompts import request
from .tools import reporting


COUNTERS = ('candidate_attempts', 'initialization_attempts', 'new_version_candidate_attempts',
            'new_version_targets', 'implementation_requests', 'splitter_requests', 'repair_requests',
            'recombination_attempts', 'new_version_successes', 'recombination_successes',
            'new_version_failures', 'recombination_failures', 'versions_committed',
            'cache_hits', 'generation_failures', 'evaluation_failures', 'endpoint_retries',
            'crossover_fallbacks', 'split_requirement_violations')


def create_directory(config):
    model = re.sub(r'[^\w.\-]+', '_', config['model'] or 'offline')
    parent = Path(config['results']) / config['task'] / config['runtime'] / model
    parent.mkdir(parents=True, exist_ok=True)
    while True:
        directory = parent / datetime.now(reporting.BEIJING).strftime('%Y%m%d_%H%M%S_%f')
        try:
            directory.mkdir()
            return directory
        except FileExistsError:
            continue


class Engine:
    def __init__(self, config=None, resume=None, responses=None):
        if resume:
            self.directory = Path(resume).resolve()
            self.state = load_checkpoint(self.directory)
            self.state['resume_count'] += 1
            config = self.state['config']
        else:
            self.directory = create_directory(config)
            self.state = dict(schema='skopt-v2-2', config=config, fingerprints=fingerprints(config),
                              library=Library(config).state, elapsed=0, evaluations=0, tokens=0,
                              llm_calls=0, unknown_usage=False, initial_successes=0,
                              counters={key: 0 for key in COUNTERS}, cache={}, best=None,
                              improvements=[], candidate=None, resume_count=0, status='running',
                              operator_statistics={}, failure_reasons={}, completed=[], responses_fingerprint=None,
                              sampled_recombinations=[])
        self.state.setdefault('sampled_recombinations', [])
        sampled = set(self.state['sampled_recombinations'])
        # Backfill composition identities when resuming checkpoints created
        # before sampling-without-replacement was introduced.
        for row in self.state.get('completed', []):
            if row['kind'] != 'recombination' and not (row['kind'] == 'new_version' and row['feasible'] and not row['cached']):
                continue
            path = self.directory / 'candidates' / row['candidate_id'] / 'composition.json'
            if path.exists():
                sampled.add(tree_signature(json.loads(path.read_text(encoding='utf-8'))['tree']))
        current = self.state.get('candidate')
        if current and current.get('kind') == 'recombination':
            sampled.add(tree_signature(current['tree']))
        self.state['sampled_recombinations'] = sorted(sampled)
        self.config = config
        self.rng = random.Random(config['seed'])
        if 'rng' in self.state:
            self.rng.setstate(tuple_state(self.state['rng']))
        self.lib = Library(config, self.state['library'])
        self.task = get_task(config['task'])
        self.instances = self.task.load(config['data'])
        self.harness = Harness(self.lib, self.task)
        self.budget = Budget(config, self.state)
        if responses:
            fingerprint = hashlib.sha256(Path(responses).read_bytes()).hexdigest()
            if self.state['responses_fingerprint'] not in (None, fingerprint):
                raise ValueError('Offline response file changed')
            self.state['responses_fingerprint'] = fingerprint
        elif self.state['responses_fingerprint']:
            raise ValueError('Resume an offline run with the original --responses file')
        self.client = Client(config, self.state, self.budget, self.directory, responses)
        atomic_json(self.directory / 'config.json', config)
        self.save()

    def save(self):
        self.budget.snapshot()
        self.state['rng'] = self.rng.getstate()
        atomic_json(self.directory / 'checkpoint.json', self.state)
        reporting.summary(self.directory, self.state, self.budget)

    def heartbeat(self, message):
        self.save()

    def count(self, key, amount=1):
        self.state['counters'][key] += amount

    def new_candidate(self):
        initializing = self.state['initial_successes'] < self.config['initial_algorithms']
        self.count('candidate_attempts')
        cid = f'{self.state["counters"]["candidate_attempts"]:06d}'
        directory = self.directory / 'candidates' / cid
        directory.mkdir(parents=True, exist_ok=True)
        candidate = dict(id=cid, initializing=initializing, phase='initialize' if initializing else 'implement',
                         staged=[], tree={'name': self.task.entry, 'version': None, 'children': []}, trace=[],
                         repairs=0, response=None, pending_request=None, cases=[], operations=[], violations=[], error='')
        if initializing:
            self.count('initialization_attempts')
            self.count('new_version_targets')
        else:
            sampler = Sampler(self.lib, self.rng)
            candidate['tree'] = sampler.sample_unique(set(self.state['sampled_recombinations']))
            candidate['trace'] = sampler.trace
        targets = self.harness.pending(candidate['tree'], [])
        candidate['kind'] = 'new_version' if targets else 'recombination'
        if candidate['kind'] == 'recombination':
            self.state['sampled_recombinations'].append(tree_signature(candidate['tree']))
        self.count('new_version_candidate_attempts' if targets else 'recombination_attempts')
        if not targets:
            candidate['phase'] = 'assemble'
        self.state['candidate'] = candidate
        reporting.event(self.directory, 'candidate_started', candidate_id=cid, kind=candidate['kind'], initializing=initializing, trace=candidate['trace'])
        self.save()

    def context(self, candidate):
        return dict(phase=candidate['phase'], library=self.lib.catalog(),
                    max_depth=self.config['max_depth'], max_children=self.config['max_children'],
                    remaining_names=self.config['max_names'] - len((set(self.lib.state['names']) | {s['name'] for s in candidate['staged']}) - {self.task.entry}),
                    error=candidate['error'])

    def prepare_request(self, candidate):
        context = self.context(candidate)
        phase = candidate['phase']
        if phase == 'split':
            context['solver'] = candidate['generated']
        elif phase == 'implement':
            targets = self.harness.pending(candidate['tree'], candidate['staged'])
            if not targets:
                candidate['phase'] = 'assemble'
                self.save()
                return
            allow = len(targets) == 1 and targets[0]['depth'] < self.config['max_depth'] and context['remaining_names'] > 0
            context.update(targets=targets, allow_new_children=allow, reference_sets=[])
            # Keep parent selection stable during response repairs.
            if candidate.get('target_names') != [t['name'] for t in targets]:
                candidate['target_names'] = [t['name'] for t in targets]
                candidate['reference_sets'] = []
                for target in targets:
                    operation = self.rng.choice(['e1', 'e2', 'm1', 'm2'])
                    parents, record = references(self.lib, target['name'], operation, self.rng)
                    candidate['operations'].append(record)
                    if record.get('reason') == 'insufficient_versions_for_crossover':
                        self.count('crossover_fallbacks')
                    candidate['reference_sets'].append({'name': target['name'], 'operation': record['operation'],
                                                       'references': [{k: p[k] for k in ('name', 'signature', 'output', 'description', 'code')} for p in parents]})
                    self.count('new_version_targets')
                reporting.event(self.directory, 'parent_selection', candidate_id=candidate['id'], selections=candidate['operations'][-len(targets):])
            context['reference_sets'] = candidate['reference_sets']
            candidate['request_targets'], candidate['allow_new'] = targets, allow
        if candidate['repairs']:
            context['previous_response'] = candidate.get('last_bad_response')
        built = request(phase, context, self.task, self.config, len(self.instances), repair=bool(candidate['repairs']))
        candidate['pending_request'] = {'id': f'{self.state["llm_calls"] + 1:08d}', 'phase': phase, **built}
        self.save()

    def obtain_response(self, candidate):
        pending = candidate['pending_request']
        record = self.client.complete(pending['prompt'], pending['id'], self.heartbeat,
                                      prompt_metadata=pending['prompt_metadata'])
        self.state['llm_calls'] += 1
        usage = record['usage']['total_tokens']
        if usage is None:
            self.state['unknown_usage'] = True
        else:
            self.state['tokens'] += usage
        self.count('splitter_requests' if pending['phase'] == 'split' else 'implementation_requests')
        if candidate['repairs']:
            self.count('repair_requests')
        candidate['response'] = record['response']
        candidate['pending_request'] = None
        self.save()
        # requests/*.json is authoritative; the aggregate is a convenient journal.
        reporting.append(self.directory / 'llm_calls.jsonl', record)

    def process_response(self, candidate):
        if candidate['phase'] == 'initialize':
            raw = self.harness.parse_json_response(candidate['response'])
            tree = ast.parse(raw['code'])
            if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef) or tree.body[0].name != self.task.entry:
                raise ValueError('Initialization must return one complete entry function')
            check_source(raw['code'])
            candidate['generated'] = {'description': raw['description'], 'code': raw['code']}
            (self.directory / 'candidates' / candidate['id'] / 'generated.py').write_text(raw['code'], encoding='utf-8')
            candidate['phase'] = 'split'
        elif candidate['phase'] == 'split':
            specs, violations = self.harness.parse_splitter(candidate['response'])
            tree = {'name': self.task.entry, 'version': None, 'children': []}
            self.harness.bind(tree, specs, [], candidate['trace'])
            if self.harness.pending(tree, specs):
                raise ValueError('Splitter left an unimplemented new child')
            # Reject disconnected output rather than silently counting unused skills.
            used = set()
            def walk(node):
                used.add(node['name'])
                for child in node['children']:
                    walk(child)
            walk(tree)
            if not {s['name'] for s in specs} <= used:
                raise ValueError('Splitter emitted unreachable implementations')
            candidate['violations'].extend(violations)
            self.count('split_requirement_violations', len(violations))
            for violation in violations:
                reporting.event(self.directory, 'requirement_violation', candidate_id=candidate['id'],
                                phase='split', **violation)
            candidate['staged'], candidate['tree'] = specs, tree
            self.count('new_version_targets', len(specs) - 1)
            candidate['phase'] = 'assemble'
        else:
            raw = self.harness.parse_json_response(candidate['response'])
            specs = self.harness.parse(raw, candidate['request_targets'], candidate['allow_new'])
            self.lib.validate_additions(candidate['staged'] + specs)
            import copy
            tree = copy.deepcopy(candidate['tree'])
            self.harness.bind(tree, specs, candidate['staged'], candidate['trace'], existing_first=True)
            candidate['tree'] = tree
            candidate['staged'].extend(specs)
            candidate['target_names'] = None
            if not self.harness.pending(tree, candidate['staged']):
                candidate['phase'] = 'assemble'
        candidate.update(response=None, repairs=0, error='')
        self.save()

    def reject_response(self, candidate, exc):
        candidate['error'] = f'{type(exc).__name__}: {exc}'[:1000]
        candidate['last_bad_response'] = candidate['response']
        candidate['response'] = None
        reporting.event(self.directory, 'invalid_response', candidate_id=candidate['id'], phase=candidate['phase'], error=candidate['error'])
        if candidate['repairs'] < self.config['repair_retries']:
            candidate['repairs'] += 1
            self.save()
        else:
            self.finish(candidate, dict(feasible=False, fitness=None, objective=None, cases=[], error=candidate['error']), evaluated=False)

    def assemble(self, candidate):
        code = self.harness.assemble(candidate['tree'], candidate['staged'])
        candidate['source'] = code
        data_hash = self.state['fingerprints'][str(Path(self.config['data']).resolve())]
        candidate['cache_key'] = cache_key(code, self.config, data_hash)
        directory = self.directory / 'candidates' / candidate['id']
        (directory / 'assembled.py').write_text(code, encoding='utf-8')
        atomic_json(directory / 'composition.json', {'tree': candidate['tree'], 'new_versions': candidate['staged'],
                                                     'trace': candidate['trace'], 'violations': candidate['violations']})
        candidate['phase'] = 'evaluate'
        self.save()

    def finish(self, candidate, result, evaluated=True, cached=False):
        # Validate the transaction before mutating evaluation accounting.
        if result['feasible'] and not cached:
            self.lib.validate_additions(candidate['staged'])
        if evaluated and not cached:
            self.state['evaluations'] += 1
            self.state['cache'][candidate['cache_key']] = result
        if cached:
            self.count('cache_hits')
        success = result['feasible']
        self.count(candidate['kind'] + ('_successes' if success else '_failures'))
        if success:
            if not cached:
                added = self.lib.commit(candidate['staged'], candidate['tree'], result['fitness'])
                self.count('versions_committed', added)
                signature = tree_signature(candidate['tree'])
                if signature not in self.state['sampled_recombinations']:
                    self.state['sampled_recombinations'].append(signature)
                if candidate['initializing']:
                    self.state['initial_successes'] += 1
            if self.state['best'] is None or result['fitness'] > self.state['best']['fitness']:
                self.state['best'] = dict(candidate_id=candidate['id'], fitness=result['fitness'], objective=result['objective'], evaluation=self.state['evaluations'])
                self.state['improvements'].append({**self.state['best'], 'elapsed': self.budget.elapsed()})
                # Export runnable source with the same preloaded dependencies.
                prelude = 'import numpy as np\nimport math, random, time, itertools, collections, heapq, functools, bisect\nrng = np.random.default_rng(' + str(self.config['seed']) + ')\n\n'
                (self.directory / 'best.py').write_text(prelude + candidate['source'], encoding='utf-8')
        else:
            self.count('evaluation_failures' if evaluated else 'generation_failures')
            error = result['error'][:200]
            self.state['failure_reasons'][error] = self.state['failure_reasons'].get(error, 0) + 1
        for operation in candidate['operations']:
            stats = self.state['operator_statistics'].setdefault(operation['operation'], {'targets': 0, 'successful_candidates': 0})
            stats['targets'] += 1
            stats['successful_candidates'] += int(success)
        record = dict(candidate_id=candidate['id'], kind=candidate['kind'], initializing=candidate['initializing'],
                      evaluated=evaluated, cached=cached, operations=candidate['operations'],
                      violations=candidate['violations'], **result)
        self.state['completed'].append(record)
        self.state['candidate'] = None
        self.save()
        atomic_json(self.directory / 'library.json', self.lib.state)
        atomic_json(self.directory / 'candidates' / candidate['id'] / 'result.json', record)
        self.write_evaluations()
        reporting.event(self.directory, 'candidate_finished', candidate_id=candidate['id'], fitness=result['fitness'], cached=cached, error=result['error'])
        if success and not cached:
            used = set()
            def collect(node):
                used.add(node['version'])
                for child in node['children']:
                    collect(child)
            collect(candidate['tree'])
            reporting.event(self.directory, 'credit_updated', candidate_id=candidate['id'], root=self.lib.state['root'],
                            versions={vid: self.lib.state['versions'][vid]['evaluation_info'] for vid in sorted(used)},
                            names={self.lib.state['versions'][vid]['name']: self.lib.state['names'][self.lib.state['versions'][vid]['name']]['evaluation_info'] for vid in sorted(used)})
        reporting.progress(self.directory, self.state, self.budget, result['fitness'], result['error'],
                           'initialization' if candidate['initializing'] else candidate['kind'])

    def write_evaluations(self):
        # Rebuild from checkpoint records so recovery never duplicates accounting.
        text = ''.join(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n' for row in self.state['completed'])
        (self.directory / 'evaluations.jsonl').write_text(text, encoding='utf-8')

    def run(self):
        self.state['status'] = 'running'
        reporting.progress(self.directory, self.state, self.budget, phase=f'run={self.directory}')
        try:
            while True:
                candidate = self.state['candidate']
                # Recover a durably returned API response even if time expired.
                if candidate and candidate['pending_request'] and (self.directory / 'requests' / (candidate['pending_request']['id'] + '.json')).exists():
                    self.obtain_response(candidate)
                # The last case can be durable before the aggregate is written.
                # Recover that completed evaluation without spending another call,
                # including when the wall budget elapsed at the final case.
                if candidate and candidate['phase'] == 'evaluate' and candidate.get('result') is None and len(candidate['cases']) == len(self.instances):
                    candidate['result'] = evaluate(candidate['source'], self.task, self.instances, self.config, candidate['cases'])
                    self.save()
                # A completed evaluation must be committed before checking budgets.
                if candidate and candidate.get('result') is not None:
                    self.finish(candidate, candidate['result'])
                    continue
                self.budget.check()
                if candidate is None:
                    self.new_candidate()
                    continue
                phase = candidate['phase']
                if phase in ('initialize', 'split', 'implement'):
                    if candidate['response'] is not None:
                        try:
                            self.process_response(candidate)
                        except (ValueError, SyntaxError, TypeError, KeyError, IndexError, RecursionError) as exc:
                            self.reject_response(candidate, exc)
                    else:
                        if candidate['pending_request'] is None:
                            self.prepare_request(candidate)
                        if candidate['pending_request'] is not None:
                            self.obtain_response(candidate)
                elif phase == 'assemble':
                    try:
                        self.assemble(candidate)
                    except (ValueError, SyntaxError, TypeError, KeyError) as exc:
                        self.finish(candidate, dict(feasible=False, fitness=None, objective=None, cases=[], error=f'{type(exc).__name__}: {exc}'), evaluated=False)
                elif phase == 'evaluate':
                    key = candidate['cache_key']
                    if key in self.state['cache']:
                        self.finish(candidate, self.state['cache'][key], cached=True)
                        continue
                    if not candidate.get('evaluation_announced'):
                        candidate['evaluation_announced'] = True
                        self.save()
                        reporting.evaluation_started(self.directory, candidate['id'],
                                                     'initialization' if candidate['initializing'] else candidate['kind'])
                    def on_case(records):
                        candidate['cases'] = records
                        self.save()
                    candidate['result'] = evaluate(candidate['source'], self.task, self.instances, self.config, candidate['cases'], on_case, self.heartbeat)
                    self.save()
                else:
                    raise ValueError(f'Invalid candidate phase: {phase}')
        except BudgetExhausted:
            self.state['status'] = 'budget_exhausted'
        except ResponseExhausted:
            self.state['status'] = 'responses_exhausted'
        except KeyboardInterrupt:
            self.state['status'] = 'interrupted'
        except Exception as exc:
            self.state['status'] = 'error'
            self.state['last_error'] = f'{type(exc).__name__}: {exc}'[:1000]
            raise
        finally:
            self.save()
            atomic_json(self.directory / 'library.json', self.lib.state)
            self.write_evaluations()
            reporting.progress(self.directory, self.state, self.budget, phase=self.state['status'])
        return self.state
