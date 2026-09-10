"""Read BEAM-format CVRP data without importing BEAM."""
import json
import math
from dataclasses import dataclass
from pathlib import Path
import numpy as np


@dataclass
class Instance:
    name: str
    distance_matrix: np.ndarray
    demands: np.ndarray
    capacity: float
    reference_cost: float | None = None


def load_instances(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = raw.get("instances") if isinstance(raw, dict) else raw
    if not isinstance(rows, list) or not rows:
        raise ValueError("Dataset must contain a nonempty instances list")
    instances = []
    for index, row in enumerate(rows):
        matrix = np.array(row["distance_matrix"], dtype=float, copy=True)
        demands = np.array(row["demands"], dtype=float, copy=True)
        capacity = float(row["capacity"])
        if demands.ndim != 1 or len(demands) < 1 or matrix.shape != (len(demands), len(demands)):
            raise ValueError(f"Instance {index}: invalid matrix/demand shape")
        if (not np.isfinite(matrix).all() or (matrix < 0).any()
                or not np.allclose(matrix, matrix.T) or not np.allclose(np.diag(matrix), 0)):
            raise ValueError(f"Instance {index}: expected symmetric finite nonnegative costs and zero diagonal")
        if (not math.isfinite(capacity) or capacity <= 0 or not np.isfinite(demands).all()
                or demands[0] != 0 or (demands[1:] <= 0).any() or (demands > capacity).any()):
            raise ValueError(f"Instance {index}: invalid demands/capacity")
        reference = row.get("reference_cost")
        if reference is not None:
            reference = float(reference)
            if not math.isfinite(reference) or reference <= 0:
                raise ValueError("reference_cost must be positive and finite when provided")
        instances.append(Instance(str(row.get("name", index)), matrix, demands, capacity, reference))
    return tuple(instances)
