"""SKOPT0 fixed targets; SKOPT1/2 symbolic target selection and skill evolution."""
from dataclasses import dataclass
import json
from random import Random

from .tools.budget import SoftBudget, BudgetExhausted
from .skill_graph import GeneratedSkillLibrary
from .target_proposal import TargetProposal, validate_target_proposal


@dataclass(frozen=True)
class Individual:
    algorithm_id: str
    artifact: object
    attempt: object


def objective(individual):
    score = individual.attempt.train_objective
    return float("inf") if score is None else score


class SKOPTSearch:
    operation_cycle = ("e1", "e2", "m1", "m2")

    def __init__(self, ledger, evaluator, prompts, *, method, population_size=4,
                 selection_num=2, seed=42, checkpoint=None, budget=None):
        if method not in {"SKOPT0", "SKOPT1", "SKOPT2"}:
            raise ValueError("Unknown SKOPT method")
        if population_size < 1 or selection_num < 2:
            raise ValueError("population_size >= 1 and selection_num >= 2 are required")
        self.ledger, self.evaluator, self.prompts = ledger, evaluator, prompts
        self.method, self.population_size, self.selection_num = method, population_size, selection_num
        self.rng = Random(seed)
        self.library = GeneratedSkillLibrary(evaluator.entry_point, evaluator.argument_names)
        self.population = []
        self.operation_cursor = 0
        self.schedule_cursor = 0
        self.pending = None
        self.stalled = 0
        self.last_invalid_response = None
        self.identical_invalid_count = 0
        self.proposal_rejections = []
        self.checkpoint = checkpoint
        self.budget = budget or SoftBudget({"evaluator_calls": evaluator.evaluator_call_limit}, ledger, evaluator)

    def state(self):
        return {k: v for k, v in vars(self).items()
                if k not in {"ledger", "evaluator", "prompts", "checkpoint", "budget"}}

    def restore(self, state):
        if set(state) != set(self.state()):
            raise ValueError("Incompatible search checkpoint fields")
        vars(self).update(state)

    def _save(self):
        if self.checkpoint:
            self.checkpoint()

    def _select(self):
        pool = [x for x in self.population if x.attempt.valid_algorithm] or self.population
        ranked = sorted(pool, key=objective)
        size = len(ranked)
        return self.rng.choices(ranked, weights=[1 / (rank + size) for rank in range(size)], k=1)[0]

    def _fixed_target(self, base):
        root = base.artifact.root_skill_id
        operators = sorted(x for x in base.artifact.skill_ids if x != root)
        nodes = [root] + operators
        schedule = [TargetProposal(base.algorithm_id, "node", (node,), action, None)
                    for action in ("edit_code", "edit_parameter") for node in nodes]
        proposal = schedule[self.schedule_cursor % len(schedule)]
        self.schedule_cursor += 1
        return proposal

    def _prepare(self):
        initializing = len(self.population) < self.population_size
        if self.method == "SKOPT0":
            mode = "fixed_schedule"
            selected = [] if initializing else [self._select()]
            proposal = TargetProposal(None, "new_skill", (), "create", None) if initializing else self._fixed_target(selected[0])
        else:
            mode = "i1" if initializing else self.operation_cycle[self.operation_cursor % len(self.operation_cycle)]
            if not initializing:
                self.operation_cursor += 1
            count = 0 if mode == "i1" else self.selection_num if mode in {"e1", "e2"} else 1
            selected = [self._select() for _ in range(count)]
            proposal = None
        self.pending = dict(mode=mode, selected=selected, proposal=proposal, first_call=len(self.ledger.calls))
        self._save()

    def step(self):
        self.budget.check()
        if self.pending is None:
            self._prepare()
        pending = self.pending
        mode = pending["mode"]
        selected = pending["selected"]
        if pending["proposal"] is None:
            views = [dict(algorithm_id=x.algorithm_id, fitness=x.attempt.train_objective,
                          status="feasible" if x.attempt.feasible else "invalid",
                          graph_outline=self.library.outline(x.artifact)) for x in selected]
            if "proposal_response" not in pending:
                self.budget.check()
                response = self.ledger.complete(self.prompts.target(self.method, mode, views),
                                                phase="target_proposal", operator=mode)
                pending["proposal_response"] = response.content
                self._save()
            self.budget.check()
            try:
                proposal = TargetProposal.from_dict(json.loads(pending["proposal_response"]))
                validate_target_proposal(proposal, views, method=self.method, mode=mode)
            except (KeyError, TypeError, ValueError) as exc:
                self.proposal_rejections.append(dict(llm_call=len(self.ledger.calls), mode=mode, error=str(exc)))
                self.stalled += 1
                self.pending = None
                self._save()
                return None
            pending["proposal"] = proposal
            self._save()
        proposal = pending["proposal"]
        by_id = {x.algorithm_id: x for x in selected}
        base = by_id.get(proposal.base_algorithm_id)
        if "implementation_response" not in pending:
            base_context = [] if base is None else self.library.local_context(base.artifact, proposal.target_ids)
            source_context = []
            if proposal.source:
                donor = by_id[proposal.source.algorithm_id]
                source_context = self.library.local_context(donor.artifact, (proposal.source.skill_id,))
            self.budget.check()
            response = self.ledger.complete(self.prompts.implementation(self.method, proposal, base_context, source_context),
                                            phase="implementation", operator=mode)
            pending["implementation_response"] = response.content
            self._save()
        self.budget.check()
        identifier = f"{self.method}.algorithm.{self.evaluator.calls_used + 1}"
        if "artifact" not in pending:
            try:
                patch = self.library.materialize_model_patch(json.loads(pending["implementation_response"]))
                artifact = self.library.apply_patch(patch, base=base.artifact if base else None,
                                                    algorithm_id=identifier, method=self.method)
                pending["artifact"] = artifact
                pending["source"] = self.library.compile(artifact)
                pending["generation_error"] = None
            except (KeyError, TypeError, ValueError, SyntaxError, AttributeError) as exc:
                pending["artifact"] = None
                pending["source"] = ""
                pending["generation_error"] = f"invalid skill-graph response ({type(exc).__name__}: {exc})"
            self._save()
        self.budget.check()
        metadata = dict(generator_tokens=self.ledger.usage_between(pending["first_call"]),
                        proposal_operator=mode, target=proposal.to_dict(),
                        generation_summary=f"{proposal.action} {proposal.scope}: {', '.join(proposal.target_ids) or 'new'}")
        if pending["generation_error"] is not None:
            attempt = self.evaluator.submit_generation_failure(identifier, reason=pending["generation_error"], **metadata)
            normalized = pending["implementation_response"].strip()
            self.identical_invalid_count = self.identical_invalid_count + 1 if normalized == self.last_invalid_response else 1
            self.last_invalid_response = normalized
        else:
            attempt = self.evaluator.submit(identifier, pending["source"], **metadata)
            self.identical_invalid_count = 0
            self.last_invalid_response = None
            self.population.append(Individual(identifier, pending["artifact"], attempt))
            self.population.sort(key=objective)
            self.population = self.population[:self.population_size]
        self.stalled = 0
        self.pending = None
        self._save()
        return attempt

    def run(self):
        try:
            while True:
                self.budget.check()
                if self.stalled >= max(20, self.population_size * 10):
                    raise RuntimeError("Too many invalid target proposals without an evaluator call")
                if self.identical_invalid_count >= 2:
                    raise RuntimeError("SKOPT implementer returned the same invalid response twice")
                self.step()
        except BudgetExhausted:
            return list(self.population)
