"""Shared execution environment and child-process transport."""
import itertools
import math
import multiprocessing as mp
import os
import random
import time
from dataclasses import dataclass

import numpy as np


@dataclass
class ExecutionResult:
    status: str
    returned: object = None
    published: object = None
    elapsed: float = 0.0
    errors: tuple = ()


def namespace(seed):
    random.seed(seed)
    np.random.seed(seed)
    return {"np": np, "rng": np.random.default_rng(seed), "math": math,
            "random": random, "itertools": itertools, "time": time}


def run_process(worker, source, entry_point, args, seed, timeout=None):
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    process = ctx.Process(target=worker, args=(child, source, entry_point, args, seed), daemon=True)
    started = time.monotonic()
    deadline = None if timeout is None else started + timeout
    result = ExecutionResult("worker_crash", errors=("worker exited without a result",))
    published = None
    old_seed = os.environ.get("PYTHONHASHSEED")
    os.environ["PYTHONHASHSEED"] = str(seed)
    try:
        try:
            process.start()
        finally:
            if old_seed is None:
                os.environ.pop("PYTHONHASHSEED", None)
            else:
                os.environ["PYTHONHASHSEED"] = old_seed
        child.close()
        while True:
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                result = ExecutionResult("timeout", errors=("per-instance time limit reached",))
                break
            wait = 0.05 if remaining is None else min(0.05, remaining)
            if parent.poll(wait):
                try:
                    kind, payload = parent.recv()
                except (EOFError, OSError):
                    break
                if kind == "final":
                    result = payload
                    break
                if kind == "incumbent":
                    published = payload
            elif not process.is_alive():
                break
    finally:
        child.close()
        parent.close()
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(2)
            if process.is_alive():
                process.kill()
                process.join()
            process.close()
    result.published = published
    result.elapsed = time.monotonic() - started
    return result
