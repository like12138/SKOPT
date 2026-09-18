# SKOPT 方法示意图

三张图采用英文论文风格，横向布局、统一颜色、可编辑 SVG 与 300 DPI PNG。
`draw_method_figures.py` 为绘图源文件，依赖 `matplotlib`、`pygments`：

```powershell
python SKOPT_v2/figures/draw_method_figures.py
```

## 1. Skill 表示

文件：`fig1_skill_representation.svg`、`fig1_skill_representation.png`。

左图为 framework / component / sub-component 三个函数深度的示例 DAG，
每个深度均包含名称和实现版本两层物理节点，没有虚拟版本。右图参考
`skill_eg.txt`，将嵌套函数模板改写为具体可读的 CVRP 函数名，并进行 Python
语法高亮、等宽字体、缩进与行号渲染。版本标记放在代码卡片标题中，
不写进函数名。省略号表示待填充子函数体，示例不作为完整可运行的 CVRP 求解器。
仅显示部分相邻组合边以保持图面清晰；加粗节点对应右侧三个代码卡片。

**Suggested caption.** A skill is a versioned Python function with explicit child
slots. (A) An illustrative three-depth skill-library graph: rectangular nodes denote
function names and circular nodes denote interchangeable implementation versions;
dashed orange edges denote adjacent-child interactions within a parent version.
Only representative adjacency edges are shown. (B) Syntax-highlighted framework,
component and sub-component code. Highlighted ellipses mark child slots to be filled
by concrete implementations; version identifiers are metadata outside the code.

## 2. 图采样

文件：`fig2_graph_sampling.svg`、`fig2_graph_sampling.png`。

两个子图使用同一个两深度示例图，包含入口及组件的虚拟版本。为对比组件选择，
两者先选中 F1。节点采样结果为 F1[A2, Bnew, C1]；相邻边采样先选 A2→B1，
屏蔽与 B1 冲突的边，再选 B1→C+，得到 F1[A2, B1, Cnew]。
红色边仅示意冲突边 B2→C1，并非所有被屏蔽边的完整展开。
图中 E 为节点探索项；没有可用标准差时继承父节点值，虚拟版本使用全局最大
可用标准差乘以函数深度。公式展示默认 softmax 温度为 1 的情况。

**Suggested caption.** Sampling algorithm compositions from a two-depth skill graph.
Both examples first select framework F1. (A) Node sampling draws one implementation
per child name using node scores, yielding F1[A2, Bnew, C1]. (B) Adjacent-edge sampling
selects A2→B1, masks edges whose shared endpoint conflicts with B1, and then selects
B1→Cnew. Dashed circular nodes represent virtual versions to be implemented, orange
edges represent sampled adjacent pairs, and the crossed red edge illustrates a
masked conflict. Only representative adjacency edges are shown.

## 3. 算法填充

文件：`fig3_algorithm_filling.svg`、`fig3_algorithm_filling.png`。

上图说明全部版本已经存在时，直接填入采样指定版本，不改选 best。
下图接续节点采样结果：B+ 实现为 B3 后额外引入 D=insertion_cost、
E=select_position 两个库函数，它们不是采样阶段选中的组件。harness 为新增调用
绑定 best 且接口/深度兼容的 D2、E1，并保留原来选中的 A2、C1。
本图有意省略 LLM 如何生成 B3 的过程和进化算子。

**Suggested caption.** Filling a sampled algorithm composition. (A) When all selected
versions exist, their implementations are assembled directly without re-selecting
versions. (B) A sampled virtual version B+ is realized as B3, whose code introduces
additional calls to library functions D and E, absent from the sampled composition.
These new calls are bound to the best compatible existing versions D2 and E1, while
the original A2 and C1 bindings remain fixed. The final executable composition is
F1[A2, B3(D2, E1), C1]. The code-generation mechanism itself is intentionally omitted.
