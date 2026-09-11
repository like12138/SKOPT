"""Small configuration loader; no method registry or legacy experiment adapter."""
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
METHODS = ("SKOPT0", "SKOPT1", "SKOPT2")


def load_config(path=None, **overrides):
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    task = json.loads((ROOT / "task/CVRP/config.json").read_text(encoding="utf-8"))
    task["data_path"] = str((ROOT / "task/CVRP" / task["data_path"]).resolve())
    config.update(task)
    if path:
        custom_path = Path(path).resolve()
        custom = json.loads(custom_path.read_text(encoding="utf-8"))
        unknown = custom.keys() - config.keys()
        if unknown:
            raise ValueError(f"Unknown configuration fields: {sorted(unknown)}")
        if "data_path" in custom:
            custom["data_path"] = str((custom_path.parent / custom["data_path"]).resolve())
        config.update(custom)
    config.update({key: value for key, value in overrides.items() if value is not None})
    config["llm_model"] = config["llm_model"] or os.environ.get("SKOPT_MODEL")
    config["api_endpoint"] = config["api_endpoint"] or os.environ.get("SKOPT_API_ENDPOINT")
    config["data_path"] = str(Path(config["data_path"]).resolve())
    if config["runtime"] == "plain":
        config["solver_timeout_seconds"] = None
    validate_config(config)
    return config


def validate_config(config):
    if config["task"] != "CVRP" or config["method"] not in METHODS:
        raise ValueError("Expected task CVRP and method SKOPT0, SKOPT1 or SKOPT2")
    if config["runtime"] not in ("plain", "anytime"):
        raise ValueError("runtime must be plain or anytime")
    for key in ("population_size", "selection_num"):
        if type(config[key]) is not int or config[key] < 1:
            raise ValueError(f"{key} must be a positive integer")
    for key in ("total_tokens", "evaluator_calls"):
        limit = config.get(key)
        if limit is not None and (type(limit) is not int or limit <= 0):
            raise ValueError(f"{key} must be a positive integer or null")
    limit = config.get("wall_time_seconds")
    if limit is not None and (type(limit) not in (int, float) or not math.isfinite(limit) or limit <= 0):
        raise ValueError("wall_time_seconds must be positive and finite or null")
    if all(config.get(key) is None for key in ("wall_time_seconds", "total_tokens", "evaluator_calls")):
        raise ValueError("Set at least one experiment budget")
    if config["selection_num"] < 2:
        raise ValueError("selection_num must be at least 2 for e1/e2")
    if type(config["seed"]) is not int or not 0 <= config["seed"] < 2**32:
        raise ValueError("seed must be an integer in [0, 2**32)")
    if config["record_level"] not in ("default", "detail"):
        raise ValueError("record_level must be default or detail")
    times = [config["api_timeout_seconds"]]
    if config["runtime"] == "anytime":
        times.append(config["solver_timeout_seconds"])
    elif config["solver_timeout_seconds"] is not None:
        raise ValueError("plain runtime has no solver timeout")
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in times):
        raise ValueError("Timeouts must be positive finite numbers")
