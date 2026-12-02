---
name: editable-relationship-schematic
description: >-
  科研示意图生成与编辑（可编辑关系示意图）：从来源材料（论文、文字描述、数据表、草图、既有
  SVG）中抽取实体—关系清单并逐字溯源，生成或修改机制图/流程图/结构关系图与数据图表，
  交付「可编辑主源文件（figure_spec.json + 分层 SVG，真实 <text> 可选中、命名图层可拆）+
  合规导出件（PDF 内嵌字体 / PNG ≥300dpi）+ 来源与修改记录」。实体关系、方向、层级、
  图例-数据映射、数值单位由确定性脚本核对（quote 逐字核对、数字可追溯、图例=数据分类、
  包含不用边），导出合规由脚本复检。适用于"画机制图/通路图/流程图""按数据出图"
  "改图但保留原稿其余部分""导出投稿用图"等指令。Use for source-bound scientific schematic
  and chart generation/editing with verbatim entity-relation provenance, legend-data
  consistency checks, layered editable SVG output and journal-compliant PDF/PNG export.
---

# 可编辑科研示意图生成与编辑（抽取与核对分离）

## 命令速览（时间紧时先按此顺序跑通，细节再回查下文）

每个脚本运行完会打印 `[next]` 提示下一步命令；按提示走即可。新建/修改
任务从第 1 步开始；**改已有 SVG 图（源保留编辑）直接看第 5b 步**。

```bash
SK=/skills/weekly-skill
# 1 清点材料+抽取PDF文本+生成骨架（含兜底 stub result.json）
python3 $SK/scripts/extract_case.py --case /input/case.json --input /input \
  --outdir /app/work/parsed --workdir /app/work --output /app/output
# 2 人工核读：填 /app/work/er_list.md（每条带逐字 quote）
# 3 填 /app/work/figure_spec.json（大 spec 用 spec_parts/ 分片 + merge_spec.py）
# 4 门禁1（error 必须清零才能往下）
python3 $SK/scripts/validate_spec.py --spec /app/work/figure_spec.json \
  --corpus /app/work/parsed --corpus /input \
  --report /app/work/check/validate_report.json
# 5 渲染（SVG/PDF/PNG/EPS/TIFF + figure_spec.json 副本）
python3 $SK/scripts/render_figure.py --spec /app/work/figure_spec.json \
  --outdir /app/output/figure --report /app/work/check/render_report.json
# 6 门禁2（导出合规 + 内容复核）
python3 $SK/scripts/export_check.py --spec /app/work/figure_spec.json \
  --figdir /app/output/figure --corpus /app/work/parsed --corpus /input \
  --report /app/work/check/export_report.json
# 7 组装结果（骨架已预生成，只填内容）
python3 $SK/scripts/build_result.py --case /input/case.json \
  --answers /app/work/answers.json --outdir /app/output \
  --include /app/work/er_list.md
```

## 用途与触发条件

当任务提供科研材料（论文 PDF/文本、机制描述、数据表、草图或既有 SVG）并要求**生成或
编辑**示意图、机制图、流程图、结构关系图或数据图表时使用本 Skill。核心方法：**先建可
核对的实体—关系清单（每条带逐字 quote），再生成图稿，最后机器核对与导出复检**——图面
内容只许来自登记过的清单，正确性与合规性由确定性脚本判定，与生成分离。对应评分点：

- **可溯源**：每个实体、关系、数值、单位可追溯到来源材料（quote 逐字核对，数字必查）。
- **结构正确**：抑制=T 形横杠、激活=箭头、结合=无箭头线、包含=分组框（不得画成边）、
  上下游方向严格按材料（见 `templates/visual_grammar.md`）。
- **图例-数据一致**：图例项=实体类别或数据 series 取值，颜色数=分类数（脚本强制）。
- **可编辑 + 合规**：主源文件 figure_spec.json + 分层 SVG；PDF 内嵌字体、PNG ≥300dpi、
  文字真实可选中（脚本复检）。改 spec 或数据后重跑渲染即同步更新图与图例。

## 输入与运行环境约定

- 案例输入：`/input/case.json` 与 `/input/task.md`；材料在 `/input/` 下（脚本递归清点，
  实际文件是事实依据，不凭文件名猜内容）。
- 工作目录 `/app/work`；最终交付 `/app/output/result.json`（必须，含 output_contract
  全部字段与 case_id）及其引用的全部产物。
- 本 Skill 脚本位于 SKILL.md 同级 `scripts/`（评测平台上为 `/skills/weekly-skill/`，
  下文记作 `$SK`）。脚本仅用 Python 3 标准库 + matplotlib（渲染）；PDF 文本提取按
  pdftotext → PyMuPDF → pypdf 探测，缺失记录警告而非失败。
- 预检（每次运行先做，一条命令）：`SK=/skills/weekly-skill; PY=python3;
  command -v python3 >/dev/null || PY=python; echo $PY`——下文命令中的
  `python3` 以探测结果为准（部分环境只有 `python`）。
- 环境能力与字体以 `extract_case.py` 的 `tools.json` 实测为准；`environment/resources.yaml`
  存在时会被复制到 `parsed/` 供阅读。
- 预算约定：extract_case 会立即写一份诚实的 partial `result.json` 兜底；先走通
  「清单→验证→渲染→复检→组装」主链，再逐步改进；任何阶段失败都让 result.json
  反映真实状态。

## 标准流程

### 0. 读题

读 `/input/task.md` 与 `/input/case.json`：记录 `case_id`、`output_contract` 字段名
（逐个照抄，result.json 字段名必须与之一致）、要求的图型（示意图/机制图/流程图/图表/
改图）、目标期刊或模板（决定 preset）、导出格式要求、面板编号要求。任务说明与材料
冲突时以实际材料为准，冲突写入 `uncertainties`。

### 1. 解析案例（一条命令）

```bash
python3 $SK/scripts/extract_case.py --case /input/case.json --input /input \
    --outdir /app/work/parsed --workdir /app/work --output /app/output
```

产物：stub `result.json`（兜底）、`parsed/summary.json`（材料清单与角色、PDF 文本
后端、警告）、`parsed/*.txt`（PDF/文本材料语料，quote 核对以此为准）、
`parsed/tools.json`（实测工具链与字体）、`/app/work/figure_spec.json` 骨架、
`/app/work/er_list.md` 骨架、`/app/work/answers.json` 骨架（output_contract
全部字段已就位，常见字段给了结构示例——只填内容，不要重建结构）。
先读 summary.json 与全部警告。

### 2. 建实体—关系清单（画图前必须完成）

**阅读策略**（响应有 token 上限）：先读 task.md 指定段落/图注/数据文件，再按关键词
在 `parsed/*.txt` 中 grep 定位，只读命中上下文，不要顺序通读长文。

在 `/app/work/er_list.md`（模板 `templates/er_list.md`）登记：每个将入图的实体、
关系、分组、标注一行，带来源文件、页/位置、**逐字 quote**（≥6 字符，空格归一化后须
为语料子串）、版本信息。材料未说明的关系不得入图；表述矛盾时两处都登记并写入
`uncertainties`。

### 3. 填 figure_spec.json

按 `templates/figure_spec.md` 填写 `/app/work/figure_spec.json`：

- `figure.type`：`schematic`（机制/流程/结构关系）或 `chart`（数据图表）。
- `entities[]`：id、label、kind（决定颜色与图例）、source（file+quote）。
- `relations[]`：type 必须取自受控词表（activates/inhibits/binds/precedes/
  phosphorylates/regulates 等，见 visual_grammar.md）。生态、土壤、材料等非分子
  领域用 `increases`/`decreases`（正/负效应，与 activates/inhibits 同一图元），
  "相关但无方向"用 `correlates`（无箭头线），不要为了套词表把"降低碳储量"写成
  "抑制受体"。from/to 方向严格按材料；间接/推测加 `"style": "dashed"`；
  **包含关系用 `groups[]`，不得用 part_of 边**。
- `chart`（type=chart 时）：`data_file` 指向真实数据文件（绝不重抄数字进
  spec，支持 CSV/TSV/JSON，pandas 可用时支持 xlsx）、x/y/series 列、轴标签
  带单位；
  多 y 列无 series 时自动按列分组；数据含 `<y>_sd`/`<y>_sem`/`<y>_err` 列
  （或 `chart.error` 指定）自动画误差棒。
- **多子图**（task 要求子图编号/一张图含机制+图表时）：用 `panels[]`，每个
  子图一个完整子 spec（schematic 或 chart 均可），`figure.panel_grid` 控制
  排布，子图编号自动标注，整张图导出为同一份 SVG/PDF/PNG，图层 gid 带
  `panels/<编号>/` 前缀。task 要求多张独立图时，对每张图重复第 3–6 步，
  输出目录分别用 figure_a/、figure_b/ 等。
- 数值（浓度、时间点、剂量、坐标范围）必须出现在来源语料或绑定数据文件中；
  确需材料外说明文字时该条目加 `"allow_numbers": true` 和 `"note"`（降级 warning，
  并写入 human_confirm）。PDF 提取文本的断词连字符与连字（ﬁ/ﬂ）由核对脚本
  自动容忍，quote 照抄提取文本即可。
- **spec 较大时分片写**（单次响应 token 上限是 JSON 截断的头号原因）：
  分多次写 `/app/work/spec_parts/base.json`（figure/legend/case_id 等）、
  `entities.json`、`relations.json`（可再分 relations_2.json 后手工合并
  或续写）、`groups.json`、`annotations.json`，然后
  `python3 $SK/scripts/merge_spec.py --parts /app/work/spec_parts
  --out /app/work/figure_spec.json` 合并，再进门禁。quote 控制在
  6–20 字符，既省 token 又足够定位。
- 布局默认自动：**按包含分组分带**（每个顶层分组独占一条横带，未分组实体单独
  成带）→ 带内按有向关系最长路分层 → 列内重心排序减跨线 → **正交布线**（连线
  的长竖段走列间通道，不穿过任何节点）→ 同通道并行边按数量自动扇出、边标签沿
  通道右缘做竖向避让。因此"分组框只框住自己的成员""连线不压到无关节点"是布局
  算出来的结果，不是靠肉眼事后修。层次不满意时用 `layout.ranks` /
  `layout.positions` 显式固定；自环（自调控/自磷酸化）画成节点上方回弧并触发
  人工确认 warning。纵向（TB）在期刊栏宽下放不下并列节点时，脚本**自动回退为
  横向**并在 render_report 写明原因，不会把框推出画布。
- 分组可嵌套（`groups[].parent` 指向另一分组 id，如 Cell > Cytoplasm >
  Nucleus）：含子分组的外层只画轮廓，叶子分组浅色填充。
- 渲染后会生成 `layout_audit.json`（节点互压、分组误含非成员、连线穿节点、
  越界），error 级问题在 `export_check.py` 里直接判失败——见第 6 步。

### 4. 门禁一：图面正确性核对（必须通过）

```bash
python3 $SK/scripts/validate_spec.py --spec /app/work/figure_spec.json \
    --corpus /app/work/parsed --corpus /input \
    --report /app/work/check/validate_report.json
```

核对项（error 时退出码 1）：schema 与悬空引用；关系类型受控词表；包含不得为边；
每个条目 source.quote 逐字核对（找不到=材料外内容）；标签/标注中每个独立数字可
追溯；图例 categories=实际 kind 或数据 series 取值、颜色唯一；chart 列存在于数据
文件；轴标签带单位。**退出码非 0 时修复 spec 重跑，不得渲染未通过核对的 spec。**

### 5. 渲染（生成任务）

```bash
python3 $SK/scripts/render_figure.py --spec /app/work/figure_spec.json \
    --outdir /app/output/figure --report /app/work/check/render_report.json
```

产出（同一 matplotlib 引擎，三者同图）：

- `figure.svg`：可编辑源——文字为真实 `<text>`（可选中改字），图元带分层命名
  `<g>`（entities/e1、relations/r1、groups/g1、legend/…，Inkscape/Illustrator 可拆层）。
- `figure.pdf` / `figure.eps`：矢量导出，TrueType 字体嵌入（fonttype 42）。
- `figure.png` / `figure.tiff`：≥300dpi（按 preset，journal 默认 600）栅格件；
  TIFF 需 Pillow，缺失时如实记录"未导出 TIFF"而不伪造。
- `figure_spec.json` 随导出件复制：主可编辑源。**改数据/改标签→改 spec 重跑本步，
  图与图例同步更新**；字体缺失时自动回退并在 render_report.json 记录实际字体。
- `layout_audit.json`：渲染期布局审计（实体互压、分组误含非成员、连线穿过无关
  节点、实体越界）。`errors` 非空表示图面结构不成立，必须调 `layout` 或分组后
  重渲染，不要靠挪坐标把问题压过去。

查看 figure.png 检查图面：文字不溢出节点、关系线不穿过无关节点、箭头/T 杠方向
正确、分组框只含成员。布局不满意时调 `layout` 后重跑，不要手工修图。

### 5b. 保源编辑（改图任务：输入为既有 SVG 或本 Skill 的 spec）

- 输入是本 Skill 的 figure_spec.json：**改 spec 重渲染**（首选，图例/布局同步）。
- 输入是既有 SVG：先列可寻址元素清单（id | 标签 | 文本 | 填充 | 描边），
  不要通读整个 SVG 找 id：

```bash
python3 $SK/scripts/edit_svg.py --svg /input/figure.svg --list
```

- 再把修改写成显式操作清单 `/app/work/ops.json`（set_text/set_fill/
  set_stroke/set_font_size/translate，按元素 id 或精确文本定位，每条写
  reason），再：

```bash
python3 $SK/scripts/edit_svg.py --svg /input/figure.svg --ops /app/work/ops.json \
    --out /app/output/figure/figure_edited.svg --export-dir /app/output/figure \
    --report /app/work/check/edit_report.json
```

脚本只改目标元素，其余元素逐一哈希核对（edit_report.json 报告改动数与保留验证
数）；XML 声明、DOCTYPE、注释（含溯源注释）与命名空间前缀（Inkscape/sodipodi
等）原样保留。重导出按 cairosvg → rsvg-convert → inkscape → chromium headless
实测探测，全部不可用时如实记录"未重导出"，**不得假装已导出**。编辑产物同样
过导出复检：`python3 $SK/scripts/export_check.py --svg figure_edited.svg
--png figure_edited.png --pdf figure_edited.pdf --figdir /app/output/figure
--report /app/work/check/export_edited.json`。新标签/数值仍需过
validate_spec 的来源核对（把新内容登记进 er_list 与 spec 后核对）。

### 6. 门禁二：导出合规复检（必须通过或如实记录）

```bash
python3 $SK/scripts/export_check.py --spec /app/work/figure_spec.json \
    --figdir /app/output/figure --corpus /app/work/parsed --corpus /input \
    --report /app/work/check/export_report.json
```

核对：SVG 含真实 `<text>`、含命名内容图层、无内嵌位图、引用字体系统真实安装；
PNG/TIFF 有效分辨率 ≥300dpi；PDF/EPS 页数 ≥1 且内嵌字体；导出时刻重跑图例-
数据与数字一致性；**并把 `layout_audit.json` 的 error 级问题（实体互压、分组
误含非成员、连线穿节点、越界）计入 error**——版面结构错误和分辨率不足同级对待。
error 必须修复；环境限制导致的无法修复项写入 `uncertainties`。

### 7. 组装结果

在第 1 步预生成的 `/app/work/answers.json` 骨架上填充（契约字段与常见结构
已就位）：`result` 放 output_contract 字段（字段名照抄 case.json），
`evidence` 放关键图面元素的来源定位（claim+source_file+quote），
`sources`/`uncertainties`/`human_confirm`/`change_log` 如实填写。长文本一律
`"@file:/path"` 引用，由脚本内联，不手工嵌 JSON。

**骨架只示意结构，不是答案**：其中所有占位路径、占位层名、示例值都必须
替换为本案真实产物与真实内容；`evidence` 每条必须 claim+source_file+quote
三要素齐备且 quote 在材料中逐字可核。评审会核验可追溯性与"是否真实派生
自本案材料"——占位残留或笼统描述等同于未交付。

```bash
python3 $SK/scripts/build_result.py --case /input/case.json \
    --answers /app/work/answers.json --outdir /app/output \
    --include /app/work/er_list.md --include /app/work/check/validate_report.json \
    --include /app/work/check/render_report.json --include /app/work/check/export_report.json
```

最后按 `templates/checklist.md` 逐项自查。重复运行一致性：spec 冻结后渲染输出是
确定性的；两次运行的 validate 计数（entities/relations/groups）必须一致，不一致
说明清单未冻结，定位后固定，不要临场增删实体。

## 异常处置

- **材料缺失/无法判断/运行失败**：分别写入 uncertainties / human_confirm /
  change_log，status 取 success/partial/failed，不粉饰；契约缺失字段置 null 并说明。
- **PDF 无文字层（扫描件）**：extract_case 警告；用环境中 OCR 工具或按位图证据
  处理，引用定位改用图号/区域说明，页码标不可用。
- **描述矛盾**：两处都登记，图中取主要表述并在 uncertainties 写明冲突。
- **数据与图例不符**：以数据文件为准生成图例；task 指定的图例与数据冲突时判
  partial 并说明。
- **字体缺失**：渲染自动回退 DejaVu Sans 并记录实际字体；task 指定字体不可用时
  写入 uncertainties。
- **无 SVG 重导出器（编辑任务）**：交付编辑后 SVG + 保留验证报告，导出状态如实
  记录为未重导出。
- **预算紧张**：优先级 (1) extract_case + 兜底 result.json，(2) er_list + spec，
  (3) validate 通过，(4) 渲染 + 导出复检，(5) 组装与自查清单。

## 本 Skill 不做什么

- 不生成材料之外的实体、关系、数值、单位；不做统计方法选择与数值计算（图表只
  忠实映射所给数据）。
- 不做海报/封面版式、艺术插画与美化；不写论文正文与文献综述。
- 不含任何预制答案；每次运行只处理当次案例实际提供的材料。

## 文件清单

- `scripts/extract_case.py`：案例清点、PDF 文本提取、工具链与字体实测、兜底
  result.json 与工单骨架。
- `scripts/validate_spec.py`：门禁一——schema、关系词表、quote 逐字核对、数字可
  追溯、图例-数据一致、单位核对；error 退出码 1。
- `scripts/render_figure.py`：spec → 分层可编辑 SVG + 内嵌字体 PDF + 高 dpi PNG
  （分组分带布局、带内分层与重心排序、列间通道正交布线、并行边扇出与边标签
  避让、跨节点绕行/回边旁路、自环回弧、多子图排布、误差棒与多 y 列、CJK 字体
  回退链、布局审计落盘；输出确定性）。
- `scripts/edit_svg.py`：既有 SVG 保源编辑（`--list` 元素清单、显式 ops、
  保留验证、实测重导出）。
- `scripts/export_check.py`：门禁二——SVG 可编辑性、PNG/TIFF dpi、PDF/EPS
  字体嵌入、导出时刻一致性复检、布局审计 error 升级；error 退出码 1。
- `scripts/build_result.py`：按 output_contract 组装 result.json（缺字段置
  null 并说明；evidence 缺定位/缺逐字 quote 自动标记）。
- `scripts/merge_spec.py`：spec 分片合并（token 限额下安全装配大型 spec）。
- `scripts/selfcheck.py`：内置合成回归题集（正例通过 + 多类负例检出 +
  编辑路径），验证核对与渲染脚本本身稳定。
- `templates/figure_spec.md`、`visual_grammar.md`、`er_list.md`、`checklist.md`、
  `export_presets.json`、`palettes.json`：spec 格式、图形语法、清单模板、自查
  清单、期刊导出预设、色盲安全色板。
- `examples/minimal_example.md`：最小调用示例（示意输出，非正式案例结果）。
- `docs/failure_analysis.md`：基础 Agent 失败模式、对策与可复跑回归题集。
- `README.md`：使用与方法说明（依赖、步骤、适用范围、限制、维护信息）。
