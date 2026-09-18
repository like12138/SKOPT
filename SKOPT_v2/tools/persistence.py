import hashlib
import json
import os
from pathlib import Path
from .prompts import template_files


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def fingerprints(config):
    paths = [Path(config['data'])] + template_files()
    hashes = {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    return hashes


def tuple_state(value):
    return tuple(tuple_state(v) for v in value) if isinstance(value, list) else value


def load_checkpoint(directory):
    state = json.loads((Path(directory) / 'checkpoint.json').read_text(encoding='utf-8'))
    if state.get('schema') != 'skopt-v2-1':
        raise ValueError('Unsupported checkpoint schema')
    if state['fingerprints'] != fingerprints(state['config']):
        raise ValueError('Dataset or prompt changed since checkpoint; start a new run for the changed prompt layout')
    return state
