"""Publish snapshots and stop a solver at its per-instance deadline."""
import copy
import traceback
from .runtime import ExecutionResult, namespace, run_process


class Incumbent:
    def __init__(self, connection):
        self._connection = connection
        self._solution = None

    @property
    def solution(self):
        return copy.deepcopy(self._solution)

    @solution.setter
    def solution(self, value):
        self._solution = copy.deepcopy(value)
        self._connection.send(("incumbent", self._solution))


def _worker(connection, source, entry_point, args, seed):
    try:
        env = namespace(seed)
        exec(compile(source, "<skopt-anytime>", "exec"), env)
        result = ExecutionResult("ok", returned=env[entry_point](*args, Incumbent(connection)))
    except BaseException as exc:
        result = ExecutionResult("error", errors=(f"{type(exc).__name__}: {exc}", traceback.format_exc(limit=5)))
    try:
        connection.send(("final", result))
    finally:
        connection.close()


def execute(source, entry_point, args, seed, timeout):
    return run_process(_worker, source, entry_point, args, seed, timeout)
