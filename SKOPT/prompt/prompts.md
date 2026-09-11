# SKOPT Prompts

本文汇总本目录下的 prompt 模板，二级标题对应子目录，三级标题对应原文件名。模板占位符与原文保持不变。

## common_prompt

### skill_protocol.txt

```text
Each skill is one complete Python function with fields:
{"id":"operator.construct","kind":"operator","role":"construction",
 "symbol":"construct","summary":"construct a feasible solution",
 "interface":"construct(demands) -> routes","parameters":{},"dependencies":[],"source":"..."}.
`kind` is framework, operator, or subskill as allowed by the method.
`role` and `summary` describe responsibility and behavior; `interface` gives
the actual function signature and return meaning.
`parameters` records named tunable constants and their current values used
in this function's source. Use {} only when there are no tunable parameters.
`dependencies` lists skill IDs; Python calls use the corresponding `symbol`.

The harness assigns all @versions. When editing operator.construct@2, use
operator.construct as its upsert id and in references to that upsert.
Use the full ID, such as operator.construct@2, only for an unchanged node
or a removal. Do not invent version suffixes or copy old suffixes into upserts.

Each source defines exactly one top-level function matching its symbol.
The root is a framework defining $entry_point and composing the operators.
Graph outlines contain metadata only: id, kind, role, symbol, summary,
interface, owned_parameters, dependencies, depth, and code_size.
owned_parameters lists the keys recorded in parameters; depth is distance
from the root. Target Proposer copies disclosed IDs exactly and creates no IDs.
```

### target_proposer.txt

```text
Select one focused algorithm-design target. Output a symbolic proposal only:
no code, implementation plan, or predicted numerical improvement.
The task contract below describes candidate solvers, not your response.

Task contract:
$task_contract

Skill protocol:
$skill_protocol

Method: $method
$method_rules

Task for this proposal:
$operation

Selected algorithms (metadata only):
$selected

Fitness is the mean training objective; lower is better. Use the disclosed
summaries, interfaces, parameter ownership and topology without assuming
undisclosed implementation details.
Scopes: root selects the root framework; node selects one skill; subgraph
selects nodes connected by dependency edges within the target set; edge lists
caller then its dependency; new_skill has an empty target_ids list.
Except for initialization, choose a selected algorithm as base and targets
from that base. Set source to null unless using a specific disclosed donor
skill; copy its algorithm_id and skill_id from the same selected algorithm.
For new_skill use create or add. Return exactly one raw JSON object:
{"base_algorithm_id":string|null,"scope":string,"target_ids":[string],
 "action":string,"source":{"algorithm_id":string,"skill_id":string}|null}
Return only JSON, without Markdown or commentary.
```

### implementer.txt

```text
Generate one executable skill-graph patch for the validated proposal.
Return exactly one raw JSON object. Keep the specified base, target and action.
For edit_parameter, adjust meaningful tunable values already used by the target,
record them in parameters, and reflect the changes in source. Preserve control
flow and dependencies except for version-reference updates.

$implementation_task

Task contract:
$task_contract

Skill protocol:
$skill_protocol

Method: $method
$method_rules

For create, provide a complete graph with a root framework and at least one
operator it calls. Otherwise, patch the base algorithm; donor context is
reference material, not another graph to modify.
Use neighboring and donor code to understand interfaces and dependencies;
modify only the proposed target and the supporting nodes required by that change.
Upsert ancestors as needed to reference new versions through to the root.
Preserve unrelated code; change interfaces only when required by the proposed action.
remove_skill_ids may contain only existing base nodes intentionally removed;
leave it empty when no removal is needed.

Validated proposal and local source context:
$context

Required JSON shape:
{"root_skill_id":string,"remove_skill_ids":[string],"upsert_skills":[
{"id":string,"kind":string,"role":string,"symbol":string,"summary":string,
 "interface":string,"parameters":object,"dependencies":[string],"source":string}]}
All source fields are JSON strings containing complete Python function definitions.
Return only the JSON object.
```

### execution_environment.txt

```text
NumPy is available as np; math, random, itertools and time are preloaded.
Python random and np.random are externally seeded; rng is a seeded NumPy generator.
Imports in responses are stripped before execution. Use only the available modules.
Do not access files, networks, processes, evaluator/reference data, dynamic imports,
dunder attributes, eval, exec, globals, or locals. Implement all algorithmic logic
in the generated skills.
```

## search_operations

### i1.txt

```text
Create an algorithm from scratch. Return exactly null base_algorithm_id,
new_skill scope, an empty target_ids list, create action, and null source.
```

### e1.txt

```text
Explore an algorithmic approach different from those represented by the selected
algorithms. Choose one selected algorithm as base and propose a focused change
to its framework or components that realizes this different approach.
Keep the change within the current method's allowed scopes and actions.
```

### e2.txt

```text
Build on a useful organizing idea in the selected algorithms. Choose one as base,
retain that idea, and propose a focused extension or component recombination.
Use a disclosed donor skill when it contributes to the change; otherwise use
null source. Respect the current method's allowed scopes and actions.
```

### m1.txt

```text
Propose one focused improvement based on the selected algorithm's disclosed
design. Choose the root for orchestration or stopping changes, or one component
for a local heuristic change. For SKOPT2, choose a connected subgraph or edge
when the improvement requires changing decomposition or dependencies.
```

### m2.txt

```text
Modify parameters of one selected algorithm. Choose exactly one existing node
whose disclosed owned_parameters list is nonempty.
Use root scope for the root framework or node scope for another skill,
edit_parameter action, exactly one target ID, and null source.
Do not invent parameter ownership or propose parameter values.
```

## method_rules

### fixed_two_level.txt

```text
Exactly two levels: one root framework directly depends on one or more operators.
Operators have empty dependencies. No subskills or other framework nodes.
SKOPT0 follows the harness's fixed code/parameter edit schedule.
SKOPT1 allows create, edit_code, edit_parameter, replace, add and remove, while
preserving the two-level graph. Scopes: root, node, subgraph, edge, new_skill.
```

### dynamic_dag.txt

```text
SKOPT2 permits framework, operator and subskill nodes in an acyclic graph,
with every algorithm node reachable from the root framework.
Use subskills when separate components improve reuse or decomposition;
keep one-off helpers local when appropriate.
Scopes: root, node, subgraph, edge, new_skill.
Actions: create, edit_code, edit_parameter, replace, add, remove, split, merge,
extract, inline, change_dependency. Preserve a complete executable algorithm.
```

### skopt0_framework.txt

```text
SKOPT0 framework task: follow the scheduled action on the root framework.
For create, build the complete two-level graph. For edit_code, focus on control
flow, operator composition, acceptance or stopping. For edit_parameter, adjust
tunable values used by the framework without redesigning its control flow.
Preserve operator implementations except for necessary interface updates.
```

### skopt0_operator.txt

```text
SKOPT0 operator task: follow the scheduled action on the disclosed operator.
For edit_code, improve its local heuristic while preserving its interface.
For edit_parameter, adjust tunable values used by this operator without
redesigning its logic. Preserve framework behavior and unrelated operators;
update ancestor references as needed to make the new version reachable.
```

