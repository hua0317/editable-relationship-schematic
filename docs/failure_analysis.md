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

## 失败模式 8：包含关系画"对"了类型，却框错了成员（结构层级）

**表现**：分组用 `groups[]` 声明正确，但布局把分组框算成"成员包围盒"——当某分组
的两个成员分处上下游两列时，矩形会把夹在中间的无关节点一起框进去。读者看到的是
"这个驱动因子属于森林地表层"这种不存在的层级，属于结构错误而非美观问题。

**成因**：分层网格（rank × 列）按列居中堆叠，成员包围盒跨越整条横带。

**对策**：布局按顶层分组**分带**——每个分组独占一条横带、未分组实体单独成带，
成员只可能落在自己的带内；渲染后 `layout_audit.json` 复查"分组框是否包含非成员"，
命中即 error 并在 export_check 里阻断导出。实测（soil.pdf 案例）：分带前 3 个驱动
节点被误框进 Forest floor，分带后为 0。

## 失败模式 9：连线穿过无关节点、并行边糊成一条黑杠（图面规范）

**表现**：源与目标分处两列且纵向错位时，直线连线斜穿中间的实体框；同一通道内
多条边重叠成一条粗黑线，读者无法判断哪条线连到哪个节点；边标签堆叠重叠。

**成因**：直线布线与固定列间距，且未按通道内边数分配横向空间。

**对策**：相邻列之间改**正交布线**（出框→列间通道竖走→进框），长竖段落入空白
通道；通道宽度按该边界上的边数自适应加宽（≤30 mm），并行边按条数扇开（间距
≤2.2 mm）；边标签在通道右缘按 4.2 mm 最小间距竖向避让。审计中"连线穿节点"
作为 warning 记录，供 graft 到 `layout.ranks` 修正。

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
| 分组误含非成员 | 两成员分处上下游两列、中间夹无关节点 | 分带布局后 layout_audit 无 group error |
| 实体互压 | layout.positions 强制两点重合 | layout_audit error + export_check 退出码非 0 |
| 竖排放不下 | TB 且并列节点超出栏宽 | 自动回退 LR 并记录原因，节点不越界 |

以上用例一条命令复跑：`python scripts/selfcheck.py`（全部合成材料，
断言退出码与关键 error 文本），构成本 Skill 的最小回归 Benchmark。
