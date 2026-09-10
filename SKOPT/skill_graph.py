"""Executable, versioned skill DAG used by SKOPT0/SKOPT1/SKOPT2."""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass
import re
from typing import Any, Iterable, Mapping

from .tools.code import normalize_source, validate_source


SKILL_KINDS = {"framework", "operator", "subskill"}


@dataclass(frozen=True)
class GeneratedSkill:
    id: str
    kind: str
    role: str
    symbol: str
    summary: str
    interface: str
    parameters: Mapping[str, Any]
    dependencies: tuple[str, ...]
    source: str

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "GeneratedSkill":
        required = {"id", "kind", "role", "symbol", "summary", "interface", "parameters", "dependencies", "source"}
        if set(raw) != required:
            raise ValueError(f"generated skill keys must be exactly {sorted(required)}")
        skill = cls(
            id=str(raw["id"]), kind=str(raw["kind"]), role=str(raw["role"]),
            symbol=str(raw["symbol"]), summary=str(raw["summary"]), interface=str(raw["interface"]),
            parameters=dict(raw["parameters"]), dependencies=tuple(str(item) for item in raw["dependencies"]),
            source=normalize_source(str(raw["source"])),
        )
        if skill.kind not in SKILL_KINDS:
            raise ValueError(f"invalid skill kind: {skill.kind}")
        if "@" not in skill.id:
            raise ValueError("skill IDs must include an immutable @version suffix")
        tree = ast.parse(skill.source)
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
        if len(tree.body) != 1 or len(functions) != 1 or functions[0].name != skill.symbol:
            raise ValueError("each skill source must define exactly its declared symbol")
        return skill

    def card(self, depth: int) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "role": self.role,
            "symbol": self.symbol, "summary": self.summary,
            "interface": self.interface, "owned_parameters": sorted(self.parameters),
            "dependencies": list(self.dependencies), "code_size": len(self.source), "depth": depth,
        }


@dataclass(frozen=True)
class SkillGraphArtifact:
    algorithm_id: str
    root_skill_id: str
    skill_ids: tuple[str, ...]


@dataclass(frozen=True)
class SkillGraphPatch:
    root_skill_id: str
    remove_skill_ids: tuple[str, ...]
    upsert_skills: tuple[GeneratedSkill, ...]

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "SkillGraphPatch":
        required = {"root_skill_id", "remove_skill_ids", "upsert_skills"}
        if set(raw) != required:
            raise ValueError(f"graph patch keys must be exactly {sorted(required)}")
        return cls(
            str(raw["root_skill_id"]), tuple(str(item) for item in raw["remove_skill_ids"]),
            tuple(GeneratedSkill.from_dict(item) for item in raw["upsert_skills"]),
        )


class GeneratedSkillLibrary:
    def __init__(self, entry_point, argument_names):
        self.entry_point = entry_point
        self.argument_names = tuple(argument_names)
        self._skills: dict[str, GeneratedSkill] = {}

    def require(self, skill_id: str) -> GeneratedSkill:
        try:
            return self._skills[skill_id]
        except KeyError as exc:
            raise KeyError(f"unknown generated skill: {skill_id}") from exc

    @staticmethod
    def _stable_name(model_id: str) -> str:
        """Discard any model-supplied version; version ownership belongs to the harness."""
        stable = str(model_id).split("@", 1)[0].strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", stable):
            raise ValueError(f"invalid stable skill name: {model_id}")
        return stable

    def _next_id(self, stable: str) -> str:
        prefix = f"{stable}@"
        versions = []
        for skill_id in self._skills:
            if skill_id.startswith(prefix):
                suffix = skill_id[len(prefix):]
                if suffix.isdigit():
                    versions.append(int(suffix))
        return f"{stable}@{max(versions, default=0) + 1}"

    def materialize_model_patch(self, raw: Mapping[str, Any]) -> SkillGraphPatch:
        """Assign immutable versions and rewrite references in one model-produced patch.

        Upsert IDs are logical stable names. For compatibility with earlier model responses,
        a supplied ``@suffix`` is accepted as an alias but its suffix is ignored.
        Existing versioned references not naming an upsert remain unchanged.
        """
        required = {"root_skill_id", "remove_skill_ids", "upsert_skills"}
        if set(raw) != required:
            raise ValueError(f"graph patch keys must be exactly {sorted(required)}")
        raw_skills = raw["upsert_skills"]
        if not isinstance(raw_skills, list):
            raise ValueError("upsert_skills must be a list")
        remove_skill_ids = raw["remove_skill_ids"]
        if not isinstance(remove_skill_ids, list):
            raise ValueError("remove_skill_ids must be a list")

        allocations: dict[str, str] = {}
        stable_names: set[str] = set()
        for item in raw_skills:
            if not isinstance(item, Mapping) or "id" not in item:
                raise ValueError("every upsert skill requires an id stable name")
            model_id = str(item["id"])
            stable = self._stable_name(model_id)
            if stable in stable_names:
                raise ValueError(f"duplicate upsert stable skill name: {stable}")
            stable_names.add(stable)
            assigned = self._next_id(stable)
            allocations[model_id] = assigned
            allocations[stable] = assigned

        def resolve(reference: Any) -> str:
            value = str(reference)
            return allocations.get(value, value)

        materialized_skills = []
        for item in raw_skills:
            value = dict(item)
            value["id"] = allocations[str(item["id"])]
            dependencies = item.get("dependencies")
            if not isinstance(dependencies, list):
                raise ValueError("skill dependencies must be a list")
            value["dependencies"] = [resolve(dependency) for dependency in dependencies]
            materialized_skills.append(value)

        return SkillGraphPatch.from_dict({
            "root_skill_id": resolve(raw["root_skill_id"]),
            # Removal always addresses an existing immutable version in the base graph.
            "remove_skill_ids": [str(item) for item in remove_skill_ids],
            "upsert_skills": materialized_skills,
        })

    def _reachable(self, root: str, skills: Mapping[str, GeneratedSkill]) -> tuple[str, ...]:
        order: list[str] = []
        visiting: set[str] = set()
        visited: set[str] = set()
        def visit(skill_id: str) -> None:
            if skill_id in visiting:
                raise ValueError("skill dependencies must form a DAG")
            if skill_id in visited:
                return
            if skill_id not in skills:
                raise ValueError(f"missing dependency: {skill_id}")
            visiting.add(skill_id)
            for dependency in skills[skill_id].dependencies:
                visit(dependency)
            visiting.remove(skill_id)
            visited.add(skill_id)
            order.append(skill_id)
        visit(root)
        return tuple(order)

    def apply_patch(self, patch: SkillGraphPatch, *, base: SkillGraphArtifact | None, algorithm_id: str, method: str) -> SkillGraphArtifact:
        candidate = dict(self._skills)
        base_ids = set(base.skill_ids) if base else set()
        for skill_id in patch.remove_skill_ids:
            if skill_id not in base_ids:
                raise ValueError("a patch may remove only skills reachable from its base")
            candidate.pop(skill_id, None)
        for skill in patch.upsert_skills:
            if skill.id in self._skills:
                raise ValueError(f"immutable skill version already exists: {skill.id}")
            candidate[skill.id] = skill
        order = self._reachable(patch.root_skill_id, candidate)
        root = candidate[patch.root_skill_id]
        if root.kind != "framework" or root.symbol != self.entry_point:
            raise ValueError(f"root skill must be a framework defining {self.entry_point}")
        if method not in {"SKOPT0", "SKOPT1", "SKOPT2"}:
            raise ValueError(f"unknown method: {method}")
        if not any(candidate[x].kind == "operator" for x in order):
            raise ValueError("a complete graph requires at least one operator")
        if method in {"SKOPT0", "SKOPT1"}:
            for skill_id in order:
                node = candidate[skill_id]
                if skill_id != root.id and (node.kind != "operator" or node.dependencies):
                    raise ValueError(f"{method} requires one framework and operators with empty dependencies")
        symbols = [candidate[x].symbol for x in order]
        if len(symbols) != len(set(symbols)):
            raise ValueError("reachable skills must have unique function symbols")
        source = "\n\n".join(candidate[skill_id].source for skill_id in order)
        validate_source(source, self.entry_point, self.argument_names)
        self._skills.update({skill.id: skill for skill in patch.upsert_skills})
        return SkillGraphArtifact(algorithm_id, patch.root_skill_id, order)

    def _depths(self, root: str, skills: Mapping[str, GeneratedSkill]) -> dict[str, int]:
        depths = {root: 0}
        queue = [root]
        while queue:
            current = queue.pop(0)
            for child in skills[current].dependencies:
                depth = depths[current] + 1
                if child not in depths or depth < depths[child]:
                    depths[child] = depth
                    queue.append(child)
        return depths

    def compile(self, artifact: SkillGraphArtifact) -> str:
        return "\n\n".join(self.require(skill_id).source for skill_id in artifact.skill_ids)

    def outline(self, artifact: SkillGraphArtifact) -> tuple[dict[str, Any], ...]:
        depths = self._depths(artifact.root_skill_id, self._skills)
        return tuple(self.require(skill_id).card(depths[skill_id]) for skill_id in artifact.skill_ids)

    def local_context(self, artifact: SkillGraphArtifact, target_ids: Iterable[str]) -> list[dict[str, Any]]:
        graph_ids = set(artifact.skill_ids)
        requested = set(target_ids)
        if not requested <= graph_ids:
            raise ValueError("local context target is outside the base graph")
        neighbors = set(requested)
        for skill_id in graph_ids:
            skill = self.require(skill_id)
            if skill_id in requested or requested.intersection(skill.dependencies):
                neighbors.add(skill_id)
                neighbors.update(dep for dep in skill.dependencies if dep in graph_ids)
        return [asdict(self.require(skill_id)) for skill_id in artifact.skill_ids if skill_id in neighbors]
