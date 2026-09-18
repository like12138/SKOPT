import hashlib
import math
import ast
from .runtime import execute


def cache_key(source, config, data_fingerprint):
    import json
    contract = {k: config[k] for k in ('runtime', 'seed', 'evaluation_seconds', 'startup_seconds', 'task')}
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                node.body.pop(0)
    normalized = ast.dump(tree, include_attributes=False)
    return hashlib.sha256((normalized + data_fingerprint + json.dumps(contract, sort_keys=True)).encode()).hexdigest()


def evaluate(source, task, instances, config, completed=None, on_case=None, heartbeat=None):
    records = list(completed or [])
    seconds = config['evaluation_seconds'] / len(instances)
    for index in range(len(records), len(instances)):
        result = execute(source, task, instances[index], config, (config['seed'] + index * 1009) % 2**32, seconds, heartbeat=heartbeat)
        records.append(result)
        if on_case:
            on_case(records)
    feasible = all(r['feasible'] for r in records)
    objective = math.fsum(r['cost'] for r in records) / len(records) if feasible else None
    errors = [e for r in records if not r['feasible'] for e in r['errors']]
    return dict(feasible=feasible, objective=objective, fitness=-objective if feasible else None,
                cases=records, error='' if feasible else (errors[0] if errors else 'No feasible solution'))
