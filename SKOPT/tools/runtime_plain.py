"""Return-only execution with no solver timeout and no incumbent object."""
import traceback
from .runtime import ExecutionResult, namespace, run_process


def _worker(connection, source, entry_point, args, seed):
    try:
        env = namespace(seed)
        exec(compile(source, "<skopt-plain>", "exec"), env)
        result = ExecutionResult("ok", returned=env[entry_point](*args))
    except BaseException as exc:
        result = ExecutionResult("error", errors=(f"{type(exc).__name__}: {exc}", traceback.format_exc(limit=5)))
    try:
        connection.send(("final", result))
    finally:
        connection.close()


def execute(source, entry_point, args, seed):
    return run_process(_worker, source, entry_point, args, seed)
