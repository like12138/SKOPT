import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
from .prompts import template_files


REPLACE_ATTEMPTS = 10
REPLACE_INITIAL_DELAY = 0.01
REPLACE_MAX_DELAY = 0.25


def atomic_json(path, value):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name + '.', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(REPLACE_ATTEMPTS):
            try:
                os.replace(temporary, path)
                temporary = None
                return
            except PermissionError:
                if attempt + 1 == REPLACE_ATTEMPTS:
                    raise
                time.sleep(min(REPLACE_INITIAL_DELAY * (2 ** attempt), REPLACE_MAX_DELAY))
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                # Preserve the original write/replace error. An external lock can
                # temporarily prevent cleanup just as it can prevent replacement.
                pass


def fingerprints(config):
    paths = [Path(config['data'])] + template_files()
    hashes = {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    return hashes


def tuple_state(value):
    return tuple(tuple_state(v) for v in value) if isinstance(value, list) else value


def load_checkpoint(directory):
    state = json.loads((Path(directory) / 'checkpoint.json').read_text(encoding='utf-8'))
    if state.get('schema') != 'skopt-v2-2':
        raise ValueError('Unsupported checkpoint schema')
    if state['fingerprints'] != fingerprints(state['config']):
        raise ValueError('Dataset or prompt changed since checkpoint; start a new run for the changed prompt layout')
    return state
