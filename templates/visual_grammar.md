# 图形语法规范（visual grammar）——关系类型与图元的唯一映射

本规范是 `validate_spec.py` 与 `render_figure.py` 共同遵守的关系表达约定。
**结构画错比画得难看更致命**：抑制画成激活、上下游颠倒、包含画成并列，
都是审稿级硬伤。每条关系进入图面前必须先在 `er_list.md` 登记并在
`figure_spec.json` 中带逐字 quote。

## 关系类型 → 图元（受控词表）

| spec `type` | 图元 | 方向 | 典型证据措辞 |
|---|---|---|---|
| activates / promotes / induces | 实线箭头 → | from→to | "X activates Y", "X promotes", "X 激活" |
| phosphorylates / modifies / translocates / degrades | 实线箭头 + 边上标注（如 P、Ub） | from→to | "X phosphorylates Y at S15" |
| produces / expresses | 实线箭头 → | from→to | "X produces Y", "表达" |
| precedes | 实线箭头 →（时序） | from→to | "before", "followed by", "随后" |
| inhibits / represses / blocks | 实线 + 末端 T 形横杠 ⊣ | from→to | "X inhibits Y", "X 抑制", "blocks" |
| binds / associates / complexes | 无箭头实线 —— | 无向 | "X binds Y", "forms a complex" |
| regulates | 灰色实线箭头（方向已知但正负未明） | from→to | "regulates"（材料未说明促进/抑制） |
| part_of / contains | **不得画成边**，用 groups 包含框 | 层级 | "is part of", "位于", "属于" |

约定：

- **间接/推测关系**一律 `style: "dashed"`，并在不确定性中说明依据强度。
- **方向即真值**：`from`/`to` 必须严格按材料表述的上下游/因果方向；
  材料只说"A 与 B 相关"时只能用 binds/associates，不得臆断方向。
- **包含关系用分组框**（`groups[].members`），成员节点画在框内；
  把包含画成节点间连线即判错（validate_spec.py error）。分组可用
  `parent` 嵌套（Cell > Cytoplasm > Nucleus），外层只画轮廓。
- **反馈回路**：自动分层时忽略回边（边照常画出并沿弧线绕行），
  脚本 warning 提示；层次不满意时用 `layout.ranks` 显式固定。
- **自环**（如自磷酸化、自调控）画成节点上方回弧，允许但触发
  warning，要求人工确认。
- 边上数值（浓度、时间点、剂量）写进 `relations[].label`，
  与实体标签中的数值一样接受来源可追溯核对。

## 实体与图例

- 实体 `kind`（如 ligand / receptor / kinase / TF / metabolite /
  process）决定颜色；图例 categories 必须与图中实际使用的 kind
  完全一致（标签集合相等、颜色唯一、数量相等）。
- 图表（chart）的图例项必须与数据文件 series 列的取值完全一致；
  颜色按固定顺序从色板分配，重复运行结果一致。
- 配色一律取 `templates/palettes.json` 的色盲安全色板。

## 布局与图面规范

- 层级（rank）由有向关系最长路计算；可用 `layout.ranks` /
  `layout.positions` 显式覆盖。环（反馈回路）允许存在，脚本会
  warning 并给出部分排序，此时应人工用 `layout.ranks` 固定层次。
- 字号层级：实体标签 = `font_pt`（默认 7 pt），边标注/图例/分组
  标签 = `min_font_pt`（默认 5 pt），面板编号加粗。
- 面板编号 `panel_label`（a、b、c…）按 task.md 要求；图下注
  `footnote` 注明来源（"Source: <file>"）。
- 示意图内不画与机制无关的装饰元素；无依据的图标、基因名、
  浓度、时间点、单位不得出现（validate_spec.py 逐项核对）。
