# SKOPT_v2：基于 Skill Library 的自动算法优化

SKOPT_v2 使用大语言模型生成、拆分和改进算法，并把可复用的算法组件保存为带多个实现版本的 **skill library**。搜索过程从若干初始化算法开始，在已有 skill 版本之间进行组合采样，或要求 LLM 为指定 skill 生成新版本，再通过验证集评估结果更新各节点、版本和组合边的统计信息。

当前内置任务为 CVRP（容量约束车辆路径问题），支持 `plain` 和 `anytime` 两种算法运行模式。

## 主要特性

- 从空 library 开始自动生成初始化算法。
- 使用 splitter 将完整算法拆分成入口函数和可复用 skill。
- 使用 implementer 每次实现一个目标 skill，并可提出值得固化的新组件。
- 同一 skill 可以保存多个实现版本，但必须保持相同的函数签名和输出语义。
- 支持基于节点统计或相邻组件边统计的组合采样。
- 纯重组候选采用无放回搜索，避免重复评估相同的版本树组合。
- 使用独立子进程运行生成代码，支持求解超时、结果校验和 anytime incumbent。
- 保存完整 prompt、原始 LLM 响应、候选代码、组合树、评估记录和断点状态。
- 控制台日志同步写入实验目录下的 `run.log`。

## 环境准备

建议使用 Python 3.12 或更高版本。在仓库根目录 `auto_form` 下执行：

```powershell
python -m pip install -r SKOPT_v2/requirements.txt
```

默认验证数据为：

```text
SKOPT_v2/data/cvrp/validation.json
```

可以先验证配置和数据是否可用，不会调用 LLM：

```powershell
python -m SKOPT_v2 --validate
```

该命令会输出最终配置、验证实例数量，以及每个实例分配到的求解时间。

## 连接 LLM 服务

SKOPT_v2 调用 OpenAI-compatible Chat Completions 接口。PowerShell 中可以这样设置：

```powershell
$env:SKOPT_API_ENDPOINT = "https://your-provider.example/v1"
$env:SKOPT_MODEL = "gpt-5.4-mini"
$env:SKOPT_API_KEY = "your-api-key"
```

然后启动实验：

```powershell
python -m SKOPT_v2 --runtime anytime --execute-llm
```

或者运行普通返回模式：

```powershell
python -m SKOPT_v2 --runtime plain --execute-llm
```

`SKOPT_API_ENDPOINT` 可以是服务根地址、以 `/v1` 结尾的地址，或完整的 `/chat/completions` 地址。API key 只从环境变量读取，不会写入结果文件。

也可以通过命令行指定 endpoint 和模型：

```powershell
python -m SKOPT_v2 `
  --endpoint "https://your-provider.example/v1" `
  --model "gpt-5.4-mini" `
  --runtime anytime `
  --execute-llm
```

## 配置实验

默认配置位于 [`config/default.json`](config/default.json)。当前主要默认值如下：

| 参数 | 默认值 | 含义 |
|---|---:|---|
| `task` | `CVRP` | 当前实验任务 |
| `runtime` | `plain` | `plain` 或 `anytime` |
| `initial_algorithms` | 10 | 初始化阶段要求获得的成功算法数量 |
| `max_depth` | 3 | skill 组合树的最大函数深度 |
| `max_names` | 30 | 除任务入口外最多保存的 skill 名称数 |
| `max_children` | 4 | 单个实现允许声明的最大 child skill 数 |
| `sampling` | `node` | `node` 或 `edge` 采样 |
| `exploration` | 1.0 | 采样分数中的探索系数 |
| `temperature` | 1.0 | softmax 采样温度 |
| `evaluations` | 1000 | 完整验证集实际评估次数上限 |
| `wall_seconds` | 72000 | 整个实验累计运行时间上限 |
| `tokens` | 10000000 | 已返回 LLM 请求的累计 token 上限 |
| `evaluation_seconds` | 120 | 一次完整验证集评估的总求解时间 |
| `startup_seconds` | 5 | 每个实例的子进程启动等待上限 |
| `api_timeout` | 300 | 单次 LLM HTTP 请求超时 |
| `api_max_retries` | `null` | API 失败重试上限；`null` 表示无限重试 |
| `repair_retries` | 2 | 无效 LLM 输出允许的额外修复次数 |
| `seed` | 42 | 搜索采样和候选运行的随机种子 |

### 三种不同的时间概念

请特别注意以下参数并不相同：

- `wall_seconds`：整个实验的累计用时上限，包括 LLM 请求、重试、代码处理、评估和保存。
- `evaluation_seconds`：一次候选算法在**整个验证集**上的总求解额度。如果验证集有 `N` 个实例，每个实例获得 `evaluation_seconds / N` 秒。
- `api_timeout`：一次 LLM HTTP 请求最多等待多久。网络超时会按照重试策略处理。

`evaluations`、`wall_seconds` 和 `tokens` 是实验预算，任意一项耗尽都会停止启动新的阶段。可以在自定义配置中将某一项设为 `null` 来关闭，但三项不能全部关闭。

### 使用自定义配置

例如新建 `experiment.json`：

```json
{
  "runtime": "anytime",
  "sampling": "edge",
  "initial_algorithms": 10,
  "evaluations": 30,
  "wall_seconds": 7200,
  "tokens": 1000000,
  "evaluation_seconds": 120,
  "model": "gpt-5.4-mini"
}
```

运行：

```powershell
python -m SKOPT_v2 --config experiment.json --execute-llm
```

配置文件中的 `data` 和 `results` 路径相对于该配置文件解析；命令行传入的路径相对于当前工作目录解析。命令行参数会覆盖默认配置或自定义配置，例如：

```powershell
python -m SKOPT_v2 `
  --runtime anytime `
  --sampling edge `
  --evaluations 30 `
  --wall-seconds 7200 `
  --api-max-retries 5 `
  --execute-llm
```

## CVRP 算法接口

### Plain 模式

```python
def solve_cvrp(distance_matrix, demands, capacity):
    ...
    return routes
```

算法必须在时间限制内正常返回完整可行路线。

### Anytime 模式

```python
def solve_cvrp(distance_matrix, demands, capacity, incumbent):
    ...
    incumbent.submit(routes)
    # 也可以使用 incumbent.solution = routes
    ...
    return routes
```

`incumbent.time_limit` 是当前实例的求解额度。每次提交都会由父进程验证，系统始终保留目前成本最低的可行解。因此，即使算法随后超时或抛出异常，之前提交的最佳可行解仍可作为该实例的结果。

路线格式示例：

```python
[[0, 1, 4, 0], [0, 2, 3, 0]]
```

评估器要求：

- 每条路线以仓库 `0` 开始并结束；
- 每个客户恰好出现一次；
- 每条路线的总需求不超过车辆容量；
- 路线距离使用原始距离矩阵重新计算。

当验证集中的所有实例都得到可行解时：

```text
objective = 所有实例路线总成本的平均值
fitness   = -objective
```

因此 fitness 越大越好。执行环境预加载 `numpy`、`math`、`random`、`time`、`itertools`、`collections`、`heapq`、`functools` 和 `bisect`。

## 一次搜索如何进行

### 1. 初始化

在 library 尚未达到 `initial_algorithms` 个成功初始化算法之前，每个候选依次经历：

1. initializer 生成完整入口函数；
2. splitter 将值得独立优化的组件拆成顶层函数；
3. harness 解析函数及其调用关系，转换为内部 skill spec；
4. harness 重新装配完整入口算法；
5. 在整个验证集上评估；
6. 只有可行候选才将实际使用的版本一次性提交到 library。

生成失败、格式校验失败和修复失败不会占用 evaluation；真正开始运行验证集的失败算法会占用一次 evaluation。缓存命中不会再次占用 evaluation，也不会重复更新 credit。

### 2. 采样与改进

初始化完成后，采样器从当前版本图中构造候选版本树：

- 如果所有位置都绑定了已有版本，该候选是 `recombination`；
- 如果某个位置采到虚拟版本 `None`，该候选是 `new_version`，由 implementer 生成新实现。

纯重组候选在采样过程中排除已经出现过的完整版本树。如果先采到的分支最终组成一个已用组合，采样器会回退并继续按加权无放回顺序寻找其他组合。包含 `None` 的候选不会在此阶段按组合签名排除，因为 LLM 尚未生成最终实现。

### 3. Skill library

每个 skill 版本保存：

- 通用名称；
- 函数签名；
- 输出语义；
- 职责描述；
- Python 源码；
- 有序 child skill 槽位；
- 历史评估统计。

同名 skill 的签名和输出语义必须保持一致。Implementer 在代码中只调用 library 里的通用函数名，不指定版本；harness 会在当前深度和无环约束下绑定 best fitness 最高的可用版本。

成功候选会把同一个 fitness 分配给 ROOT、实际参与的名称、版本以及相邻 child 组合边。失败候选不会入库，也不会更新这些统计。

## Prompt 管理

所有自然语言 prompt 都保存在 [`prompt/`](prompt/) 下：

```text
prompt/
├─ common/
│  ├─ execution_environment.txt
│  ├─ implementer.txt
│  ├─ repair.txt
│  └─ splitter.txt
├─ operators/
│  ├─ initialize.txt
│  ├─ fresh.txt
│  ├─ e1.txt
│  ├─ e2.txt
│  ├─ m1.txt
│  └─ m2.txt
└─ tasks/CVRP/
   ├─ description.txt
   ├─ plain.txt
   └─ anytime.txt
```

不同阶段的作用如下：

| 阶段 | 角色 | 输出 |
|---|---|---|
| `initialize` | 生成完整的初始算法 | Python 源码 |
| `split` | 拆分入口函数和可复用组件 | 多个顶层 Python 函数 |
| `implement` | 为一个目标 skill 生成新版本 | 目标函数及可选 proposed components |
| `repair` | 根据 harness 错误修正上一次输出 | 完整替换响应 |

LLM 不需要返回 JSON。Initializer、splitter 和 implementer 都直接返回 Python 源码；harness 会剥离常见的 Markdown 代码围栏和无关外围文本，再解析顶层函数、docstring 和函数引用关系。

每个请求实际使用的模板、完整拼接 prompt、原始响应、token usage、重试次数和 provider request id 都会保存在结果目录中，因此实验结果可以准确追溯到当时使用的 prompt。

## 日志与结果目录

默认结果目录为：

```text
SKOPT_v2/results/<TASK>/<runtime>/<model>/<北京时间戳>/
```

典型结构：

```text
config.json                 # 本次实验最终配置
summary.json                # 汇总统计与停止原因
checkpoint.json             # 断点状态和唯一计数真源
library.json                # 当前 skill library
run.log                     # 与终端同步的文本日志
events.jsonl                # 搜索过程事件
evaluations.jsonl           # 所有已完成候选结果
llm_calls.jsonl             # LLM 请求汇总日志
requests/
  00000001.json             # 完整 prompt、原始响应和调用元数据
best.py                     # 当前最佳可运行算法
candidates/
  000001/
    generated.py            # 初始化器生成的原始完整算法（如适用）
    assembled.py            # harness 最终装配代码
    composition.json         # 版本树、采样轨迹和新版本
    result.json              # 候选评估结果
```

终端和 `run.log` 会记录：

- 每次调用的 LLM 角色；
- API 失败时的重试次数和错误；
- 候选开始执行整个数据集评估；
- 整个数据集评估完成后的 elapsed、ETA、evaluation、best/current fitness；
- 实验最终状态和结果目录。

不会在每个实例评估完成时单独打印进度。等待 LLM 或求解器期间的 heartbeat 只用于保存 checkpoint。

## 断点续跑

使用已有实验目录恢复：

```powershell
python -m SKOPT_v2 `
  --resume "SKOPT_v2/results/CVRP/anytime/gpt-5.4-mini/20260924_120000_000000" `
  --execute-llm
```

恢复时必须使用 checkpoint 中保存的配置，不能再同时提供 `--config` 或其他配置覆盖参数。程序还会验证数据和全部 prompt 文件的指纹；如果 prompt、数据或离线响应文件发生变化，会拒绝把不同实验语义混入同一个结果目录。

按 `Ctrl+C` 会保存状态并退出。已完成实例、已返回 LLM 响应和累计预算会在恢复时复用；未完成的请求或实例可能重新执行。

## 离线响应回放

可以使用预先准备的响应数组测试搜索流程，而不连接 LLM endpoint：

```powershell
python -m SKOPT_v2 --responses responses.json --config offline.json
```

响应文件是按调用顺序排列的 JSON 数组。推荐格式：

```json
[
  {
    "response": "def solve_cvrp(distance_matrix, demands, capacity):\n    ...",
    "usage": {
      "prompt_tokens": 100,
      "completion_tokens": 200,
      "total_tokens": 300
    }
  }
]
```

如果离线响应没有 usage，应在离线配置中将 `tokens` 设为 `null`。`--responses` 与 `--execute-llm` 不能同时使用。

## 代码结构

```text
SKOPT_v2/
├─ __main__.py              # CLI 入口
├─ engine.py                # 搜索状态机与事务流程
├─ config/                  # 默认配置和配置校验
├─ core/
│  ├─ harness.py            # LLM 输出解析、校验、绑定和装配
│  ├─ library.py            # skill 名称、版本和边
│  ├─ sampling.py           # 节点/边采样与组合去重
│  └─ credit.py             # 在线统计与采样分数
├─ evaluation/
│  ├─ evaluator.py          # 完整数据集评估与缓存键
│  └─ runtime.py            # 子进程执行、超时和 incumbent
├─ tasks/                   # 任务适配器与解校验
├─ tools/
│  ├─ budget.py             # evaluation/wall/token 预算
│  ├─ llm.py                # endpoint、重试和离线响应
│  ├─ persistence.py        # 原子持久化
│  ├─ prompts.py            # prompt 选择和上下文注入
│  └─ reporting.py          # 日志、事件和 summary
└─ prompt/                  # 所有 LLM 指令模板
```

如需增加新任务，需要实现 `tasks/base.py` 中的任务协议，在 `tasks.TASKS` 注册适配器，并增加对应的 `prompt/tasks/<任务名>/` 模板。

## 安全说明

生成算法会经过 AST 和接口检查，并在独立子进程中执行，但这不是操作系统级安全沙箱。只应在可信、隔离且适合运行生成代码的实验环境中使用。不要把 API key、私有数据或其他密钥写入 prompt、配置文件或代码仓库。
