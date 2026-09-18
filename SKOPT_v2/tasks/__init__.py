from .cvrp import CVRP

TASKS = {'CVRP': CVRP}


def get_task(name):
    if name not in TASKS:
        raise ValueError(f'Unknown task: {name}; register a task adapter in tasks.TASKS')
    return TASKS[name]()
