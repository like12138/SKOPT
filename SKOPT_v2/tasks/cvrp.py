import json
import math
from pathlib import Path
import numpy as np


class CVRP:
    entry = 'solve_cvrp'

    def signature(self, runtime):
        extra = ', incumbent' if runtime == 'anytime' else ''
        return f'solve_cvrp(distance_matrix, demands, capacity{extra})'

    def output(self, runtime):
        return 'Complete feasible routes as list[list[int]], with depot 0 at both endpoints of every route'

    def return_expression(self, runtime):
        return 'routes'

    def load(self, path):
        raw = json.loads(Path(path).read_text(encoding='utf-8'))
        rows = raw.get('instances') if isinstance(raw, dict) else raw
        if not isinstance(rows, list) or not rows:
            raise ValueError('Expected a nonempty validation dataset')
        result = []
        for i, row in enumerate(rows):
            matrix = np.asarray(row['distance_matrix'], dtype=float)
            demands = np.asarray(row['demands'], dtype=float)
            capacity = float(row['capacity'])
            if demands.ndim != 1 or not len(demands) or matrix.shape != (len(demands), len(demands)):
                raise ValueError(f'Instance {i}: invalid dimensions')
            if not np.isfinite(matrix).all() or (matrix < 0).any() or not np.allclose(matrix, matrix.T) or not np.allclose(np.diag(matrix), 0):
                raise ValueError(f'Instance {i}: invalid distance matrix')
            if not math.isfinite(capacity) or capacity <= 0 or not np.isfinite(demands).all() or demands[0] != 0 or (demands[1:] <= 0).any() or (demands > capacity).any():
                raise ValueError(f'Instance {i}: invalid demands/capacity')
            result.append(dict(name=str(row.get('name', i)), distance_matrix=matrix, demands=demands, capacity=capacity))
        return result

    def arguments(self, instance):
        return (instance['distance_matrix'].copy(), instance['demands'].copy(), instance['capacity'])

    def validate(self, instance, routes):
        if not isinstance(routes, (list, tuple, np.ndarray)):
            raise ValueError('Expected routes')
        seen, costs = [], []
        n = len(instance['demands'])
        for route in routes:
            if not isinstance(route, (list, tuple, np.ndarray)) or len(route) < 3:
                raise ValueError('Route must be [0, customer, ..., 0]')
            if any(isinstance(x, (bool, np.bool_)) or not isinstance(x, (int, np.integer)) for x in route):
                raise ValueError('Customer indices must be integers')
            if route[0] != 0 or route[-1] != 0 or any(x < 1 or x >= n for x in route[1:-1]):
                raise ValueError('Invalid depot or customer index')
            if math.fsum(instance['demands'][x] for x in route[1:-1]) > instance['capacity'] + 1e-8:
                raise ValueError('Capacity exceeded')
            seen.extend(int(x) for x in route[1:-1])
            costs.extend(float(instance['distance_matrix'][a, b]) for a, b in zip(route, route[1:]))
        if sorted(seen) != list(range(1, n)):
            raise ValueError('Every customer must appear exactly once')
        cost = math.fsum(costs)
        if not math.isfinite(cost):
            raise ValueError('Nonfinite cost')
        return cost
