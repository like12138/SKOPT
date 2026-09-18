import time


class BudgetExhausted(Exception):
    pass


class Budget:
    def __init__(self, config, state):
        self.config, self.state = config, state
        self.started = time.monotonic()
        self.previous = state.get('elapsed', 0.0)

    def elapsed(self):
        return self.previous + time.monotonic() - self.started

    def snapshot(self):
        self.state['elapsed'] = self.elapsed()

    def reasons(self):
        used = {'wall_seconds': self.elapsed(), 'evaluations': self.state['evaluations'], 'tokens': self.state['tokens']}
        reasons = [key for key, value in used.items() if self.config[key] is not None and value >= self.config[key]]
        if self.state.get('unknown_usage') and self.config['tokens'] is not None:
            reasons.append('token_usage_unavailable')
        return reasons

    def check(self):
        if self.reasons():
            raise BudgetExhausted(', '.join(self.reasons()))

    def eta(self):
        elapsed = self.elapsed()
        estimates = []
        if self.config['wall_seconds'] is not None:
            estimates.append(max(0, self.config['wall_seconds'] - elapsed))
        for key in ('evaluations', 'tokens'):
            if self.config[key] is not None and self.state[key] > 0:
                estimates.append(max(0, self.config[key] - self.state[key]) * elapsed / self.state[key])
        return min(estimates) if estimates else None
