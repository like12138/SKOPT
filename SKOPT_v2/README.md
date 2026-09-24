# SKOPT_v2：基于可组合函数 Skill 的自动算法设计

从空 skill library 开始，由 LLM 生成算法并拆分为包含子函数占位声明的
Python 函数。初始化获得指定数量的可行算法后，在名称/版本图上采样，
通过已有版本重新组合，或实现新的函数版本，持续优化验证集 fitness。
不导入旧 SKOPT/BEAM 搜索实现，不读取或评估测试集。

## 快速开始

在仓库根目录执行（Python 3.10+，当前已在 Python 3.13 / Windows 验证）：

```powershell
python -m pip install -r SKOPT_v2/requirements.txt
python -m SKOPT_v2 --validate

$env:SKOPT_API_ENDPOINT = "https://your-provider.example/v1"
$env:SKOPT_MODEL = "gpt-5.4-mini"
$env:SKOPT_API_KEY = "your-key"
python -m SKOPT_v2 --runtime anytime --execute-llm
python -m SKOPT_v2 --runtime plain --execute-llm
```

Endpoint 使用 OpenAI-compatible Chat Completions。三个生成阶段都请求普通文本并返回
Python 源码，不要求 provider 支持 `response_format`。支持完整 `/chat/completions`
URL、`/v1` URL 或服务根 URL。
可以用 `--endpoint`、`--model` 覆盖环境变量，密钥只从环境变量读取。
环境变量名称由 `api_key_env` 配置，默认 `SKOPT_API_KEY`。
`--execute-llm` 用于明确区分在线执行与离线响应回放。

## 默认参数与预算

| 参数 | 默认值 | 含义 |
|---|---:|---|
| `initial_algorithms` | 10 | 初始化须得到的成功算法数，失败和重复候选不补足数量 |
| `max_depth` | 3 | Framework、Component、Subcomponent 三个函数深度 |
| `max_names` | 30 | 不包含任务入口的 skill 名称容量；实现版本不限 |
| `max_children` | 4 | 每个版本最多四个声明在 children 中的算法算子槽位（局部工具函数不计入） |
| `sampling` | node | `node` 或 `edge` |
| `exploration` / `temperature` | 1 / 1 | 节点探索系数 C 与 softmax 温度 |
| `evaluations` | 30 | 完整验证集评估次数，包含初始化和评估失败 |
| `wall_seconds` | 7200 | 累计实验时间，包含生成、重试、拆分、评估和保存 |
| `tokens` | 10000000 | 所有已返回 LLM 请求的输入加输出 token |
| `evaluation_seconds` | 120 | **一个完整数据集评估的求解额度** |
| `startup_seconds` | 30 | 每个实例子进程启动等待上限，另计实验耗时 |
| `api_timeout` | 300 | 每次 API 请求的网络超时 |
| `api_max_retries` | null | endpoint 默认无限重试；0 表示不重试 |
| `repair_retries` | 2 | 一个阶段的无效 LLM 输出最多额外修复两次 |
| `seed` | 42 | 图采样与算法运行随机种子 |

三类实验预算同时生效，任意达到上限时停止启动新的阶段。允许正在进行的
LLM 请求返回，或正在进行的**整个数据集评估**完成，然后停止。响应先记录
usage；评估先记录结果、更新成功算法 credit，再检查停止条件。
初始化失败会继续无参考生成，但预算到达时可在未得到 10 个成功算法前停止。

生成/结构校验失败不占评估次数；实际执行验证集的失败算法占一次。
缓存命中不占评估次数、不更新 credit、不增加初始化成功数量。
缓存键包括去除注释/docstring 后的 AST、数据指纹、运行模式、时限和种子。
更一般的语义等价不作自动判断。

API 连接错误、超时、HTTP 408/429/5xx 按 1、2、4…最多 30 秒退避重试。
重试间检查实验预算，401/403 等非暂时 HTTP 错误直接保存现场并报错。
格式错误进入候选修复流程，不当成 endpoint 连接错误。
服务端 usage 缺失且启用 token 预算时，以 `token_usage_unavailable` 保存并停止；
不会将未知用量当作零。没有返回结果的请求可能在服务端发生费用，无法追溯的
消耗不计作已知 token。

通过 JSON 配置覆盖默认值，路径相对该配置文件解析；命令行路径相对当前目录：

```powershell
python -m SKOPT_v2 --config experiment.json --sampling edge --execute-llm
python -m SKOPT_v2 --evaluations 30 --wall-seconds 7200 --tokens 10000000 --api-max-retries 5 --execute-llm
```

配置中将某项预算设为 `null` 可关闭它，至少保留一项。
仅有评估预算时，持续生成失败或重复候选不会消耗该预算，因此推荐保留时间上限。

## CVRP 与两个执行版本

默认只加载 `BEAM/data/validation.json`。该文件当前包含两个实例，
每个 50 个客户和一个仓库，没有 reference cost。

- `plain`：`solve_cvrp(distance_matrix, demands, capacity)`，正常返回路线。
- `anytime`：`solve_cvrp(distance_matrix, demands, capacity, incumbent)`，
  通过 `incumbent.solution = routes` 或 `incumbent.submit(routes)` 提交路线，
  `incumbent.time_limit` 为当前实例额度（秒）。

N 个实例分别获得 `evaluation_seconds / N` 秒，因此当前默认每个 60 秒。
子进程 ready 握手后开始求解计时，启动开销不占求解额度，但占实验总时间。
各实例独立执行；未使用的份额不转移。输入为 NumPy 距离矩阵、需求数组和容量。
输出为包含仓库 0 的路线列表，例如 `[[0, 1, 4, 0], [0, 2, 3, 0]]`。
每个客户恰好访问一次，各路线满足容量，按原始矩阵独立重算路线长度，不自动修复。

Anytime 在父进程验证每次提交，始终保留最佳可行解；无效或较差的新提交不会覆盖它。
正常返回的解也参与比较。超时或算法异常时，已经提交的可行解仍可使用。
Plain 超时没有可用返回值，判为失败。全部实例可行时：

```text
objective = mean(每个实例的总路线长度)
fitness = -objective
```

提供 np、rng、math、random、itertools、time、collections、heapq、functools、bisect。
各实例使用固定且不同的种子，候选间一致。子进程隔离和 AST 检查不是操作系统安全
沙箱；生成代码仅应在合适的实验环境执行。运行器限制捕获的文本输出，并清理超时进程。

## Skill、采样与信用分配

`solve_cvrp` 的不同版本就是不同 framework。名称节点与实现版本节点组成一个
函数深度，虚拟版本代表为当前名称生成新实现。版本保存输入签名、稳定输出语义、描述、源码、
有序子函数槽位和评估统计；`max_depth` 记录成功组合中观察到的最大子树高度。
实际组装仍逐路径检查当前深度，不能用较浅位置录入的版本突破深度限制。

包含关系保存在版本的 `children` 中，实现关系保存在名称的 `versions` 中。
相邻组合边的键为 `[父版本, 槽位位置, 左版本, 右版本]`，只计算一阶邻居。
跨版本名称依赖必须保持无环。同名 skill 的输入签名和 output 必须一致，功能语义由 prompt 明确要求；
harness 可机械验证接口和代码，不能证明自然语言语义完全相同。

新版本暂存在候选中，只有整个验证集通过才一次性入库。失败不入库，不更新任何
节点/边 credit。一次成功评估向 ROOT、参与的名称/版本和相邻边分配同一个 fitness，
每个节点或边在同一评估中只计一次。`n` 为有效完整评估次数，`m2` 用于在线方差计算：

```text
best = 最大 fitness
average = 有效完整评估 fitness 均值
exploitation = 样本 std（n >= 2），否则继承当前包含路径的父节点
score_v = best + average + C * exploitation
score_e = best + average
```

ROOT 不足两次有效结果时探索项为 0。两次及以上结果相同，std=0 是有效值。
虚拟版本 best/average 为当前 ROOT average，探索项为所有真实节点最大可用 std
乘以函数深度。未评估的边使用端点统计均值，包括虚拟端点。
`exploitation` 存盘值表示最近更新路径，采样时会重新按当前路径计算父节点继承，
避免共享节点只有一个固定父节点的假设。

节点模式按分数 softmax 抽取版本；边模式在同父版本的邻接边候选中采样并屏蔽
端点冲突的边，直到相邻槽位一致。没有相邻边时回退节点采样。根版本用节点采样。

需要实现时，e1/e2/m1/m2 等概率选择。父代限同名版本，按 best fitness 降序排名，
轮盘赌权重严格为 `1/rank`。e1/e2 无放回选择两个参考版本，m1/m2 选择一个。
不足两个版本的 crossover 降级为无参考生成，并记录原因。

Implementer 每次只实现一个目标，可同时返回完整实现的顶层 proposed components；
harness 从直接函数调用推导依赖，并在深度或名称容量不允许固化时将 proposal 机械内联。
已有 library skill 只按通用名称调用，由 harness 选取约束内 best 版本。
图采样已经绑定的版本保持不变。
初始化先生成完整代码，再调用 splitter，随后只评估拆分组装后的代码。merger 不启用。

## Prompt 与模块

全部 prompt 正文集中存放于 `prompt/`，按共享规则、算子、问题三个层次组织：

```text
prompt/
├─ common/
│  ├─ implementer.txt           # Skill 实现协议、A/B 限制、输出格式
│  ├─ splitter.txt              # 初始化算法拆分、抽象和名称复用
│  ├─ execution_environment.txt # Python 执行环境和代码约束
│  └─ repair.txt                # 按原任务修复无效响应
├─ operators/
│  ├─ initialize.txt            # 无参考生成完整算法
│  ├─ fresh.txt                 # 无参考生成指定函数的新版本
│  ├─ e1.txt                    # 两个参考版本，探索不同算法机制
│  ├─ e2.txt                    # 两个参考版本，提炼并合成新实现
│  ├─ m1.txt                    # 一个参考版本，修改算法逻辑
│  └─ m2.txt                    # 一个参考版本，修改参数或评分表达式
└─ tasks/CVRP/
   ├─ description.txt           # 输入、可行性、成本与评估目标
   ├─ plain.txt                 # plain 签名、返回值、限时
   └─ anytime.txt               # anytime 签名、解提交、限时
```

每次请求由 `tools/prompts.py` 选择模板并注入结构化上下文：

| 阶段 | 选用的任务模板 | 输出 |
|---|---|---|
| 初始化 | `operators/initialize.txt` | 含一个完整入口函数的 Python 源码 |
| 拆分 | `common/splitter.txt` | 含入口和拆出 skill 的完整 Python 源码 |
| 单目标实现 | `common/implementer.txt` + 当前目标的一个算子模板 | 目标及可选 proposed components 的 Python 源码 |
| 修复 | 保留该阶段原模板与算子，附加 `common/repair.txt` | 完整替换原响应 |

各阶段共用执行环境、CVRP 基础描述及当前运行模式的模板。单目标不会读取未选中的
算子文本；存在多个 pending targets 时会依次发起单目标 implementer 请求。
初始化不加载 skill 实现协议或进化算子；splitter 不加载进化算子。修复保持原算子及
参考版本；crossover 降级时只加载 `fresh.txt`，原始请求算子仍在父代选择日志中保留。

CVRP 基础描述主要沿用 `SKOPT/task/CVRP/prompt/description.txt`，并改为验证集平均
路线长度及负 fitness。两个执行模式的文本按新版运行器重写：plain 有限时；120 秒
属于整个数据集；子进程启动不占求解额度；anytime 保留最佳可行提交。运行时读取
新版自身的文件，不依赖旧 SKOPT 的 prompt。`description.txt` 首段同时作为入口函数
的简短描述，消除 harness 中硬编码的自然语言任务说明。

Python 代码只保留模板选择、结构化数据、函数接口及机械校验；自然语言指令、
输出协议说明和修复指令都在上述文本文件中。校验异常字符串作为诊断数据传入修复模板。

初始化、splitter 和 implementer 都直接输出 Python 源码。Splitter 拆出的 skill 以及
implementer 提议固化的 component 位于目标函数之外，并使用一行
`Role / Inputs / Output` docstring。Harness 在输入边界解析顶层函数及其直接调用关系，
将它们转换为内部 `name, signature, output, description, code, children` spec，再按版本树装配。
Implementer 对已有 library skill 只写通用名称调用，不返回其定义；harness 使用当前
位置可装配且 best fitness 最高的版本。普通 helper 保持完整的嵌套函数。
独立版本化的子 skill 必须通过参数传递数据或 callable 依赖，不能捕获调用者局部变量或隐式调用调用者的工具函数。完整实现的局部工具函数（例如 route_load、route_cost、total_cost、publish）保留在所属 skill 中，可以使用该 skill 的局部变量及其他工具函数；不列入 children，不占 child 数量、skill 名称容量或图深度，也不单独获得版本或 credit。叶子 skill 同样可以包含工具函数。Splitter 按可优化的算法决策选择抽象边界，而非机械提取所有函数；拆出 skill 总数超过 `max_children`（默认 4）时仍允许装配，但会将 `split_children_exceeded` 写入候选 violation、事件和汇总计数。Implementer 仍将每个实现的 children 上限作为硬约束。

根目录只有入口与 engine，支持代码分布在 `config/`、`core/`、`tools/`、
`evaluation/`、`tasks/`。新增问题时实现 `tasks/base.py` 的协议、在
`tasks.TASKS` 注册适配器，并新增 `prompt/tasks/<任务名>/` 下的描述和运行模式模板；
任务决定入口、输入和解的成本校验，
搜索、预算、LLM、持久化模块共用。当前内置适配器只有 CVRP。

## 日志、结果和断点续跑

目录使用北京时间，模型名称中的路径分隔符等字符会替换为下划线：

```text
SKOPT_v2/results/CVRP/anytime/gpt-5.4-mini/20260910_000456_932050/
├─ config.json
├─ summary.json
├─ checkpoint.json
├─ library.json
├─ events.jsonl
├─ evaluations.jsonl
├─ llm_calls.jsonl
├─ requests/<请求编号>.json
├─ best.py
└─ candidates/<候选编号>/
   ├─ generated.py             # 初始化生成的完整代码
   ├─ assembled.py             # 使用记录的版本组装后的代码
   ├─ composition.json         # 组合树、暂存新版本与采样轨迹
   └─ result.json
```

控制台每次完整评估后打印北京时间、实验耗时、预计剩余时间、评估次数、best/current
fitness；没有可行解时打印简短错误。等待 LLM 和求解器时每 15 秒打印进度。
ETA 使用可用预算的消耗速度估计最早到达的上限，不能保证准确。

Summary 区分新版本实现候选次数、目标版本数、实现请求和修复次数、纯重组合候选
次数、各类成功/失败、实际入库版本、重复/缓存、初始化进度、算子目标与成功归因、
失败原因、token、LLM 调用、求解进程耗时、最优值轨迹和停止原因。
初始化根版本在生成时计入目标数，splitter 成功返回的额外组件加入目标数。
多目标候选只增加一次候选次数，但增加多个目标数；修复不重复增加目标数。
`evaluations.jsonl` 包含所有完成候选，使用 `evaluated/cached` 区分真实数据集调用。
算子统计按目标归因，一个候选可以归因到多个算子。
`actual_evaluations_by_origin` 和 `unique_feasible_algorithms_by_origin` 分别按新版本实现/
纯重组合统计实际评估数与去重后的可行算法数；它们排除缓存命中，便于分析真正的新算法。
`backend` 区分在线 endpoint 与离线回放；离线 usage 来自响应文件，不是实际服务商消耗。

```powershell
python -m SKOPT_v2 --resume "SKOPT_v2/results/CVRP/anytime/gpt-5.4-mini/20260910_000456_932050" --execute-llm
```

恢复使用 checkpoint 中保存的配置，检查数据和所有 prompt 指纹，不接受运行配置
覆盖。随机状态、阶段游标、已返回响应、已完成实例和累计预算一并恢复。
指纹递归覆盖 `prompt/` 下的全部 `.txt`，新增、删除或修改子目录模板都会被检测。
本次目录与指令调整改变了实验 prompt，旧扁平布局的 checkpoint 不能直接在新版代码
下续跑；请为新版 prompt 新建实验，旧实验结果保留，不自动混用两套指令。
已完成实例不重跑，整个数据集只计一次，credit 只更新一次。累计实验耗时不包含停机。
未完成的请求或实例会重新执行；预算已经耗尽则不启动新阶段。
按 Ctrl+C 保存并退出，强制结束只能恢复到最近持久化点。

`requests/*.json` 为响应持久化原始记录；响应返回后即原子写入，随后更新 checkpoint。
若恰好在两者之间中断，恢复时复用记录、补记 token。`checkpoint.json` 是唯一计数
真源，`evaluations.jsonl` 会由它重建，避免重复计数。日志事件可能出现中断窗口内
的重复事件，可用 candidate_id/request_id 关联去重。密钥不写入日志或 checkpoint。
每次请求的 `prompt_metadata` 保存模板清单、阶段、运行模式、是否修复，以及每个
目标实际使用的算子；它与完整 prompt 一起存入待执行 checkpoint、`requests/*.json`
和 `llm_calls.jsonl`。恢复复用原请求及其元数据，不重新抽取算子，也不重新组装待执行
请求；已有响应的模板选择不匹配时会拒绝复用，避免日志和执行语义不一致。

## 离线回放与测试

`--responses FILE` 接受按调用顺序排列的 JSON 数组，不连接 endpoint，也不向 prompt
加入种子算法。初始化顺序为 initialize、splitter，随后由采样决定 implementer 调用。
支持裸响应，或带用量的包装：

```json
[
  {
    "response": {"description": "...", "code": "def solve_cvrp(...): ..."},
    "usage": {"prompt_tokens": 100, "completion_tokens": 200, "total_tokens": 300}
  }
]
```

裸响应 usage 未知，使用时应在离线配置中设 `tokens: null`，否则按未知用量规则停止。
离线恢复必须提供原始完整文件，程序根据已完成请求数定位，并验证文件指纹。

```powershell
python -m SKOPT_v2 --responses responses.json --config offline.json
python -m pytest SKOPT_v2/tests -q
```

测试使用小型验证实例和脚本化响应，覆盖真实子进程的 plain/anytime 超时与最佳解、
图约束与 credit、父代概率、节点/边采样、单/多目标生成、失败隔离、预算与断点恢复。
这些检查不代表已完成在线模型算法质量实验。
