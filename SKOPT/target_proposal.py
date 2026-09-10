"""Symbolic targets and method-specific checks before source disclosure."""
from dataclasses import asdict, dataclass

SCOPES = {"root", "node", "subgraph", "edge", "new_skill"}
ACTIONS = {
    "SKOPT0": {"create", "edit_code", "edit_parameter", "replace"},
    "SKOPT1": {"create", "edit_code", "edit_parameter", "replace", "add", "remove"},
    "SKOPT2": {"create", "edit_code", "edit_parameter", "replace", "add", "remove",
               "split", "merge", "extract", "inline", "change_dependency"},
}


@dataclass(frozen=True)
class SourceReference:
    algorithm_id: str
    skill_id: str


@dataclass(frozen=True)
class TargetProposal:
    base_algorithm_id: str | None
    scope: str
    target_ids: tuple[str, ...]
    action: str
    source: SourceReference | None

    @classmethod
    def from_dict(cls, raw):
        if not isinstance(raw, dict) or set(raw) != {"base_algorithm_id", "scope", "target_ids", "action", "source"}:
            raise ValueError("Invalid target proposal fields")
        if raw["base_algorithm_id"] is not None and not isinstance(raw["base_algorithm_id"], str):
            raise ValueError("base_algorithm_id must be a string or null")
        if not isinstance(raw["scope"], str) or not isinstance(raw["action"], str):
            raise ValueError("scope/action must be strings")
        targets = raw["target_ids"]
        if not isinstance(targets, list) or any(not isinstance(x, str) for x in targets) or len(targets) != len(set(targets)):
            raise ValueError("target_ids must be a list of distinct strings")
        source = raw["source"]
        if source is not None:
            if (not isinstance(source, dict) or set(source) != {"algorithm_id", "skill_id"}
                    or any(not isinstance(x, str) for x in source.values())):
                raise ValueError("Invalid source reference")
            source = SourceReference(**source)
        return cls(raw["base_algorithm_id"], raw["scope"], tuple(targets), raw["action"], source)

    def to_dict(self):
        return asdict(self)


def validate_target_proposal(proposal, selected, *, method, mode):
    if proposal.scope not in SCOPES or proposal.action not in ACTIONS[method]:
        raise ValueError("Scope/action is not allowed for this method")
    if mode == "i1":
        if proposal != TargetProposal(None, "new_skill", (), "create", None):
            raise ValueError("Initialization requires null base/source and an empty create target")
        return
    if mode not in {"e1", "e2", "m1", "m2"}:
        raise ValueError("Unknown search operation")
    graphs = {x["algorithm_id"]: {n["id"]: n for n in x["graph_outline"]} for x in selected}
    if proposal.base_algorithm_id not in graphs:
        raise ValueError("Base must be one of the selected algorithms")
    nodes = graphs[proposal.base_algorithm_id]
    targets = proposal.target_ids
    if proposal.scope == "new_skill":
        if targets or proposal.action not in {"create", "add"}:
            raise ValueError("new_skill requires empty targets and create/add")
    elif not targets or any(x not in nodes for x in targets):
        raise ValueError("Targets must belong to the base graph")
    if proposal.scope in {"root", "node"} and len(targets) != 1:
        raise ValueError("root/node requires exactly one target")
    if proposal.scope == "root" and nodes[targets[0]]["depth"] != 0:
        raise ValueError("root scope must select the root framework")
    if proposal.scope == "edge" and (len(targets) != 2 or targets[1] not in nodes[targets[0]]["dependencies"]):
        raise ValueError("edge scope requires caller then existing dependency")
    if proposal.scope == "subgraph":
        visited = {targets[0]}
        while True:
            neighbors = {x for x in targets if any(
                x in nodes[y]["dependencies"] or y in nodes[x]["dependencies"] for y in visited)}
            expanded = visited | neighbors
            if expanded == visited:
                break
            visited = expanded
        if visited != set(targets):
            raise ValueError("subgraph targets must be connected")
    if proposal.source is not None:
        donor = graphs.get(proposal.source.algorithm_id, {})
        if proposal.source.skill_id not in donor:
            raise ValueError("Source skill must belong to a selected donor")
    if mode == "m2" and (proposal.scope not in {"root", "node"} or len(targets) != 1
                          or proposal.action != "edit_parameter" or proposal.source is not None
                          or not nodes[targets[0]]["owned_parameters"]):
        raise ValueError("m2 must edit one existing parameter-owning node")
