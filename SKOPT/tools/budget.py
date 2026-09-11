"""Soft experiment limits, checked only between completed operations."""
import time


class BudgetExhausted(Exception):
    pass


class SoftBudget:
    def __init__(self, config, ledger, evaluator, *, elapsed_seconds=0.0, clock=None):
        self.limits = {key: config.get(key) for key in ("wall_time_seconds", "total_tokens", "evaluator_calls")}
        self.ledger, self.evaluator = ledger, evaluator
        self.clock = clock or time.monotonic
        self.started = self.clock()
        self.elapsed_before = elapsed_seconds
        self.stop_reasons = []

    def snapshot(self):
        known_tokens, unknown = 0, 0
        for call in self.ledger.calls:
            usage = call.usage
            total = usage.total_tokens
            if total is None and usage.input_tokens is not None and usage.output_tokens is not None:
                total = usage.input_tokens + usage.output_tokens
            if type(total) is not int or total < 0:
                unknown += 1
            else:
                known_tokens += total
        used = dict(wall_time_seconds=self.elapsed_before + self.clock() - self.started,
                    total_tokens=None if unknown else known_tokens,
                    evaluator_calls=self.evaluator.calls_used)
        return dict(limits=self.limits, used=used, known_total_tokens=known_tokens,
                    unknown_usage_calls=unknown, stop_reasons=list(self.stop_reasons))

    def check(self):
        state = self.snapshot()
        reasons = [key for key, limit in self.limits.items()
                   if limit is not None and state["used"][key] is not None and state["used"][key] >= limit]
        if self.limits["total_tokens"] is not None and state["unknown_usage_calls"]:
            reasons.append("token_usage_unavailable")
        if reasons:
            self.stop_reasons = reasons
            raise BudgetExhausted(", ".join(reasons))
