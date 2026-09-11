# SKOPT：基于 Skill Graph 的自动算法设计

SKOPT0、SKOPT1、SKOPT2 从空 population 和空 skill library 开始，在单次运行内生成、评估和演化算法。核心实现独立于旧 `skill_agent`、EoH、BEAM 和 `cvrp_lab`，默认只读取仓库中现有的 BEAM 格式数据文件。

## 方法

| 方法 | Target 决策 | 算法表示 |
|---|---|---|
| SKOPT0 | 固定顺序，仅调用 Implementer | 根 framework → operators 两层图 |
| SKOPT1 | Target Proposer → Implementer | 固定两层图 |
| SKOPT2 | Target Proposer → Implementer | 可改变结构的多层 DAG |

`search.py` 共用候选实现、评估、population 更新与恢复流程。SKOPT0 初始化后依次修改 framework 和按 ID 排序的 operators，先 edit_code，再 edit_parameter，游标在整个运行中递增。SKOPT1/2 初始化使用 `i1`，随后循环 `e1 → e2 → m1 → m2`。这里的小写 m1/m2 是搜索操作名称，不是方法名。

选择按 objective 排序，权重为 `1 / (rank + population_size)`；e1/e2 有放回选择 `selection_num` 个输入。存在有效算法时只从有效个体中采样，否则使用结构有效的 graph。population 按平均训练成本升序截断。

Skill 包含稳定名称、版本、函数源码、参数和依赖。LLM 输出稳定名称，harness 分配不可覆盖的版本，并重写新节点间引用。节点源码仅包含一个声明的顶层函数；算法编译按依赖拓扑顺序拼接。SKOPT0/1 严格要求一个根 framework 和没有依赖的 operators；SKOPT2 允许 subskill 和多层依赖，但拒绝环、缺失依赖及重复函数符号。

Target Proposer 只读取 graph 元数据。通过校验后，Implementer 获得目标、邻接节点及显式 donor 的局部源码。参数搜索操作 m2 必须选中一个拥有参数的节点。模型参数修改必须同步反映在 Python 源码中。

不提供种子算法、外部 skill 知识库或跨运行 memory。四个搜索阶段仅用于事后统计，不进入 prompt。

## CVRP 数据与输出

任务代码和任务 prompt 位于 `task/CVRP`。数据直接从 JSON 读取，不经过旧 manifest、随机实例生成或 split 索引链。格式为 `{"instances": [...]}`，也接受实例数组；每个实例包含：

```json
{
  "name": "example",
  "distance_matrix": [[0, 2, 7], [2, 0, 3], [7, 3, 0]],
  "demands": [0, 1, 1],
  "capacity": 2,
  "reference_cost": null
}
```

读取距离矩阵，不重建坐标或重新计算欧氏距离。输入检查矩阵维度、对称性、有限非负成本、零对角线、需求和容量。求解器收到 NumPy 距离矩阵、NumPy 需求数组和浮点容量的副本。

输出必须显式包含 depot 0，例如 `[[0, 1, 2, 0]]`；每个客户出现一次，路线首尾为 0、中途不能出现 0，且载重不超过容量。上例成本为 12。评估器独立校验路线并按原始距离矩阵计费，不修复解。

`reference_cost` 是可选参考解成本，可以来自外部 solver、已知最优值或其他基准算法，不一定是最优值。当前默认数据中该字段为空。SKOPT 保留它作为元数据，优化所有训练实例的平均路线成本，不计算 gap，也不把参考成本传入生成算法。

## 两个执行版本

**plain**：`solve_cvrp(distance_matrix, demands, capacity)`。只评估返回值，没有 incumbent 对象，不设置求解超时；生成算法自行决定有限的停止条件。

**anytime**：`solve_cvrp(distance_matrix, demands, capacity, incumbent)`。赋值 `incumbent.solution` 会复制并发布解快照。正常结束时比较返回值和最后一个快照，取较好的可行解；达到单实例时限后终止子进程，验证最后一个快照。最后快照无效时不会回退到更早的快照；没有可行快照的超时记为失败。运行异常也记为失败。时限包括子进程启动时间，默认 20 秒。

两个版本均使用独立子进程、相同显式 depot 输出和矩阵评估。进程隔离及 AST 检查不等同于操作系统安全沙箱。预加载 np、rng、math、random、itertools 和 time；harness 从外部设置随机种子。生成代码的 import 在编译前移除。

## 运行

在仓库根目录安装依赖并校验配置；这些命令不调用 LLM：

```powershell
python -m pip install -r SKOPT/requirements.txt
python -m SKOPT --validate
python -m SKOPT --runtime anytime --validate
```

使用环境变量设置服务地址、模型和密钥：

```powershell
$env:SKOPT_API_ENDPOINT = "https://your-provider.example/v1"
$env:SKOPT_MODEL = "your-model"
$env:SKOPT_API_KEY = "your-key"
python -m SKOPT --method SKOPT0 --runtime plain --execute-llm
python -m SKOPT --method SKOPT1 --runtime plain --execute-llm
python -m SKOPT --method SKOPT2 --runtime anytime --execute-llm
```

支持 `--data`、`--evaluator-calls`、`--pop-size`、`--selection-num`、`--seed`、`--record-level detail` 和 anytime 使用的 `--solver-timeout`。API 请求超时单独通过 `--api-timeout` 设置，与求解超时无关。响应要求 JSON object，temperature 为 0；本地解析和校验决定响应是否有效。网络失败会保存状态，不自动重复可能已经计费的请求。

也可以从任意工作目录使用任务入口：

```powershell
python D:/study/code_cloud/auto_form/SKOPT/task/CVRP/run.py --validate
```

公共默认值在 `config.json`；数据路径和 anytime 时限在 `task/CVRP/config.json`。`--config FILE` 可覆盖这些字段，其中 data_path 相对该配置文件解析；命令行 `--data` 相对当前工作目录解析。命令行覆盖优先级最高。plain 中的求解时限统一为空。

离线演练可用 `--responses FILE`，文件是按实际调用顺序排列的 JSON 响应数组。SKOPT0 初始化只需一个 patch；SKOPT1/2 则依次需要 target proposal 和 patch。此选项不调用网络，也不自动向模型注入种子算法。离线 token 使用量标为 null。

## 结果与恢复

每次新运行自动生成上海时区的微秒时间戳目录，不需要 run_id 或 run_index：

```text
SKOPT/results/CVRP/plain/SKOPT1/<model>/20260909_153012_123456/
SKOPT/results/CVRP/anytime/SKOPT2/<model>/20260909_153012_123456/
```

目录没有 eval_xx 层。预算、seed 和所有有效配置记录在 run.json；时间戳不会决定随机种子。目录冲突时追加序号，已有结果不会覆盖。

- `run.json`：配置、数据/prompt 指纹、状态、候选指标、LLM prompt/原始响应/token、proposal 拒绝原因和 population。
- `candidates/*.py`：每个 evaluator call 的最终完整算法源码；生成失败时为空文件。
- `best.py`：当前最好的有效算法源码。源码依赖上述预加载执行环境。
- `checkpoint.pkl`：skill library、population、随机状态、调度游标、pending 响应和已完成的评估/LLM 记录。

每个完整候选消耗一个 evaluator call，包含 JSON/graph 生成失败、编译失败、运行失败或不可行解。非法 target proposal 不消耗 evaluator call，但保留 LLM 记录；连续非法 proposal 和重复非法 Implementer 响应有停止保护。所有实例均可行时才给出该候选的平均训练成本。

恢复命令只需要已有目录，自动读取保存的配置：

```powershell
python -m SKOPT --resume "D:/study/code_cloud/auto_form/SKOPT/results/CVRP/plain/SKOPT1/<model>/<timestamp>" --execute-llm
```

恢复时检查配置、数据内容和 prompt 内容。已完成候选不重评；已返回的 Proposer/Implementer 响应会复用，尚未返回的 API 请求重新发起。完成各阶段后保存 checkpoint；进程被强制中止时，只能恢复到最后持久化的状态。

只读取本项目自己生成且可信的 pickle checkpoint。旧 M 系列 checkpoint 不兼容新的命名、接口和输出约定。密钥从环境变量读取，不写入 checkpoint 或 run.json。离线恢复使用原来的完整 `--responses FILE`，程序跳过已经记录的响应。

## 验证

```powershell
python -m pytest SKOPT/tests -q
```

测试覆盖版本与图约束、三种搜索方法、CVRP 矩阵与显式 depot 路线、plain/anytime 执行、超时快照、预算、自动结果目录和中断恢复。历史目录中的 EoH/BEAM 实现不参与 SKOPT 运行。

## 实验软预算

三种预算同时生效，任意一项达到或超过上限，就在当前操作返回后停止：

```powershell
python -m SKOPT --method SKOPT1 --runtime plain --wall-time-seconds 3600 --total-tokens 1000000 --evaluator-calls 200 --execute-llm
```

- `wall_time_seconds` / `--wall-time-seconds`：累计实验时间（秒），包括初始化、LLM 等待、算法评估和中间保存。恢复时接续已记录耗时，不计停机间隔。
- `total_tokens` / `--total-tokens`：所有已返回 LLM 调用的输入加输出 token；非法 proposal、非法实现也计入。优先使用服务商 total_tokens，缺失时可由完整的输入/输出 token 求和；用量仍未知且启用 token 预算时，以 token_usage_unavailable 停止，不将未知值当零。
- `evaluator_calls` / `--evaluator-calls`：保留原有完整候选计数口径，生成失败、编译失败、运行失败也占一次。

时间和 token 预算默认 null，评估次数默认 200。可通过配置 JSON 将任一预算设为 null，关闭该项；至少启用一个预算。关闭评估次数限制后，不再输出依赖固定次数上限的四阶段统计。

这是软预算：不强行中断 LLM 请求，也不在某个实例结束后截断整个候选评估。响应返回后先记录响应及用量，超预算则不进入后续阶段；候选在全部训练实例上评估完毕后先更新结果和 population，再决定是否停止。允许最后一次操作超额，run.json 中 budget.limits、budget.used、budget.stop_reasons 记录上限、实际用量和触发项，stop_reason 为 budget_exhausted。预算结束属于正常完成。

API 请求超时和 anytime 的单实例时限继续独立生效。plain 没有单实例时限，算法不返回时仍会等待。服务端未返回的请求可能产生无法获取的 token 用量，结果仅报告已获取的用量。最终清理与保存发生在预算检查之后。

checkpoint 同时保存预算累计耗时；已耗尽预算的目录恢复后不会重新调用 LLM 或评估。此功能使用 skopt-checkpoint-v2；旧 v1 checkpoint 缺少累计耗时，不能直接恢复。
