# 基于 Skill Graph 的自动算法设计 V2——实现指南

本文面向不了解本项目的复现者，描述方法定义、数据模型、LLM 交互协议、校验与编译流水线、
搜索循环、记忆与反馈机制、参数处理、预算计数与配置项。文中【配置项】表示由实验者决定的
参数，给出的默认值仅供参考。

相对上一版设计（README_M）的主要变更：
1. Proposer 输出新增 `diagnosis` 与 `design_intent`，传递给 Implementer。
2. Implementer 输出由 JSON-string-of-Python 改为分节文本协议（Skill Patch Text Format）。
3. `dependencies` 与 `interface` 由 harness 从 AST 推导，不再依赖模型声明。
4. 参数通过 harness 注入的 `PARAMS_<symbol>` 字典访问，参数元数据与代码不再漂移；
   提供 LLM 调参（对齐 baseline）与外部调参器两个版本。
5. 引入 skill 级统计（credit assignment）、attempt 日志、失败反馈与可选反思模块。
6. 扩大运行环境模块白名单，显式披露时间上限与 incumbent 契约。
7. 每个方法有独立的 method_rules 与合法 (action, scope, target_ids, source) 组合表。

---

## 1. 问题与目标

给定 CVRP 训练实例集合，不提供 seed 算法或外部知识库，让 LLM 从零生成求解算法，
并在一次独立 run 中同时演化算法与其 skill library。三种方法共享任务、实例、执行环境、
population size 与 evaluator-call budget：

| 方法 | 搜索输入 | Target 决策 | Skill graph | 每个正常候选的 LLM 阶段 |
|---|---|---|---|---|
| M0 | 固定调度 | Harness | 固定两层 framework→operator | Implementer |
| M1 | i1/e1/e2/m1/m2 | LLM Target Proposer | 固定两层 | Proposer → Implementer |
| M2 | i1/e1/e2/m1/m2 | LLM Target Proposer | 可演化多层 DAG | Proposer → Implementer |

---

## 2. 术语

- **Skill**：一个版本化图节点，包含元数据与恰好一个 Python 顶层函数。
- **Skill graph**：以 framework 为根的有向无环图，边为函数调用依赖。
- **Algorithm（候选）**：某 root 下所有可达 skill 的一组确定版本；编译后是完整 Python 源码。
- **Skill library**：run 内所有通过图校验的 skill 版本的集合，附带统计信息。
- **Target Proposal**：符号化设计决策（base、scope、target、action、source、diagnosis、design_intent）。
- **Patch**：Implementer 对 base 算法的修改（root、删除节点、新增/新版本节点）。
- **Attempt**：一次完整的候选生成尝试（无论成败），是日志与预算的基本单位。
- **Evaluator call**：向评测器提交一个完整候选，见第 12 节。

---

## 3. 系统架构


              ┌────────────┐   modes / schedule
              │   Driver   │──────────────────────────────────┐
              └─────┬──────┘                                  │
    select inputs   │                                         │
                    ▼                                         ▼

┌──────────────┐ ┌──────────────┐ validated proposal ┌──────────────┐
│ Population & │─▶│ Target │───────────────────────▶│ Implementer │
│ SkillLibrary │ │ Proposer │ (M1/M2; M0 由 harness │ (LLM) │
│ + Stats │ │ (LLM) │ 直接构造 proposal) └──────┬───────┘
└──────▲───────┘ └──────────────┘ │ patch text
│ ▼
│ ┌──────────────────────────────────────────────────────────┐
│ │ Harness pipeline │
│ │ parse → version → derive deps → validate graph → compile │
│ │ → static checks → execute per instance → verify → score │
│ └──────────────────────────────┬───────────────────────────┘
│ │ AttemptRecord
└───────────────────────────────────────┴──▶ AttemptLog / Ledger
(optional) Reflector (LLM) → ExperienceNotes
(optional) Tuner (numeric) for edit_parameter


建议模块划分：


skopt/
driver/fixed_schedule.py # SKOPT0
driver/dynamic.py # SKOPT1/SKOPT2 (variant="skopt1"|"skopt2")
proposal.py # TargetProposal 数据类、prompt 组装、校验
implement.py # Implementer prompt 组装
protocol/patch_text.py # Skill Patch Text Format 解析
protocol/proposal_json.py # Proposal 解析
graph/library.py # GeneratedSkillLibrary、版本分配、SkillStats
graph/validate.py # 依赖推导、DAG、variant 约束、静态检查
graph/compile.py # 拓扑拼接、PARAMS 注入
exec/runner.py # 子进程执行、incumbent 通道、超时
exec/verify.py # 可行性验证、评分
memory/attempts.py # AttemptLog、失败反馈渲染
memory/reflect.py # 可选 Reflector
tuning/tuner.py # 可选外部调参器
ledger.py # LLM 调用记录与 token 统计
render/outline.py # outline / stats / context 渲染
prompts/ # 见 prompt.md
configs/experiment.json

json

---

## 4. 数据模型

### 4.1 GeneratedSkill

{
  "id": "operator.construct@2",
  "kind": "operator",
  "role": "construction",
  "symbol": "construct",
  "summary": "Savings-based construction with capacity-aware merging",
  "interface": "def construct(coordinates, demand, capacity)",
  "parameters": {"alpha": 0.2},
  "parameter_space": {"alpha": {"type": "float", "low": 0.0, "high": 1.0, "scale": "linear"}},
  "dependencies": [],
  "source": "def construct(coordinates, demand, capacity):\n    ...",
  "created_by_attempt": 17,
  "parent_version_id": "operator.construct@1"
}

字段	来源	说明
id	harness	<stable-name>@<version>，不可覆盖。stable-name 格式 <kind>.<snake_name>。
kind	模型	framework / operator / subskill（SKOPT0/SKOPT1 不允许 subskill）。
role	模型	语义角色，自由 token，如 construction、local_search、perturbation、acceptance。
symbol	模型；harness 用 AST 核对	source 中唯一顶层函数名。
summary	模型	一句话行为描述，是 Proposer 判断的主要依据。
interface	harness 从 AST 生成	统一为 Python 签名形式 def f(a, b)。模型声明的值被覆盖。
parameters	模型	名称→值（数值/布尔/字符串）。source 通过 PARAMS_<symbol>["name"] 访问。
parameter_space	模型（tuner 版本必填，llm 版本可选）	名称→搜索空间，见 11 节。
dependencies	harness 从 AST 推导	完整版本 ID 列表。
source	模型	恰好一个顶层函数定义，可含嵌套函数。
created_by_attempt / parent_version_id	harness	谱系追踪。

### 4.2 SkillGraphPatch（解析后）
{
  "root_skill_id": "framework.solve_cvrp",
  "remove_skill_ids": ["operator.two_opt@1"],
  "upsert_skills": [ GeneratedSkill(未版本化, 无 dependencies/interface) ... ]
}

root_skill_id：稳定名（若 root 在 upsert 中）或完整 ID（若 root 未修改）。
remove_skill_ids：完整 ID。
未出现在 upsert 且未删除的 base 节点自动保留。
### 4.3 SkillGraphArtifact（算法）

{
  "algorithm_id": "M.m1.algorithm.23",
  "root_skill_id": "framework.solve_cvrp@4",
  "skill_ids": ["framework.solve_cvrp@4", "operator.construct@2", "operator.local_search@3"],
  "compiled_source": "...",
  "source_hash": "sha256 of normalized AST",
  "status": "valid | valid_truncated | runtime_failure | infeasible | timeout | compile_failure",
  "fitness": 1043.2,
  "per_instance": [{"instance": "n50_1", "cost": 812.4, "status": "ok", "wall": 19.98}],
  "lineage": {"attempt": 23, "mode": "m1", "base": "M.m1.algorithm.7", "action": "edit_code",
              "targets": ["operator.local_search@2"], "delta_pct": -1.8}
}

### 4.4 TargetProposal

{
  "base_algorithm_id": "M.m1.algorithm.7",
  "scope": "node",
  "target_ids": ["operator.local_search@2"],
  "action": "edit_code",
  "source": null,
  "diagnosis": "local_search is the only intra-route operator; 3 of 8 instances hit the time limit, suggesting O(n^3) scans.",
  "design_intent": "Restrict neighborhood to k-nearest candidates and use first-improvement with don't-look bits; keep the interface."
}

diagnosis 与 design_intent 各限 ≤60 词，不写代码。harness 只检查长度，不据此校验，
原样传给 Implementer 并写入 AttemptRecord。

### 4.5 AttemptRecord

{
  "attempt_id": 23, "method": "M1", "mode": "m1",
  "selected_algorithm_ids": ["M.m1.algorithm.7"],
  "proposal": { ...TargetProposal... },
  "proposal_valid": true,
  "patch_summary": {"root": "framework.solve_cvrp@4",
                    "upserted": ["operator.local_search@3", "framework.solve_cvrp@4"],
                    "removed": []},
  "outcome": "valid",
  "outcome_detail": "",
  "fitness": 1043.2, "base_fitness": 1062.3, "delta_pct": -1.8,
  "result_algorithm_id": "M.m1.algorithm.23",
  "evaluator_call_consumed": true,
  "llm_calls": {"proposer": 1, "implementer": 1}, "tokens": {"prompt": 4210, "completion": 1830},
  "timestamp": "..."
}

outcome 取值与定义：

outcome	含义	消耗 evaluator call
proposal_invalid	Proposer 输出非法（格式或规则）	否
parse_failure	Patch 文本无法解析	是
graph_invalid	依赖缺失/成环/违反 variant 约束/参数不一致/静态检查失败	是
compile_failure	Python compile() 失败	是
runtime_failure	全部实例运行抛异常	是
infeasible	运行完成但无实例得到可行解	是
timeout	所有实例超时且无可行 incumbent	是
valid / valid_truncated	至少一个实例得到可行解（部分实例可能失败，见 5.5 惩罚）	是
outcome_detail 存放截断后的错误信息（≤600 字符）：解析错误行号、校验器消息、
traceback 末 3 帧、或不可行诊断（"customer 17 missing; route 3 load 112 > 100"）。

### 4.6 SkillStats（library 内每个 skill 版本维护）
字段	更新规则
used_by	引用该版本的算法数（含失败算法）
best_fitness / mean_fitness	引用它的 valid 算法的 fitness 最优/均值
edit_attempts / edit_improved	以该版本为 target 的 edit_code/edit_parameter/replace/split 次数，及产生 valid 且 delta<0 的次数
edit_mean_delta_pct	上述改进尝试的平均相对变化（仅 valid 结果）
runtime_failures_attributed	traceback 最内层帧函数名 == 该 skill symbol 的 runtime_failure 次数
in_timeout_algorithms	引用它的算法中出现实例 timeout 的算法数
in_infeasible_algorithms	引用它的算法中出现实例 infeasible 的算法数
last_outcome	最近一次以它为 target 的 attempt 的 outcome
统计按 stable-name 也做聚合（stable_stats），用于跨版本判断"这个组件被反复修改是否有效"。

### 4.7 ExperienceNote（可选反思模块）

{"note_id": 5, "kind": "short_term|long_term", "text": "...", "support": [21, 22, 23], "created_at_attempt": 24}

## 5. CVRP 任务契约与执行环境
### 5.1 函数签名与 I/O

def solve_cvrp(coordinates, demand, capacity, incumbent):
    ...
    return routes

运行

coordinates: list[tuple[float, float]]，demand: list[int|float]，下标 0 为 depot，客户 1..n。
capacity: number。
返回 list[list[int]]，路线不显式包含 0；每个客户恰好出现一次；每条路线载重 ≤ capacity。
目标：欧氏距离路径总长（每条路线 depot→…→depot）。
无 primitive/evaluator API；距离、cost、可行性、构造、邻域、停止逻辑全部由生成代码实现。

### 5.2 预加载名称（白名单）
执行命名空间中预置以下名称，模型输出中的 import 语句在执行前被删除；引用白名单外的名称
在静态检查阶段被拒绝（graph_invalid，消息 "undefined name X"）。

名称	内容
np	numpy
math, random, itertools, time, heapq, collections, bisect, copy, functools, operator, statistics	标准库模块
rng	外部 seed 的 np.random.default_rng(seed)
TIME_LIMIT	float，单实例墙钟上限（秒），= solver_timeout_seconds
PARAMS_<symbol>	每个 skill 的参数字典，由 harness 从 parameters 生成
incumbent	通过函数参数传入，见 5.3
Python 内建	除黑名单（5.4）外的常用内建：len, range, min, max, sum, sorted, enumerate, zip, abs, float, int, list, dict, set, tuple, bool, round, reversed, any, all, map, filter, isinstance, print 等
random 与 np.random 由 harness 在子进程启动时以 --seed 派生的实例种子设置；生成代码不应重新 seed。

### 5.3 incumbent 通道
incumbent.solution = routes 触发 setter：copy.deepcopy(routes) 后序列化写入父进程可读的通道
（推荐：写临时文件后 os.replace 原子替换，或 multiprocessing 管道；每次赋值一次写入）。
赋值时不验证。父进程在以下时刻验证：
正常返回：验证返回值与最后一个 incumbent，取更好的可行解。
超时：kill 子进程，验证最后一个 incumbent。
无可行 incumbent 且超时 → 该实例 timeout。
生成代码应在得到首个可行解后立即发布，并在每次改进后更新。这一契约写入 Implementer prompt。

### 5.4 静态安全检查（AST）
拒绝：Import/ImportFrom（先剥离；剥离后引用白名单外模块名 → undefined name）；
属性名以 __ 开头；调用 eval, exec, compile, open, input, breakpoint, globals, locals, vars, getattr, setattr, delattr, __import__；引用 os, sys, subprocess, socket, pathlib, shutil, importlib, ctypes, signal, threading, multiprocessing；对 PARAMS_*、TIME_LIMIT、
模块名的赋值。

未定义名称检查：对每个 skill source 使用 symtable 获取其顶层函数内被引用且未在函数内绑定的
全局名称集合 G；要求 G ⊆ 白名单模块 ∪ 允许内建 ∪ {TIME_LIMIT, PARAMS_<self symbol>} ∪
图中所有 skill 的 symbol。G 与 skill symbol 的交集即该 skill 的 dependencies（第 7 节）。

### 5.5 执行与评分
每个训练实例在独立子进程中执行，墙钟上限 TIME_LIMIT，内存上限【配置项，默认 2 GB】。
每实例结果 status ∈ {ok, truncated_ok, runtime_failure, infeasible, timeout} 与 cost。
算法 fitness = 训练实例目标的聚合。【配置项】聚合方式（绝对 cost 均值 / 相对 gap 均值）、
失败实例惩罚（默认：该实例取 penalty_factor × 参考解 cost，penalty_factor=1.5）、
重复 seed 次数。这些由测评协议决定，harness 只需实现为可插拔函数 aggregate(per_instance)。
算法 status：所有实例失败时按多数失败类型；否则 valid（若有实例 truncated 则 valid_truncated）。

## 6. LLM 交互协议
### 6.1 Proposal（Proposer 输出）
允许模型先写 ≤150 词分析，再输出分隔行与 JSON：

<optional short analysis>
=== PROPOSAL ===
{"base_algorithm_id": "...", "scope": "...", "target_ids": [...], "action": "...",
 "source": null, "diagnosis": "...", "design_intent": "..."}

解析：取 === PROPOSAL === 之后的文本；若无分隔行，取最后一个平衡的 {...}。
解析失败 → proposal_invalid，不消耗 evaluator call；连续 max_invalid_proposals
【默认 8】次非法 → run stalled 终止。

### 6.2 Skill Patch Text Format（Implementer 输出）
放弃 JSON-string-of-Python。格式：

=== PATCH ===
root: framework.solve_cvrp
remove: operator.two_opt@1

=== SKILL operator.local_search ===
kind: operator
role: local_search
symbol: local_search
summary: First-improvement 2-opt and relocate restricted to k-nearest neighbors
parameters: {"k_nearest": 15}
parameter_space: {"k_nearest": {"type": "int", "low": 5, "high": 40}}
--- source ---
def local_search(routes, coordinates, demand, capacity, deadline):
    k = PARAMS_local_search["k_nearest"]
    ...
    return routes

=== SKILL framework.solve_cvrp ===
kind: framework
role: control
symbol: solve_cvrp
summary: Construct, then local search until deadline, publishing incumbents
parameters: {"time_fraction": 0.9}
--- source ---
def solve_cvrp(coordinates, demand, capacity, incumbent):
    ...

=== END ===

语法规则：

分节行正则 ^=== (PATCH|SKILL [A-Za-z_][\w.]*|END) ===\s*$。
PATCH 节：root:（必填）、remove:（可为空；逗号分隔完整 ID）。
SKILL <stable-name> 节：头部键值行 kind, role, symbol, summary, parameters, parameter_space
（后两者可省略，默认为 {}），随后 --- source --- 行，之后到下一个 === 行为 source。
parameters / parameter_space 为单行 JSON 对象。
不接受 interface: 与 dependencies: 行（若出现则忽略并记 warning）。
容错：source 首尾若有 ``` 围栏行则剥离；忽略 === END === 之后的内容；
行首尾空白剥离但 source 内部保持原样。
解析失败 → parse_failure，消耗 evaluator call，outcome_detail 记录错误行与原因，
供下次反馈。
Provider 若支持 structured output / function calling，可以把 6.1 的 JSON 交由服务端约束；
6.2 保持文本格式（代码不适合作为 JSON 字符串字段）。


10. 记忆与失败反馈
10.1 AttemptLog
追加写入 attempts.jsonl，每条为 4.5 的 AttemptRecord。提供查询：
recent_for_base(algorithm_id, k)、recent_for_target(stable_name, k)、last_n(n)。

10.2 失败反馈（不改变 evaluator-call 计数）
保持"每个完整候选消耗一次 evaluator call"的对齐口径，但把信息回传：

Proposer：对每个选中算法附 recent_attempts（最近 k_recent【默认 5】条以它为 base 的
attempt 一行摘要：mode、action、target、outcome、delta 或错误摘要）。prompt 明确要求避免重复
近期失败的 proposal。
Implementer：附 prior_failures：最近 k_fail【默认 3】条与本次 (base 稳定名, target
稳定名, action) 相同的失败 attempt 的 outcome + outcome_detail（含 traceback 末帧、
解析错误行、校验器消息）。prompt 要求避免同类错误。
同一 attempt 内不重试（对齐 baseline）。
10.3 可选：本地修复重试（非对齐口径）
local_repair_retries【默认 0】>0 时，parse_failure / graph_invalid / compile_failure
触发一次 Repair 调用（prompt.md §5.2），附原始输出与错误信息，产出新 patch；是否消耗
evaluator call 由 count_repair_as_eval【默认 true】控制。用于非对齐口径的对比实验。

10.4 可选：Reflector
reflection.enabled【默认 false】时，每 reflection.period【默认 4】个 attempt 调用一次
Reflector（prompt.md §5.1），输入：本周期 AttemptRecord 摘要、当前 ExperienceNotes。
输出：≤3 条 short_term note（下一周期使用后丢弃）、更新后的 ≤8 条 long_term note。
Notes 注入 Proposer（$experience_notes）与 Implementer（$implementation_notes）。
消耗 LLM call 与 token，不消耗 evaluator call。

11. 参数处理：两个版本
两版本共用同一机制：参数存于 parameters，source 通过 PARAMS_<symbol>["name"] 读取，
harness 编译时生成字典。差别在谁决定 edit_parameter 的新值。

11.1 Version A：parameter_mode = "llm"（对齐 baseline）
m2 / edit_parameter 由 Implementer 完成：输出 target 的新版本，parameters: 行含新值；
source 通常不变（允许为提升硬编码常量而改动）。
校验第 7 节第 7 步保证元数据与代码一致。
11.2 Version B：parameter_mode = "tuner"（LLM 外部调参）
Proposer 选定 target（edit_parameter）后不调用 Implementer；harness 调用 Tuner。
搜索空间：target 的 parameter_space；缺失时按默认规则推导：
float v>0 → [v/4, 4v] log 尺度；float v≤0 或 v=0 → [v−1, v+1]；int v → [max(1, v//2), 2v+1]；
bool → {True, False}；str → 仅当前值（不调）。
算法：【配置项】tuner.algorithm ∈ {random, successive_halving}，tuner.budget_evals
【默认 4】个配置；每个配置编译为一个候选算法并完整评估 = 1 evaluator call；
每个配置写一条 AttemptRecord（mode=m2, implementer="tuner"）。
最优配置成为 target 的新版本与新算法；其他配置的算法也进入 population 竞争（它们已消耗预算）。
Implementer prompt 在 tuner 版本中要求：创建/修改带参数节点时必须提供 parameter_space。
12. 预算与计数
Ledger 维护并在每条 AttemptRecord 中记录：

计数器	增加时机
evaluator_calls	每个完整候选（4.5 表中"是"的 outcome），含 tuner 的每个配置
llm_calls.{proposer, implementer, reflector, repair}	每次 API 调用
tokens.{prompt, completion}	每次 API 调用
wall_seconds.{llm, eval}	分项墙钟
停止条件：evaluator_calls ≥ evaluator_budget，或 stalled，或 Implementer 连续两次返回
完全相同（文本哈希）且失败的输出。【配置项】实验者可另设 llm_call_budget/token_budget
作为并行停止条件用于多口径对比。

13. 主循环伪代码
python

查看全部
def run(config, variant):                       # variant in {"m0","m1","m2"}
    lib, pop, log, ledger = Library(), Population(config.pop_size), AttemptLog(), Ledger()
    notes = ExperienceNotes()
    while ledger.evaluator_calls < config.evaluator_budget and not stalled(log):
        mode = next_mode(variant, pop, config)            # i1 until pop full, then cycle
        selected = sample_inputs(pop, mode, config)       # rank-based, with replacement

        if variant == "m0":
            proposal = harness_schedule(selected, cursor)  # 【配置项】
        else:
            prompt = build_target_prompt(variant, mode, selected, lib.stats, log, notes)
            raw = llm(prompt, role="proposer"); ledger.record(...)
            proposal = parse_proposal(raw)
            err = validate_proposal(proposal, variant, mode, selected)
            if err:
                log.append(Attempt(outcome="proposal_invalid", detail=err, eval=False)); continue

        if proposal.action == "edit_parameter" and config.parameter_mode == "tuner":
            for cfg in tuner.propose(target, config):     # each = 1 evaluator call
                artifact = compile_with_params(base, target, cfg)
                result = evaluate(artifact); register(result)
            continue

        ctx = local_context(base, proposal, selected)      # target, deps, dependents, donor
        prompt = build_implementation_prompt(variant, proposal, ctx, log.prior_failures(...), notes)
        raw = llm(prompt, role="implementer"); ledger.record(...)
        patch, perr = parse_patch(raw)
        if perr: register_failure("parse_failure", perr); continue    # consumes eval call

        artifact, gerr = lib.materialize_and_validate(base, patch, variant, proposal)
        if gerr: register_failure(gerr.kind, gerr.msg); continue

        result = evaluate(artifact)                        # subprocess per instance
        register(result)                                   # pop, lib.stats, log, ledger

        if config.reflection.enabled and log.size % config.reflection.period == 0:
            notes = reflect(log.last_n(period), notes)

运行

register_failure 也要更新 SkillStats（runtime 归因、edit_attempts）和 AttemptLog，
并把失败信息保留供 10.2 反馈。

14. 配置文件 configs/experiment.json
json
{
  "variant": "m1",
  "seed": 0,
  "train_instances": ["data/train/*.vrp"],
  "pop_size": 10,
  "selection_num": 2,
  "evaluator_budget": 200,
  "solver_timeout_seconds": 20,
  "memory_limit_mb": 2048,
  "aggregate": {"type": "mean_relative_gap", "penalty_factor": 1.5, "repeats": 1},
  "dedup_policy": "reject",
  "parameter_mode": "llm",
  "tuner": {"algorithm": "random", "budget_evals": 4},
  "memory": {"k_recent": 5, "k_fail": 3},
  "reflection": {"enabled": false, "period": 4},
  "local_repair_retries": 0,
  "count_repair_as_eval": true,
  "max_invalid_proposals": 8,
  "llm": {"model": "...", "temperature_proposer": 0.7, "temperature_implementer": 0.2,
          "max_tokens": 6000},
  "m0_schedule": {"...": "【配置项】"}
}

15. 日志与产物
mipsasm
runs/<run_id>/
  config.json
  attempts.jsonl            # AttemptRecord
  llm_calls.jsonl           # prompt、raw response、provider id、tokens、nonce
  library/<stable>@<v>.json # GeneratedSkill + SkillStats 快照
  algorithms/<algo_id>.py   # 编译源码
  algorithms/<algo_id>.json # SkillGraphArtifact
  population_trace.jsonl    # 每个 attempt 后的 population 摘要
  notes.jsonl               # ExperienceNotes（若启用）
  summary.json              # 最佳算法、曲线、预算计数

16. 复现检查清单
用一个手写两层算法跑通 7 节流水线（版本分配、依赖推导、PARAMS 注入、静态检查、编译）。
验证子进程 incumbent 通道：故意死循环的算法应在 TIME_LIMIT 后返回最后 incumbent。
验证 5.4 黑名单与 undefined name 检查（含 import heapq 被剥离后 heapq 可用）。
用固定 mock LLM 回放 llm_calls.jsonl 应复现同一 run（除墙钟相关 fitness 噪声）。
检查 M1 下 subskill 或 operator 依赖 operator 被拒绝；M2 下允许。
检查 proposal 校验表（8.2/8.3）对每种非法组合给出可读消息。
检查 AttemptLog 反馈渲染在 Proposer/Implementer prompt 中出现。
切换 parameter_mode 两个版本，确认 m2 路径分别调用 Implementer / Tuner，预算计数正确。