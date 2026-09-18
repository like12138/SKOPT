"""Spawned solver processes with a ready handshake and validated best snapshots.

Process isolation and AST restrictions are not an operating-system sandbox.
"""
import collections
import copy
import functools
import heapq
import bisect
import io
import itertools
import json
import math
import multiprocessing as mp
import random
import time
from contextlib import redirect_stdout, redirect_stderr
import numpy as np


class BoundedOutput(io.StringIO):
    def write(self, text):
        return super().write(text[:max(0, 8192 - self.tell())])


def primitive(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError('Solver output must be JSON-serializable')


def send(connection, kind, **payload):
    connection.send_bytes(json.dumps({'kind': kind, **payload}, default=primitive, allow_nan=False).encode())


class Incumbent:
    def __init__(self, connection, seconds):
        self._connection = connection
        self._solution = None
        self.time_limit = seconds

    @property
    def solution(self):
        return copy.deepcopy(self._solution)

    @solution.setter
    def solution(self, routes):
        self._solution = copy.deepcopy(routes)
        send(self._connection, 'solution', routes=self._solution)

    def submit(self, routes):
        self.solution = routes


def worker(connection, source, entry, args, mode, seed, seconds):
    output = BoundedOutput()
    try:
        random.seed(seed)
        np.random.seed(seed % 2**32)
        env = dict(np=np, rng=np.random.default_rng(seed), math=math, random=random, time=time,
                   itertools=itertools, collections=collections, heapq=heapq, functools=functools, bisect=bisect)
        send(connection, 'ready', started=time.monotonic())
        with redirect_stdout(output), redirect_stderr(output):
            exec(compile(source, '<generated-solver>', 'exec'), env)
            if mode == 'anytime':
                args = (*args, Incumbent(connection, seconds))
            routes = env[entry](*args)
        send(connection, 'returned', routes=routes, output=output.getvalue())
    except BaseException as exc:
        try:
            send(connection, 'error', error=f'{type(exc).__name__}: {exc}'[:1000], output=output.getvalue())
        except (OSError, ValueError, TypeError):
            pass
    finally:
        connection.close()


def execute(source, task, instance, config, seed, seconds, heartbeat=None):
    ctx = mp.get_context('spawn')
    parent, child = ctx.Pipe(duplex=False)
    process = ctx.Process(target=worker, args=(child, source, task.entry, task.arguments(instance), config['runtime'], seed, seconds), daemon=True)
    wall_start = time.monotonic()
    deadline = wall_start + config['startup_seconds']
    started, best, cost = None, None, None
    status, errors, output = 'worker_crash', [], ''
    submissions = 0
    last_heartbeat = wall_start
    try:
        process.start()
        child.close()
        while True:
            if heartbeat and time.monotonic() - last_heartbeat >= 15:
                heartbeat(f'evaluating {instance["name"]}')
                last_heartbeat = time.monotonic()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                status = 'timeout' if started is not None else 'startup_timeout'
                errors.append(status)
                break
            if parent.poll(min(remaining, 0.05)):
                try:
                    message = json.loads(parent.recv_bytes(16 * 1024 * 1024))
                except (EOFError, OSError, ValueError) as exc:
                    errors.append(f'Worker transport: {type(exc).__name__}')
                    break
                kind = message['kind']
                if kind == 'ready':
                    started = message['started']
                    deadline = started + seconds
                    continue
                if kind in ('solution', 'returned'):
                    submissions += 1
                    try:
                        candidate_cost = task.validate(instance, message.get('routes'))
                        if cost is None or candidate_cost < cost:
                            cost, best = candidate_cost, message['routes']
                    except (TypeError, ValueError, IndexError, OverflowError) as exc:
                        if len(errors) < 8:
                            errors.append(str(exc)[:300])
                if kind in ('returned', 'error'):
                    status = 'ok' if kind == 'returned' else 'error'
                    output = message.get('output', '')
                    if kind == 'error':
                        errors.append(message['error'])
                    break
            elif not process.is_alive():
                errors.append('Worker exited without a result')
                break
    finally:
        parent.close()
        child.close()
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(2)
            if process.is_alive():
                process.kill()
                process.join()
            process.close()
    elapsed = time.monotonic() - wall_start
    valid = cost is not None
    return dict(name=instance['name'], feasible=valid, cost=cost, routes=best, status=status,
                errors=errors, output=output, elapsed=elapsed, solve_seconds=None if started is None else min(seconds, time.monotonic() - started),
                time_limit=seconds, seed=seed, submissions=submissions)
