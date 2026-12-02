# 图形语法规范（visual grammar）——关系类型与图元的唯一映射

本规范是 `validate_spec.py` 与 `render_figure.py` 共同遵守的关系表达约定。
**结构画错比画得难看更致命**：抑制画成激活、上下游颠倒、包含画成并列，
都是审稿级硬伤。每条关系进入图面前必须先在 `er_list.md` 登记并在
`figure_spec.json` 中带逐字 quote。

## 关系类型 → 图元（受控词表）

| spec `type` | 图元 | 方向 | 典型证据措辞 |
|---|---|---|---|
| activates / promotes / induces | 实线箭头 → | from→to | "X activates Y", "X promotes", "X 激活" |
| increases / enhances / raises | 实线箭头 → | from→to | "higher C stock under X", "X increased Y by 11%" |
| decreases / reduces / lowers | 实线 + 末端 T 形横杠 ⊣ | from→to | "lower C stock under X", "X reduced Y by 44%" |
| phosphorylates / modifies / translocates / degrades | 实线箭头 + 边上标注（如 P、Ub） | from→to | "X phosphorylates Y at S15" |
| produces / expresses | 实线箭头 → | from→to | "X produces Y", "表达" |
| precedes | 实线箭头 →（时序） | from→to | "before", "followed by", "随后" |
| inhibits / represses / blocks | 实线 + 末端 T 形横杠 ⊣ | from→to | "X inhibits Y", "X 抑制", "blocks" |
| binds / associates / complexes | 无箭头实线 —— | 无向 | "X binds Y", "forms a complex" |
| correlates | 无箭头实线 ——（相关，无方向） | 无向 | "X was correlated with Y", "与…相关" |
| regulates | 灰色实线箭头（方向已知但正负未明） | from→to | "regulates"（材料未说明促进/抑制） |
| part_of / contains | **不得画成边**，用 groups 包含框 | 层级 | "is part of", "位于", "属于" |

**正负效应优先用 increases/decreases**：生态、土壤、气候、材料等领域的"提高/
降低某储量、浓度、速率"不是分子抑制，硬套 inhibits 会让读者把"降低碳储量"读成
"抑制某个受体"。两者图元相同（箭头 / T 形横杠），但语义与图例文字不同。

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

- **分带（band）**：每个顶层分组独占一条横带，未分组实体单独成带，带序按成员
  的最上游层号排序。这样包含框只可能框住自己的成员——"框住无关节点"是结构错误
  （读者会以为该节点属于这个区室），`layout_audit.json` 会直接报 error。
- 带内按有向关系最长路分层；同一 rank 列内的节点按邻居重心排序以压跨线；
  反馈回路识别回边后分层并沿旁路绕行，环上节点仍全部可见。层次不满意时可用
  `layout.ranks` / `layout.positions` 显式覆盖。
- **正交布线**：相邻列之间的连线路由为"出框→列间通道竖直走→进框"，长竖段落在
  列间空白通道内，不跨越任何节点；同一通道内的并行边按条数自动扇开（间距
  ≤2.2 mm，通道宽度按最忙边界上的边数自适应加宽），避免融合成一条黑杠。
- **连接点**：同一节点同一侧的多条边按另一端坐标排序后在边框上均匀分配
  （间距 ≤2.4 mm），避免多条边从同一点射出糊成一条粗黑杠。
- **边标签**：LR 放在通道右缘、按竖向最小间距 4.2 mm 避让；TB 放在入口竖线右侧、
  目标框上方。标签带白底，允许压住自身连线，不允许压住其它标签或节点文字。
- 字号层级：实体标签 = `font_pt`（默认 7 pt），边标注/图例/分组标签 =
  `min_font_pt`（默认 5 pt），面板编号加粗。
- 面板编号 `panel_label`（a、b、c…）按 task.md 要求；图下注
  `footnote` 注明来源（"Source: <file>"）。
- 纵向（TB）在期刊栏宽内放不下并列节点时自动回退 LR 并记录原因，不把节点推出
  画布；确需 TB 时用 `layout.ranks` 减少同层并列数或拆面板。
- 示意图内不画与机制无关的装饰元素；无依据的图标、基因名、
  浓度、时间点、单位不得出现（validate_spec.py 逐项核对）。
