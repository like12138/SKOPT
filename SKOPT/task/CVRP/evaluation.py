"""Validate explicit-depot routes and score all training instances."""
import math
import numpy as np
from ...tools.evaluation import CaseRecord
from ...tools import runtime_plain, runtime_anytime
from .template import ENTRY_POINT


def validate_routes(instance, routes):
    if not isinstance(routes, (list, tuple, np.ndarray)):
        raise ValueError("Expected a sequence of routes")
    seen, costs = [], []
    for route in routes:
        if not isinstance(route, (list, tuple, np.ndarray)) or len(route) < 3:
            raise ValueError("Each route must be [0, customer, ..., 0]")
        if any(isinstance(x, (bool, np.bool_)) or not isinstance(x, (int, np.integer)) for x in route):
            raise ValueError("Route indices must be integers")
        if route[0] != 0 or route[-1] != 0 or any(x < 1 or x >= len(instance.demands) for x in route[1:-1]):
            raise ValueError("Invalid depot placement or customer index")
        if math.fsum(float(instance.demands[x]) for x in route[1:-1]) > instance.capacity + 1e-8:
            raise ValueError("Route exceeds capacity")
        seen.extend(int(x) for x in route[1:-1])
        costs.extend(float(instance.distance_matrix[a, b]) for a, b in zip(route, route[1:]))
    if sorted(seen) != list(range(1, len(instance.demands))):
        raise ValueError("Every customer must appear exactly once")
    cost = math.fsum(costs)
    if not math.isfinite(cost):
        raise ValueError("Non-finite route cost")
    return cost


def evaluate(source, instances, *, runtime, seed, timeout=None):
    records = []
    for instance in instances:
        args = (instance.distance_matrix.copy(), instance.demands.copy(), instance.capacity)
        if runtime == "plain":
            result = runtime_plain.execute(source, ENTRY_POINT, args, seed)
        elif runtime == "anytime":
            result = runtime_anytime.execute(source, ENTRY_POINT, args, seed, timeout)
        else:
            raise ValueError("Unknown runtime")
        valid, errors = [], list(result.errors)
        if result.status == "ok":
            choices = [("returned", result.returned)]
            if runtime == "anytime" and result.published is not None:
                choices.append(("incumbent", result.published))
        elif result.status == "timeout":
            choices = [("incumbent", result.published)]
        else:
            choices = []
        for label, routes in choices:
            try:
                cost = validate_routes(instance, routes)
                valid.append((cost, tuple(tuple(int(x) for x in route) for route in routes)))
            except (TypeError, ValueError, IndexError, OverflowError) as exc:
                errors.append(f"{label}: {exc}")
        if valid:
            cost, routes = min(valid, key=lambda x: x[0])
            status = "truncated" if result.status == "timeout" else "ok"
            records.append(CaseRecord(instance.name, seed, status, True, cost, result.elapsed,
                                      result.errors if status == "truncated" else (), routes))
        else:
            status = "infeasible" if result.status == "ok" else result.status
            records.append(CaseRecord(instance.name, seed, status, False, None, result.elapsed, tuple(errors)))
    return tuple(records)
