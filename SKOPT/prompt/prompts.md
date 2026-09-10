# SKOPT Prompts

本文汇总本目录下的 prompt 模板，二级标题对应子目录，三级标题对应原文件名。模板占位符与原文保持不变。

## common_prompt

### skill_protocol.txt

```text
Each skill is one complete Python function with fields:
{"id":"operator.construct","kind":"operator","role":"construction",
 "symbol":"construct","summary":"construct a feasible solution",
 "interface":"problem inputs -> routes","parameters":{},"dependencies":[],"source":"..."}.
`kind` is framework, operator, or subskill as allowed by the method. `role` states
the algorithmic responsibility; `symbol` and `interface` describe the function boundary.
`summary` describes behavior, `parameters` holds node-owned parameter values, and
`dependencies` lists the skill IDs called by this function.
The harness owns all `@version` suffixes. Implementer upserts use stable names only:
do not append `@1`, `_v1`, or other versions. References to upserts use those same
stable names; the harness assigns versions and rewrites references. Existing
unchanged or removed nodes use their exact disclosed immutable IDs.
Each source defines exactly one top-level function matching its symbol.
The root is a framework defining $entry_point. It composes the operators.
Graph outlines contain metadata only: immutable id, kind, role, symbol, summary,
interface, owned_parameters, dependencies, depth, and code_size. Depth is distance
from the root. Target Proposer copies existing IDs exactly and creates no new IDs.
```

### target_proposer.txt

```text
You are an expert in automated heuristic design and modular algorithm architecture.
Choose one focused algorithm-design target. Decide what should change, without
writing code, describing implementation, or predicting numerical improvement.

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

Fitness is the mean training objective; lower is better. Use summaries, interfaces,
parameter ownership and topology. Performance differences are evidence, not causal
attribution. Do not infer undisclosed implementation details.
Scopes: root selects the framework; node selects one skill; subgraph selects
connected skills; edge lists caller then dependency; new_skill has no target IDs.
Except for initialization, base and source must be among the selected algorithms,
targets must belong to the base, and donor skills must belong to the source.
For new_skill use create or add. Return exactly one raw JSON object:
{"base_algorithm_id":string|null,"scope":string,"target_ids":[string],
 "action":string,"source":{"algorithm_id":string,"skill_id":string}|null}
Return only JSON, without Markdown or commentary.
```

### implementer.txt

```text
Generate one executable skill-graph patch for the validated symbolic proposal.
Return exactly one raw JSON object. Implement the requested base, target and action.
Parameters belong to the skill that uses them; parameter edits must be reflected
in executable source as well as metadata.

$implementation_task

Task contract:
$task_contract

Skill protocol:
$skill_protocol

Method: $method
$method_rules

For create, provide a complete graph with a root framework and at least one
operator it calls. When changing a node, update parent dependencies as needed to
make its new version reachable. Preserve unaffected code and function boundaries.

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
Do not access files, networks, processes, evaluator/reference data, dynamic imports, dunder attributes, eval, exec, globals, or locals. Implement all algorithmic logicin the generated skills.
```

## search_operations

### i1.txt

```text
Create an algorithm from scratch. Return exactly null base_algorithm_id,
new_skill scope, an empty target_ids list, create action, and null source.
```

### e1.txt

```text
Use selected algorithms as references and explore a substantially different
algorithmic direction. Choose one selected algorithm as base and a focused
framework, subgraph, replacement or new-skill change allowed by this method.
```

### e2.txt

```text
Identify a useful backbone in the selected algorithms and propose one focused
extension or recombination. Choose one selected algorithm as base. Reference a
donor skill only when a selected algorithm contains a clearly useful component.
```

### m1.txt

```text
Improve the selected algorithm through one focused modification. Choose the root
for control flow, composition, invocation order, acceptance, restart or stopping.
Choose a node when the pipeline stays the same and one component should improve.
For SKOPT2, choose a subgraph or edge to change decomposition, reuse or dependencies.
```

### m2.txt

```text
Improve one parameterized part of the selected algorithm. Choose exactly one
existing framework, operator or subskill owning relevant parameters. Use root or
node scope, edit_parameter action, exactly one target ID, and null source.
Do not propose parameter values.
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
SKOPT2 permits framework, operator and subskill nodes in a multi-level acyclic
dependency graph. Every algorithm node must be reachable from its root framework.
Scopes: root, node, subgraph, edge, new_skill.
Actions: create, edit_code, edit_parameter, replace, add, remove, split, merge,
extract, inline, change_dependency. Preserve a complete executable algorithm.
```

### skopt0_framework.txt

```text
SKOPT0 framework task: implement the scheduled framework change. The framework
owns control flow, operator composition, invocation order, acceptance, restart
and stopping. Keep operator interfaces consistent and update root dependencies.
Do not redesign an operator's internals unless required by its declared interface.
For initialization, create the complete two-level algorithm graph.
```

### skopt0_operator.txt

```text
SKOPT0 operator task: implement the scheduled operator change. Preserve the overall
framework and the operator's input/output boundary. Change this component's logic
or owned parameters, with the minimum parent update required for version references.
```

