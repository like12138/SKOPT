import json
import os
import math
from pathlib import Path

DEFAULT = Path(__file__).with_name('default.json')


def load(path=None, overrides=None):
    config = json.loads(DEFAULT.read_text(encoding='utf-8'))
    for key in ('data', 'results'):
        config[key] = str((DEFAULT.parent / config[key]).resolve())
    if path:
        path = Path(path).resolve()
        custom = json.loads(path.read_text(encoding='utf-8'))
        for key in ('data', 'results'):
            if key in custom:
                custom[key] = str((path.parent / custom[key]).resolve())
        unknown = set(custom) - set(config)
        if unknown:
            raise ValueError(f'Unknown configuration fields: {sorted(unknown)}')
        config.update(custom)
    config['model'] = os.getenv('SKOPT_MODEL', config['model'])
    config['endpoint'] = os.getenv('SKOPT_API_ENDPOINT', config['endpoint'])
    config.update({k: v for k, v in (overrides or {}).items() if v is not None})
    validate(config)
    return config


def validate(c):
    from ..tasks import get_task
    get_task(c['task'])
    if c['runtime'] not in ('plain', 'anytime'):
        raise ValueError('Unsupported runtime')
    if c['sampling'] not in ('node', 'edge'):
        raise ValueError('sampling must be node or edge')
    for key in ('initial_algorithms', 'max_depth', 'max_names', 'max_children', 'evaluation_seconds', 'startup_seconds', 'api_timeout', 'temperature'):
        if type(c[key]) not in (int, float) or not math.isfinite(c[key]) or c[key] <= 0:
            raise ValueError(f'{key} must be positive')
    for key in ('initial_algorithms', 'max_depth', 'max_names', 'max_children', 'seed', 'repair_retries'):
        if type(c[key]) is not int or c[key] < 0:
            raise ValueError(f'{key} must be a nonnegative integer')
    for key in ('evaluations', 'wall_seconds', 'tokens'):
        if c[key] is not None and (type(c[key]) not in (int, float) or not math.isfinite(c[key]) or c[key] <= 0):
            raise ValueError(f'{key} must be positive or null')
    for key in ('evaluations', 'tokens'):
        if c[key] is not None and type(c[key]) is not int:
            raise ValueError(f'{key} must be an integer or null')
    if all(c[k] is None for k in ('evaluations', 'wall_seconds', 'tokens')):
        raise ValueError('Enable at least one experiment budget')
    if c['api_max_retries'] is not None and (type(c['api_max_retries']) is not int or c['api_max_retries'] < 0):
        raise ValueError('api_max_retries must be nonnegative or null')
    if type(c['exploration']) not in (int, float) or not math.isfinite(c['exploration']) or c['exploration'] < 0:
        raise ValueError('exploration must be nonnegative')
