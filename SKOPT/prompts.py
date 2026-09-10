"""Read text templates and substitute once, preserving inserted JSON/Python."""
import json
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parent / "prompt"


def render(text, **values):
    return Template(text).substitute(values)


class Prompts:
    def __init__(self, task_contract, entry_point, root=ROOT):
        self.task_contract = task_contract
        self.entry_point = entry_point
        self.templates = {str(p.relative_to(root).with_suffix("")).replace("\\", "/"):
                          p.read_text(encoding="utf-8") for p in Path(root).rglob("*.txt")}

    def text(self, name, **values):
        return render(self.templates[name], **values)

    def context(self, method):
        rule = "dynamic_dag" if method == "SKOPT2" else "fixed_two_level"
        return dict(method=method, task_contract=self.task_contract,
                    skill_protocol=self.text("common_prompt/skill_protocol", entry_point=self.entry_point),
                    method_rules=self.text("method_rules/" + rule))

    def target(self, method, mode, selected):
        disclosed = []
        for item in selected:
            nodes = item["graph_outline"]
            root = next(node for node in nodes if node["depth"] == 0)
            disclosed.append({**item, "algorithm_summary": {
                "root_summary": root["summary"],
                "component_roles": [node["role"] for node in nodes if node["depth"] != 0]}})
        return self.text("common_prompt/target_proposer", **self.context(method),
                         operation=self.text("search_operations/" + mode),
                         selected=json.dumps(disclosed, ensure_ascii=False, separators=(",", ":")))

    def implementation(self, method, proposal, base_context, source_context):
        task = ""
        if method == "SKOPT0":
            kinds = {node["id"]: node["kind"] for node in base_context}
            framework = proposal.action == "create" or any(kinds.get(x) == "framework" for x in proposal.target_ids)
            task = self.text("method_rules/skopt0_" + ("framework" if framework else "operator"))
        context = dict(proposal=proposal.to_dict(), base_local_context=base_context,
                       source_local_context=source_context)
        return self.text("common_prompt/implementer", **self.context(method),
                         implementation_task=task,
                         context=json.dumps(context, ensure_ascii=False, separators=(",", ":")))
