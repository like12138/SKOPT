"""Run SKOPT or validate an experiment without calling an LLM."""
import argparse
import json
import os
from pathlib import Path

from .config import METHODS, load_config, validate_config
from .task.CVRP.data import load_instances
from .task.CVRP.run import run_experiment
from .task.CVRP.template import ENTRY_POINT, argument_names, task_contract
from .prompts import Prompts
from .tools.llm import OpenAICompatibleBackend, ScriptedLLMBackend
from .tools.results import read_checkpoint


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--task", choices=["CVRP"])
    parser.add_argument("--method", choices=METHODS)
    parser.add_argument("--runtime", choices=["plain", "anytime"])
    parser.add_argument("--data", dest="data_path", type=Path)
    parser.add_argument("--solver-timeout", dest="solver_timeout_seconds", type=float)
    parser.add_argument("--evaluator-calls", type=int)
    parser.add_argument("--wall-time-seconds", type=float, help="Soft total runtime limit, including LLM waits")
    parser.add_argument("--total-tokens", type=int, help="Soft total input/output token limit")
    parser.add_argument("--pop-size", dest="population_size", type=int)
    parser.add_argument("--selection-num", type=int)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--record-level", choices=["default", "detail"])
    parser.add_argument("--llm-model")
    parser.add_argument("--api-endpoint")
    parser.add_argument("--api-key-env")
    parser.add_argument("--api-timeout", dest="api_timeout_seconds", type=float)
    parser.add_argument("--resume", type=Path, help="Continue an existing result directory using its saved configuration")
    parser.add_argument("--validate", action="store_true", help="Read data and contracts without LLM calls")
    parser.add_argument("--execute-llm", action="store_true")
    parser.add_argument("--responses", type=Path, help="Offline JSON array of scripted LLM responses")
    args = parser.parse_args(argv)
    overrides = {k: v for k, v in vars(args).items() if k not in
                 {"config", "resume", "validate", "execute_llm", "responses"} and v is not None}
    if args.resume:
        if args.config or overrides:
            parser.error("--resume reads saved settings; omit configuration overrides")
        payload = read_checkpoint(args.resume)
        config = payload["identity"]["config"]
        validate_config(config)
    else:
        payload = None
        config = load_config(args.config, **overrides)
    if args.validate:
        instances = load_instances(config["data_path"])
        Prompts(task_contract(config["runtime"], config["solver_timeout_seconds"]), ENTRY_POINT)
        print(json.dumps(dict(config=config, instances=[x.name for x in instances],
                              entry_point=ENTRY_POINT, arguments=argument_names(config["runtime"])), indent=2))
        return
    if args.responses:
        if args.execute_llm:
            parser.error("Choose --responses or --execute-llm")
        responses = json.loads(args.responses.read_text(encoding="utf-8"))
        if not isinstance(responses, list):
            parser.error("--responses must contain a JSON array")
        if payload:
            responses = responses[len(payload["llm_calls"]):]
        else:
            config["llm_model"] = "scripted"
        backend = ScriptedLLMBackend(responses)
    elif args.execute_llm:
        backend = OpenAICompatibleBackend(endpoint=config["api_endpoint"],
            api_key=os.environ.get(config["api_key_env"]), model=config["llm_model"], timeout=config["api_timeout_seconds"])
    else:
        parser.error("Use --validate, --responses FILE, or --execute-llm")
    return run_experiment(config, backend, resume=args.resume)


if __name__ == "__main__":
    main()
