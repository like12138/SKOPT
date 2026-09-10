"""Task contract and signatures only; no seed solver is supplied to the search."""
from pathlib import Path
from ...prompts import ROOT as COMMON_ROOT, render

ROOT = Path(__file__).resolve().parent
ENTRY_POINT = "solve_cvrp"


def argument_names(runtime):
    names = ("distance_matrix", "demands", "capacity")
    if runtime == "anytime":
        return names + ("incumbent",)
    if runtime != "plain":
        raise ValueError("Unknown runtime")
    return names


def task_contract(runtime, timeout=None):
    argument_names(runtime)
    description = (ROOT / "prompt/description.txt").read_text(encoding="utf-8")
    mode = (ROOT / "prompt" / f"{runtime}.txt").read_text(encoding="utf-8")
    env = (COMMON_ROOT / "common_prompt/execution_environment.txt").read_text(encoding="utf-8")
    return "\n\n".join((description, render(mode, solver_timeout_seconds=timeout), env))
