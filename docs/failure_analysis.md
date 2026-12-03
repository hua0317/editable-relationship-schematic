# 基础 Agent 失败模式与本 Skill 的对策（失败分析）

本文件沉淀"科研示意图生成与编辑"任务中通用对话式 Agent 的高频失败模式、
对应评分风险，以及本 Skill 的针对性机制。验证题集见文末，全部为合成材料，
可由 `python scripts/selfcheck.py` 一键复跑。

## 失败模式 1：机制图当配图，实体关系画错（结果正确性）

- **表现**：把任务读成"画一张好看的图"；抑制画成激活箭头、上下游颠倒、
  包含关系画成节点间并列连线、结合关系画上箭头。
- **根因**：缺少受控图形语法与强制的关系登记，模型按视觉习惯自由发挥。
- **对策**：`templates/visual_grammar.md` 固定 关系类型→图元 唯一映射
  （抑制=T 杠、激活=箭头、结合=无箭头线、包含=分组框、间接=虚线）；
  `validate_spec.py` 受控词表拒绝表外类型（error），`part_of` 边直接判
  error 并要求改用 groups；方向由 spec 的 from/to 显式声明且必须带逐字
  quote。

## 失败模式 2：图面出现材料外的基因名、浓度、时间点、单位（可溯源性）

- **表现**：凭"领域常识"补全通路成员或条件；图里出现材料没有的分子名、
  "12.5 μM""48 h" 之类的数值。
- **对策**：抽取与生成约束分离——实体/关系/标注先入 `er_list.md` 与 spec，
  每条带逐字 `source.quote`；`validate_spec.py` 对 quote 做语料子串核对
  （找不到即 error），对标签/标注中的每个独立数字做语料/数据文件可追溯
  核对（p53、IL-2 这类名称数字不误伤；确需材料外说明文字须显式
  `allow_numbers+note` 降级并转人工确认）。

## 失败模式 3：图例与数据对不上（图例-数据映射）

- **表现**：图例项与数据表分类数目不一致、一个颜色分配给两个分类、
  改了数据图例不更新。
- **对策**：图表直接读数据文件渲染，数字不经手抄；图例缺省由数据 series
  取值生成；显式给出时 `validate_spec.py` 强制 图例标签集合=数据 series
  取值集合（schematic 则=实际使用的 kind 集合）、颜色唯一；改数据后重跑
  `render_figure.py` 图与图例同步更新（spec 即主源）。

## 失败模式 4：只有位图，文字不可选、图层不可拆（可编辑性）

- **表现**：只交 PNG/JPG，或 SVG 里文字已转曲、内嵌整幅位图，改一个标签
  要整张重画。
- **对策**：交付双可编辑源——结构化主源 `figure_spec.json` + 分层 SVG
  （`svg.fonttype='none'` 保留真实 `<text>`；每个图元带分层命名 gid
  `entities/e1`、`relations/r1`…，导入 Inkscape/Illustrator 即命名图层）；
  `export_check.py` 硬性核对：SVG 必须含 `<text>`、必须含命名内容图层、
  不得内嵌 `<image>` 位图，违例判 error。

## 失败模式 5：导出不满足期刊参数（导出合规）

- **表现**：PNG 只有 96dpi、PDF 字体未嵌入或文字转曲、线宽/字号过小、
  字体名写的是系统里没有的字体。
- **对策**：`templates/export_presets.json` 按栏宽预设（89/120/183mm、
  字号 7pt/最小 5pt、PNG 600dpi、PDF fonttype 42 内嵌 TrueType）；
  `export_check.py` 实测复核：PNG 有效 dpi≥300（按画布毫米数换算像素，
  无画布信息时读 pHYs 标签，都无则记"不可核实"而非默认通过）、PDF 页数
  与 BaseFont 嵌入、SVG 引用字体在系统中真实安装（缺失记 warning 并写入
  uncertainties）。

## 失败模式 6：改图毁全图（保源编辑）

- **表现**：编辑既有图稿时整体重画，原有布局、配色、未点名元素被改变；
  或声称改了但导出件没更新。
- **对策**：双路径——本 Skill 的 spec 一律改 spec 重渲染（图例/布局同步）；
  既有 SVG 用 `edit_svg.py` 显式 ops（按 id/精确文本定位），其余元素逐一
  哈希验证保留并在 edit_report.json 报告改动数与保留验证数；重导出按
  cairosvg→rsvg-convert→inkscape→chromium 实测探测，全部缺失时如实记录
  "未重导出"，不伪造导出件。

## 失败模式 7：静默失败与运行间不一致（可靠体验）

- **表现**：材料缺失/扫描件/描述矛盾时仍输出"看起来完整"的图；同一案例
  重复运行实体数忽多忽少。
- **对策**：异常一律显性化——extract_case 对无文字层 PDF、材料缺失给明确
  警告；缺失契约字段置 null 并写入 uncertainties；status 取
  success/partial/failed 由数据决定。渲染输出对同一 spec 是确定性的
  （无时间戳）；SKILL.md 要求以 validate 计数为一致性指纹，两次运行
  entities/relations/groups 计数必须一致。

## 与现成方案的边界（创新证据）

| 维度 | 基础 Agent 裸跑 | Graphviz 类布局工具 | 手工 matplotlib 脚本 | 交互式绘图工具（BioRender 类） | 本 Skill |
|------|----------------|---------------------|----------------------|--------------------------------|----------|
| 来源绑定（quote 逐字核对） | 无 | 无 | 无 | 无 | 强制门禁 |
| 关系图形语法（抑制/包含不误画） | 不可靠 | 需人工建模，无校验 | 靠作者自觉 | 人工拖拽，可错 | 受控词表 + 机械判定 |
| 图例=数据分类强制一致 | 无 | 无 | 靠作者自觉 | 无 | 强制门禁 |
| 可编辑分层源文件 | 位图为主 | SVG 但无语义图层 | 视代码而定 | 有（闭源格式） | spec + 分层 SVG（文本真可选中） |
| 导出合规复检（dpi/字体/色彩/线宽） | 无 | 无 | 无 | 部分 | 门禁二机械复检 |
| 数据更新后重绘同步 | 重画 | 改文件重跑 | 改代码重跑 | 手工改 | 改数据/spec 一键重渲染 |
| 保源编辑（改局部、留其余） | 常全图重画 | 不适用 | 不适用 | 手工 | ops 驱动 + 保留验证报告 |
| Agent 可调用、可独立复核 | 是 | 是（命令行） | 是 | 否（人工 GUI） | 是 |

边界说明：本 Skill 不做统计方法选择、不做版式美化、不生成材料外内容；
其价值在「材料→清单→图稿→导出」链路的可核对与可复跑，而非替代
专业插画工具的艺术表现。

## 可复跑回归题集（合成材料，selfcheck.py 内置）

| 用例 | 构造 | 期望 |
|------|------|------|
| 正向完整流程 | 合成通路文本 + 合规 spec | validate pass；render ok；export_check pass |
| 正向图表 | 合成 CSV（2 series）+ chart spec | 渲染出图；图例=series 取值 |
| 幻影 quote | 实体 quote 语料中不存在 | error：quote NOT found |
| 幻影数字 | 标签出现材料外 "48 h" | error：number not traceable |
| 表外关系类型 | type="upregulates" | error：controlled vocabulary |
| 包含画成边 | type="part_of" | error：containment must be a group |
| 悬空端点 | from/to 指向未声明实体 | error：does not reference |
| 图例类别不符 | legend 与 kind 集合不等 | error：do not match entity kinds |
| 颜色复用 | 两个 category 同色 | error：colors not unique |
| 分组成员悬空 | members 含未声明实体 | error：not a declared entity |
| 缺 quote | source 无 quote 字段 | error：no verbatim source.quote |
| 图例≠数据 series | legend 与 CSV series 不符 | error：series values |
| 图表列缺失 | y 指向不存在列 | error：not in data file columns |
| 低分辨率 PNG | 72dpi 伪造 PNG | error：effective resolution < 300 |
| 保源编辑 | set_text 改标签 | 1 元素改动，其余哈希验证保留；XML 声明与溯源注释保留 |
| 断词/连字 quote | 语料 "phosphory-\nlates" + "ﬁrst"，quote 用连写 | pass（宽松语料兜底匹配） |
| 中文标签 | 实体标签含 CJK | 渲染不崩；无 CJK 字体时记录警告不静默 |
| 竖排布局 | orientation=TB | 渲染正常 |
| 误差棒 | 数据含 signal_sd 列 | 自动画误差棒 |
| 多子图 | schematic + chart 两面板一图 | 分层 gid 带 panels/<编号>/ 前缀；导出复检通过 |
| 多 y 列图例不符 | legend ≠ y 列名 | error：do not match the plotted y columns |
| 编辑产物复检 | export_check 显式路径 | 编辑后 SVG 过同一套可编辑性检查 |
| 反馈回路 | 环路关系（e4→e1 抑制回边） | 回边自动识别、rank 有界、全部节点在画布内渲染 |
| 嵌套分组 | Cell > Cytoplasm 两层区室 | 外层轮廓、内层填充，正常渲染 |
| 分组父级缺失/成环 | parent=g99 / 两组互指 | error：not a declared group / parent cycle |
| JSON 数据文件 | list-of-objects / dict-of-lists | 与 CSV 同等通过图表校验与渲染 |
| 空 spec | 骨架未填写即渲染 | validate error + render REFUSED（不出空图） |
| spec 分片装配 | base+entities+relations 分片 | merge_spec 合并后与直写一致通过校验 |
| EPS/TIFF 导出 | 默认导出集 | EPS 字体检查通过；TIFF dpi 检查通过（无 Pillow 时如实跳过） |
| 类别超色板 | kinds>8 无显式图例 | 自动扩展可区分色 + warning 建议显式 categories |
| 窄画布多实体 | journal_1col + 6 实体 LR | 自动转 TB / 加宽画布，实体全部在画布内 |
| chart 键名漂移 | x_label/y_label 别名 | 接受并 warning 指向规范键名，轴标签不丢失 |
| quote 修复定位 | 改述 quote | error 附语料最相近片段，一次重试可修复 |

以上用例一条命令复跑：`python scripts/selfcheck.py`（全部合成材料，
断言退出码与关键 error 文本），构成本 Skill 的最小回归 Benchmark。
