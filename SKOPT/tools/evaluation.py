"""Candidate accounting independent of the optimization task."""
from dataclasses import asdict, dataclass
from statistics import mean
from .code import normalize_source, validate_source


@dataclass(frozen=True)
class CaseRecord:
    instance: str
    seed: int
    status: str
    feasible: bool
    cost: float | None
    runtime_seconds: float
    errors: tuple = ()
    routes: tuple | None = None


@dataclass(frozen=True)
class CandidateAttempt:
    candidate_id: str
    evaluator_call: int
    compile_success: bool
    runtime_success: bool
    feasible: bool
    train_objective: float | None
    records: tuple
    source: str
    generator_tokens: dict
    proposal_operator: str | None = None
    target: dict | None = None
    generation_summary: str | None = None
    failure_reason: str | None = None

    @property
    def valid_algorithm(self):
        return self.compile_success and self.runtime_success and self.feasible

    def to_dict(self, include_routes=True):
        value = asdict(self)
        if not include_routes:
            for record in value["records"]:
                record.pop("routes", None)
        value["valid_algorithm"] = self.valid_algorithm
        return value


class TrainEvaluator:
    def __init__(self, evaluate, entry_point, argument_names, evaluator_call_limit, verbose=True):
        self.evaluate = evaluate
        self.entry_point, self.argument_names = entry_point, tuple(argument_names)
        self.evaluator_call_limit = evaluator_call_limit
        self.verbose = verbose
        self.attempts = []

    @property
    def calls_used(self):
        return len(self.attempts)

    def _record(self, candidate_id, source, compiled, records, reason, metadata):
        if self.evaluator_call_limit is not None and self.calls_used >= self.evaluator_call_limit:
            raise RuntimeError("evaluator-call budget exhausted")
        ran = compiled and bool(records) and all(x.status in {"ok", "infeasible", "truncated"} for x in records)
        feasible = ran and all(x.feasible for x in records)
        cost = mean(x.cost for x in records) if feasible else None
        attempt = CandidateAttempt(candidate_id, self.calls_used + 1, compiled, ran, feasible,
                                   cost, tuple(records), source, failure_reason=reason, **metadata)
        self.attempts.append(attempt)
        if self.verbose:
            print(f"[{attempt.evaluator_call}/{self.evaluator_call_limit}] {candidate_id}: "
                  f"cost={cost} {reason or ('feasible' if feasible else 'failed')}", flush=True)
        return attempt

    def submit(self, candidate_id, source, **metadata):
        if self.evaluator_call_limit is not None and self.calls_used >= self.evaluator_call_limit:
            raise RuntimeError("evaluator-call budget exhausted")
        try:
            source = normalize_source(source)
            validate_source(source, self.entry_point, self.argument_names)
        except (SyntaxError, ValueError, TypeError) as exc:
            return self._record(candidate_id, source, False, (), f"compile_failure: {exc}", metadata)
        records = self.evaluate(source)
        return self._record(candidate_id, source, True, records, None, metadata)

    def submit_generation_failure(self, candidate_id, *, reason, **metadata):
        return self._record(candidate_id, "", False, (), f"generation_failure: {reason}", metadata)

    def anytime_curve(self):
        best, curve = None, []
        for attempt in self.attempts:
            if attempt.train_objective is not None:
                best = attempt.train_objective if best is None else min(best, attempt.train_objective)
            curve.append(dict(evaluator_call=attempt.evaluator_call, best_train_objective=best))
        return curve

    def summary(self):
        count = self.calls_used
        compiled = sum(x.compile_success for x in self.attempts)
        ran = sum(x.runtime_success for x in self.attempts)
        valid = sum(x.valid_algorithm for x in self.attempts)
        return dict(submitted=count, valid_algorithms=valid,
                    compile_success_rate=compiled / count if count else None,
                    runtime_success_rate_overall=ran / count if count else None,
                    runtime_success_rate_given_compile=ran / compiled if compiled else None,
                    feasible_algorithm_rate=valid / count if count else None,
                    truncated_algorithm_rate=sum(any(r.status == "truncated" for r in a.records)
                                                 for a in self.attempts) / count if count else None,
                    best_train_objective=min((a.train_objective for a in self.attempts
                                              if a.train_objective is not None), default=None))
