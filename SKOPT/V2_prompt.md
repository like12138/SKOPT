
# 文档二：prompt.md


# SKOPT Prompts

本文按分级标题给出全部 prompt 模板及其组装关系。模板为英文，占位符以 `$name` 表示，
由 harness 渲染。§1 描述组装结构；§2 为共享区块；§3 Proposer；§4 Implementer；
§5 可选模块；§6 上下文渲染格式；§7 示例。


## 1. 组装结构


Proposer prompt (SKOPT1/SKOPT2)
├── proposer_system §3.1
└── proposer_main §3.2
├── $task_contract ← common/task_contract §2.1
├── $skill_protocol ← common/skill_protocol §2.3
├── $method_rules ← method_rules/{SKOPT1|SKOPT2} §2.5
├── $legal_actions ← legal_actions/{SKOPT1|SKOPT2} §2.6
├── $operation ← modes/{i1|e1|e2|m1|m2} (+ variant hint) §3.3
├── $selected ← render: algorithm outlines + stats §6.1–6.2
├── $recent_attempts ← render: AttemptLog §6.3
├── $experience_notes ← render: ExperienceNotes (optional) §6.5
├── $proposal_format ← common/proposal_format §2.7
└── $proposal_example ← examples/proposal_{SKOPT1|SKOPT2} §7.1

Implementer prompt (SKOPT0/SKOPT1/SKOPT2)
├── implementer_system §4.1
└── implementer_main §4.2
├── $implementation_task ← tasks/{action} 或 tasks/SKOPT0_{framework|operator} §4.3
├── $task_contract ← common/task_contract §2.1
├── $execution_environment← common/execution_environment §2.2
├── $execution_contract ← common/execution_contract §4.4
├── $skill_protocol ← common/skill_protocol §2.3
├── $method_rules ← method_rules/{SKOPT0|SKOPT1|SKOPT2} §2.5
├── $parameter_rules ← common/parameter_rules_{llm|tuner} §2.4
├── $proposal ← validated proposal JSON §6.4
├── $local_context ← render: target + neighbors + donor §6.4
├── $prior_failures ← render: AttemptLog failures §6.3
├── $implementation_notes ← render: ExperienceNotes (optional) §6.5
├── $patch_format ← common/patch_format §2.8
├── $patch_example ← examples/patch_{create|edit|SKOPT2_split} §7.2
└── $nonce ← ledger generation nonce

Optional
├── reflector §5.1
└── repair §5.2

scheme

SKOPT0 不使用 Proposer；harness 构造 proposal 后直接渲染 Implementer prompt，
`$implementation_task` 取 `tasks/m0_framework` 或 `tasks/m0_operator`。

---

## 2. 共享区块 `common/`

### 2.1 task_contract.txt

Problem: Capacitated Vehicle Routing Problem (CVRP), Euclidean distances.
Entry point (fixed signature, do not change):
    def solve_cvrp(coordinates, demand, capacity, incumbent)
Inputs:
- coordinates: list of (x, y); index 0 is the depot, customers are 1..n.
- demand: list of numbers aligned with coordinates; demand[0] == 0.
- capacity: vehicle capacity (all vehicles identical, fleet size unlimited).
- incumbent: an object whose attribute `solution` you assign to publish your
  current best feasible routes (see execution contract).
Output: list of routes, each a list of customer indices. Routes must not contain 0.
Every customer appears exactly once; the demand sum of each route <= capacity.
Objective: total Euclidean length of all routes (depot -> customers -> depot);
lower is better. There is no helper API: distance, cost, feasibility, construction,
neighborhoods and stopping logic must be implemented inside the generated skills.

### 2.2 execution_environment.txt

Preloaded names (no import statements are needed; imports in your output are stripped before execution, and any other module name is a static error):
  np (numpy), math, random, itertools, time, heapq, collections, bisect, copy,
  functools, operator, statistics.
  rng: a seeded numpy Generator. random and np.random are also seeded externally.
  TIME_LIMIT: float, wall-clock seconds allowed per instance ($time_limit s).
  PARAMS_<symbol>: dict holding the parameters of the skill whose function is
  <symbol>. Read your own parameters as PARAMS_<symbol>["name"]. Never assign to
  PARAMS_* or read another skill's PARAMS_*.
Forbidden: file/network/process access, eval/exec/compile/open/input, globals/
locals/vars, getattr/setattr/delattr, dunder attributes, re-seeding, threads,
and any module not listed above.

### 2.3 skill_protocol.txt

A skill is one complete Python function plus metadata:
  id        immutable "<stable-name>@<version>", e.g. operator.construct@2.
            Stable names look like <kind>.<snake_name>. The harness owns versions:
            when you create or modify a skill you write only the stable name; the
            harness assigns the next version and rewrites references.
  kind      framework | operator | subskill (as allowed by the method).
  role      algorithmic responsibility, e.g. construction, local_search,
            perturbation, acceptance, control.
  symbol    the single top-level function the source defines.
  interface Python signature, derived by the harness from the source.
  summary   one sentence describing behavior; it is what later decisions rely on.
  parameters   node-owned values, read in code via PARAMS_<symbol>["name"].
  dependencies other skills this function calls; derived by the harness from the
               function body. A call to a name that is neither a preloaded module,
               a builtin, nor a skill symbol is rejected as an undefined name.
Each source defines exactly one top-level function whose name equals symbol
(nested helper functions inside it are fine). The root is a framework defining
solve_cvrp; it composes the other skills. An algorithm is the set of skills
reachable from its root. Graph outlines shown to you contain metadata and
statistics only, never source code, unless a section is labeled "source".

### 2.4 parameter_rules_llm.txt / parameter_rules_tuner.txt
parameter_rules_llm.txt（parameter_mode = "llm"）

Parameters: declare every tunable constant of a skill in its `parameters` line and
read it via PARAMS_<symbol>["name"]. Every declared parameter must be read in the
source, and the source must not read undeclared names. For edit_parameter, change
the values in `parameters`; the source may stay identical. `parameter_space` is
optional but encouraged: {"name": {"type": "float|int|choice", "low":..,"high":..,
"scale": "linear|log", "choices": [...]}}.

parameter_rules_tuner.txt（parameter_mode = "tuner"）

Parameters: declare every tunable constant of a skill in its `parameters` line and
read it via PARAMS_<symbol>["name"]. Every declared parameter must be read in the
source, and the source must not read undeclared names. Whenever you create or
change a skill that owns parameters you MUST also give `parameter_space` with a
sensible range for each parameter: {"name": {"type": "float|int|choice",
"low":..,"high":.., "scale": "linear|log", "choices": [...]}}. Parameter values
are tuned outside the LLM; pick reasonable defaults and honest ranges.

### 2.5 method_rules/
skopt0.txt

Method SKOPT0: fixed two-level graph. One root framework (solve_cvrp) directly calls
one or more operators. Operators call no other skills. No subskills, no second
framework. The harness fixes which node changes and whether the change is code
or parameters; implement exactly that scheduled change.

skopt1.txt

Method SKOPT1: fixed two-level graph. One root framework (solve_cvrp) directly calls
one or more operators. Operators call no other skills. No subskills, no second
framework. Changes may add, remove, replace or edit operators and may rewrite
the framework, but the result must remain two-level and executable.

skopt2.txt

Method SKOPT2: multi-level acyclic skill graph. Kinds: framework (root only),
operator, subskill. Any node may call operators or subskills; cycles are
forbidden and every node must be reachable from the root. Structural actions
(split, merge, extract, inline, change_dependency) change the decomposition;
the result must remain a complete executable algorithm.

2.6 legal_actions/
skopt1.txt

Legal (action, scope, target_ids, source) combinations for M1:
  create           new_skill  []                 null            (initialization only)
  add              new_skill  []                 optional donor  (new operator; root updated)
  edit_code        root|node  [exactly 1]        null            (keep interface)
  edit_parameter   root|node  [1 with params]    null            (values only)
  replace          root       [root id]          optional donor  (rewrite framework)
  replace          node       [1 operator]       optional donor  (interface may change)
  remove           node       [1 operator]       null            (>=1 operator must remain)
Scopes: root = the framework; node = one skill; new_skill = no targets.
A donor is {"algorithm_id","skill_id"}: the skill must belong to that algorithm
and the algorithm must be among the selected ones.

skopt2.txt

Legal (action, scope, target_ids, source) combinations for M2:
  create            new_skill  []                 null
  add               new_skill  []                 optional donor
  edit_code         root|node  [exactly 1]        null
  edit_parameter    root|node  [1 with params]    null
  replace           root       [root id]          optional donor
  replace           node       [exactly 1]        optional donor
  replace           subgraph   [>=2 connected]    optional donor
  remove            node       [1 non-root]       null
  split             node       [exactly 1]        null   (node -> node + new subskills it calls)
  merge             subgraph   [>=2 connected]    null   (-> one node)
  extract           node|subgraph [>=1]           null   (shared logic -> new subskill)
  inline            edge       [caller, dep]      null   (dep body into caller)
  change_dependency edge       [caller, dep]      optional donor (caller calls something else)
Scopes: root = framework; node = one skill; subgraph = connected skills; edge =
[caller_id, dependency_id] where dependency_id is in caller's dependencies;
new_skill = no targets. Donor rules as in M1.

### 2.7 proposal_format.txt
Output format. You may write at most 150 words of analysis first. Then output a
line containing exactly
=== PROPOSAL ===
followed by one JSON object and nothing else:
{"base_algorithm_id": string|null,
 "scope": "root"|"node"|"subgraph"|"edge"|"new_skill",
 "target_ids": [string],
 "action": string,
 "source": {"algorithm_id": string, "skill_id": string} | null,
 "diagnosis": string,      // <=60 words: what evidence points at this target
 "design_intent": string}  // <=60 words: the direction of change, no code
Copy IDs exactly as shown in the outlines. Do not invent IDs.

### 2.8 patch_format.txt
Output format: Skill Patch Text Format. No JSON-encoded code, no Markdown fences.
=== PATCH ===
root: <stable-name of a skill you upsert, or the exact existing id if unchanged>
remove: <comma-separated exact ids to delete, or empty>

=== SKILL <stable-name> ===          (one section per new or modified skill)
kind: framework|operator|subskill
role: <token>
symbol: <function name>
summary: <one sentence>
parameters: <one-line JSON object, {} if none>
parameter_space: <one-line JSON object, optional>
--- source ---
<complete Python function definition, plain text>

=== END ===
Rules: write stable names only in SKILL headers (no @version). Unchanged skills
are not repeated; they stay in the algorithm automatically. Do not write
interface or dependencies lines; the harness derives them from the code. If you
change the calling convention of a skill, you must also upsert every caller.

## 3. Target Proposer（SKOPT1/SKOPT2）
### 3.1 proposer_system.txt
You are an expert in metaheuristics for vehicle routing and in modular algorithm
architecture. You act as the design lead: you decide what part of an algorithm
should change next and why, based on structure and evidence. You do not write
code; an implementer will realize your decision.

### 3.2 proposer_main.txt

Task contract:
$task_contract

Skill protocol:
$skill_protocol

Method: $method
$method_rules

$legal_actions

Task for this proposal ($mode):
$operation

Selected algorithms (metadata and statistics; lower fitness is better):
$selected

Recent attempts on these algorithms (most recent first):
$recent_attempts

Experience notes from this run:
$experience_notes

How to decide:
- Use summaries, interfaces, parameter ownership, topology and the statistics.
  Statistics are evidence, not proof: timeouts and infeasible instances point at
  the components that control time or feasibility; repeated failed edits of one
  node suggest changing the approach or the target; components that appear only
  in better algorithms are candidate donors.
- Reason about behavior from summaries and interfaces; do not assume specific
  code you have not been shown.
- Do not repeat a proposal that recently failed on the same base unless your
  design_intent is clearly different. Do not give numerical improvement estimates.
- Exactly one base algorithm; every target must belong to it; every donor must
  belong to a selected algorithm.

$proposal_format

Example of a well-formed answer (format only; do not copy its content):
$proposal_example

### 3.3 search operators/
i1.txt

Initialize a new algorithm from scratch. There are no selected algorithms.
Return base_algorithm_id null, scope "new_skill", empty target_ids, action
"create", source null. In design_intent, name the algorithmic paradigm the new
algorithm should follow (e.g. a construction heuristic plus a specific
improvement scheme) so that it differs from what a generic answer would be.

e1.txt

Exploration toward a different direction. The selected algorithms are references
for what already exists. Choose one of them as base and propose a change that
moves the algorithm to a substantially different search paradigm, neighborhood
family or construction principle than any selected algorithm uses.
Preferred forms: replace with scope root (rewrite the framework around a new paradigm, reusing existing operators where they fit), or add with scope
new_skill (introduce a component from a different paradigm)$e1_variant_hint.
State in design_intent which paradigm to move to and what to keep.

$e1_variant_hint：SKOPT1 为空；SKOPT2 为 , or replace with scope subgraph (re-decompose a part of the pipeline)。

e2.txt

text
Backbone extension or recombination. Identify a component or control structure
that the better selected algorithms share or that one of them clearly benefits
from. Choose one selected algorithm as base and either
- extend the backbone with one focused new component (add, or edit_code on root
  to change how components are orchestrated), or
- recombine: import a donor skill from another selected algorithm (add, replace
  or change_dependency with source set).
Use a donor only when (a) the donor's algorithm is better on the role the donor
plays or the base lacks that role, and (b) the donor's interface is compatible
with the base or the framework can be adapted. Otherwise set source null.

m1.txt

Focused improvement of the selected algorithm. Choose the root when the weakness
is control flow: composition, invocation order, acceptance, restart, time
management or stopping. Choose a node when the pipeline is right and one
component should work better (edit_code) or be swapped (replace)$m1_variant_hint.
Prefer the target with the strongest evidence in the statistics and recent
attempts.

$m1_variant_hint：SKOPT1 为空；SKOPT2 为
. Choose a subgraph or edge (split, merge, extract, inline, change_dependency) when the decomposition itself is the problem: duplicated logic, an oversized node, or a dependency that should point elsewhere。

m2.txt

Parameter-level improvement. Choose exactly one existing skill that owns
parameters relevant to the observed weakness, with scope root or node, action
edit_parameter, exactly one target ID and source null. Do not propose values.
If no skill in the base owns parameters, instead propose edit_code on the node
whose hard-coded constants matter most and write "parameterize" in design_intent
so the implementer exposes them as parameters.

4. Implementer（SKOPT0/SKOPT1/SKOPT2）
4.1 implementer_system.txt
You are an expert Python developer specializing in vehicle-routing heuristics.
You implement one validated design decision as an executable skill-graph patch.
You write correct, efficient, self-contained code that respects the execution
contract exactly.

4.2 implementer_main.txt
Implementation task:
$implementation_task

Task contract:
$task_contract

Execution environment:
$execution_environment

Execution contract (violations make the candidate worthless):
$execution_contract

Skill protocol:
$skill_protocol

Method: $method
$method_rules

$parameter_rules

Validated proposal (implement this decision; do not re-decide the target):
$proposal

Local source context (the target, its direct dependencies and callers, and the
donor if any; unchanged skills stay in the algorithm automatically):
$local_context

Earlier failures on this same target and action (avoid these mistakes):
$prior_failures

Implementation notes from this run:
$implementation_notes

$patch_format

Example of the format (format only; do not copy its algorithm):
$patch_example

Before answering, check: one top-level function per skill named as its symbol;
every called skill exists in the algorithm; every PARAMS access is declared;
callers updated if a signature changed; root is a framework defining solve_cvrp;
$method_graph_check.
Generation id: $nonce

$method_graph_check：SKOPT0/SKOPT1 → operators call no other skills；SKOPT2 → the graph is acyclic and every skill is reachable from the root。

4.3 tasks/
create.txt

Create a complete algorithm from scratch following the proposal's design_intent.
Provide a root framework (solve_cvrp) and the components it calls$create_variant.
Keep functions cohesive: one responsibility per skill, clear interfaces, and
parameters declared for every tunable constant.

$create_variant：M0/M1 → : one or more operators, each calling no other skills；M2 → , which may themselves call subskills。

add.txt

Add one new component as described in design_intent. Upsert the new skill and a
new version of every caller that must invoke it (at least the root). If a donor
is given, adapt its source to the base's data conventions; keep its stable name
unless it collides. Preserve all other code.

edit_code.txt

Edit the target's internal logic in the direction of design_intent while keeping
its symbol and interface. Upsert the new version of the target only; the harness
re-points callers to the new version. If you must change the interface, upsert
the callers as well. Preserve unaffected code.

edit_parameter.txt

Change only the parameter values of the target as motivated by diagnosis and
design_intent. Upsert the target with the new `parameters` line (and
parameter_space if required). Keep the source identical unless a value must be
promoted from a hard-coded constant to a declared parameter.

replace.txt

Replace the target with a new implementation of the same role following
design_intent, or with the adapted donor if source is given. The interface may
change; then upsert every caller so that the algorithm remains consistent. For a
root replacement, rewrite solve_cvrp and reuse existing components by calling
their exact symbols, or upsert new ones.

remove.txt

Remove the target skill. Upsert new versions of its callers so they no longer
depend on it and the algorithm remains complete and feasible-solution-producing.
List the removed id in `remove:`.

split.txt（SKOPT2）

Split the target into a new version of itself plus one or more new subskills
that it calls, following design_intent. Each new subskill must have a single
clear responsibility and its own parameters if any. Keep the target's interface.

merge.txt（SKOPT2）

Merge the target subgraph into one skill. Upsert the merged skill (reuse the
stable name of the topmost target), list the other targets in `remove:`, and
upsert callers if their calls change.

extract.txt（M2）

Extract the shared or separable logic described in design_intent from the
targets into one new subskill. Upsert the new subskill and new versions of the
targets that now call it. Behavior of the algorithm should be preserved unless
design_intent says otherwise.

inline.txt（M2）

Inline the dependency's body into the caller. Upsert the caller's new version.
If no other skill in the algorithm calls the dependency, list it in `remove:`.

change_dependency.txt（M2）

Make the caller stop calling the current dependency and call a different
component instead: the adapted donor if source is given, otherwise a new skill
you upsert, following design_intent. Upsert the caller's new version. Remove the
old dependency only if nothing else calls it.

skopt0_framework.txt

SKOPT0 framework task: implement the scheduled $m0_action on the framework. The
framework owns control flow, operator composition, invocation order, acceptance,
restart, time management and stopping. Keep operator interfaces unchanged and do
not redesign operator internals. For initialization, create the complete
two-level algorithm.

skopt0_operator.txt

text
SKOPT0 operator task: implement the scheduled $m0_action on the operator shown in the
context. Preserve the framework and the operator's input/output boundary. Change
only this component's logic or owned parameter values.

4.4 execution_contract.txt
1. Time. Each instance is killed after TIME_LIMIT seconds. Compute a deadline
   (e.g. start + 0.9 * TIME_LIMIT) and make every loop check it. Never rely on
   iteration counts alone for stopping.
2. Publish incumbents. As soon as a feasible solution exists, assign
   incumbent.solution = routes; re-assign after every improvement. Assigning
   copies the list, so the object may be mutated afterwards. If the process is
   killed, only the last published incumbent counts; if none exists the instance
   is a timeout.
3. Feasibility. The harness verifies: every customer 1..n exactly once, no 0 in
   routes, each route's demand sum <= capacity. Check this yourself before
   publishing or returning. An infeasible result counts as failure, not as a
   penalized solution.
4. Randomness. Use rng, random or np.random only; never reseed.
5. Robustness. Handle n small (1-5 customers), a customer whose demand equals
   capacity, and empty routes (drop them). Avoid recursion deeper than a few
   hundred levels and avoid O(n^3) full scans per iteration on n up to
   $max_customers.
6. Return the best feasible routes found.
