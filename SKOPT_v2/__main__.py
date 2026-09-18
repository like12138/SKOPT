import argparse
import json
from pathlib import Path
from .config import load
from .engine import Engine
from .tasks import get_task
from .tools import reporting


def main(argv=None):
    parser = argparse.ArgumentParser(description='SKOPT_v2 skill-library algorithm design')
    parser.add_argument('--config')
    parser.add_argument('--resume')
    parser.add_argument('--responses', help='Offline JSON response array; no endpoint calls')
    parser.add_argument('--validate', action='store_true')
    parser.add_argument('--execute-llm', action='store_true', help='Enable actual endpoint calls')
    parser.add_argument('--runtime', choices=['plain', 'anytime'])
    parser.add_argument('--sampling', choices=['node', 'edge'])
    for key in ('initial_algorithms', 'max_depth', 'max_names', 'max_children', 'evaluations', 'tokens', 'seed', 'repair_retries', 'api_max_retries'):
        parser.add_argument('--' + key.replace('_', '-'), type=int)
    for key in ('wall_seconds', 'evaluation_seconds', 'api_timeout', 'exploration', 'temperature'):
        parser.add_argument('--' + key.replace('_', '-'), type=float)
    for key in ('model', 'endpoint', 'data', 'results'):
        parser.add_argument('--' + key, type=str)
    args = parser.parse_args(argv)
    controls = {'config', 'resume', 'responses', 'validate', 'execute_llm'}
    overrides = {k: v for k, v in vars(args).items() if k not in controls and v is not None}
    for key in ('data', 'results'):
        if key in overrides:
            overrides[key] = str(Path(overrides[key]).resolve())
    if args.resume and (overrides or args.config):
        parser.error('Resume uses saved configuration; do not supply configuration overrides')
    if args.resume:
        from .tools.persistence import load_checkpoint
        config = load_checkpoint(args.resume)['config']
    else:
        config = load(args.config, overrides)
    if args.validate:
        instances = get_task(config['task']).load(config['data'])
        print(json.dumps({'config': config, 'validation_instances': len(instances), 'seconds_per_instance': config['evaluation_seconds'] / len(instances)}, ensure_ascii=False, indent=2))
        return 0
    if not args.responses and not args.execute_llm:
        parser.error('Choose --responses FILE or --execute-llm')
    if args.responses and args.execute_llm:
        parser.error('--responses and --execute-llm are mutually exclusive')
    engine = Engine(config, resume=args.resume, responses=args.responses)
    engine.run()
    reporting.emit(engine.directory, f'Results: {engine.directory}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
