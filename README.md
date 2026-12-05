# SKOPT：基于 Skill Library 的自动算法优化

SKOPT 使用大语言模型生成、拆分和改进算法，并把可复用的算法组件保存为带多个实现版本的 **skill library**。搜索过程从若干初始化算法开始，在已有 skill 版本之间进行组合采样，或要求 LLM 为指定 skill 生成新版本，再通过验证集评估结果更新各节点、版本和组合边的统计信息。

当前内置任务为 CVRP（容量约束车辆路径问题），支持 `plain` 和 `anytime` 两种算法运行模式。

## 主要特性

- 使用 LLM 自动生成求解优化问题的算法。
- 使用 splitter 将完整算法拆分成入口函数和可复用 skill。
- 使用 implementer 每次实现一个目标 skill，经过验证后，固化为新组件。
- 同一 skill 可以保存多个实现版本。
- 支持通过 skill 组合方式采样新算法，无需调用 LLM。
- 支持 `plain` 和 `anytime` 两种算法运行模式， `anytime` 模式下算法实时输出当前最优解， `plain` 模式下需要等待算法运行结束。

## 环境准备

建议使用 Python 3.12 或更高版本。

```powershell
python -m pip install -r SKOPT_v2/requirements.txt
```

内含验证数据：

```text
SKOPT_v2/data/cvrp/validation.json
```

可以先验证配置和数据是否可用（无需调用LLM）：

```powershell
python -m SKOPT_v2 --validate
```

该命令会输出最终配置、验证实例数量，以及每个实例分配到的求解时间。

## 连接 LLM 服务

SKOPT_v2 调用 OpenAI-compatible Chat Completions 接口。可设置：

```powershell
$env:SKOPT_API_ENDPOINT = "https://your-provider.example/v1"
$env:SKOPT_MODEL = "gpt-4o-mini"
$env:SKOPT_API_KEY = "your-api-key"
```
`SKOPT_API_ENDPOINT` 可以是服务根地址、以 `/v1` 结尾的地址，或完整的 `/chat/completions` 地址。API key 只从环境变量读取。

启动实验：

```powershell
python -m SKOPT_v2 --runtime anytime --execute-llm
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


运行：

```powershell
python -m SKOPT_v2 --config default.json --execute-llm
```

## 断点续跑：

使用已有实验目录恢复，例如：

```powershell
python -m SKOPT_v2 `
  --resume "SKOPT_v2/results/CVRP/anytime/gpt-5.4-mini/20260924_120000_000000" `
  --execute-llm
```

恢复时必须使用 checkpoint 中保存的配置，不能再同时提供 `--config` 或其他配置覆盖参数。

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

要求：

- 每条路线以仓库 `0` 开始并结束；
- 每个客户恰好出现一次；
- 每条路线的总需求不超过车辆容量；
- 路线距离使用原始距离矩阵重新计算。


## 算法搜索过程：

### 1. 初始化

在 library 尚未达到 `initial_algorithms` 个成功初始化算法之前，每个候选依次经历：

1. initializer 生成完整入口函数；
2. splitter 将值得独立优化的组件拆成顶层函数；
3. harness 解析函数及其调用关系，重新装配完整入口算法；
4. 在整个验证集上评估；
5. 只有可行候选才将实际使用的版本一次性提交到 library。


### 2. 采样与改进

初始化完成后，采样器从当前版本图中构造候选版本树：

- 如果所有位置都绑定了已有版本，该候选是 `recombination`；
- 如果某个位置采到虚拟版本 `None`，该候选是 `new_version`，由 implementer 生成新实现。

纯重组候选在采样过程中会排除已经出现过的完整版本树。如果先采到的分支最终组成一个已用组合，采样器会回退并继续按加权无放回顺序寻找其他组合。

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

