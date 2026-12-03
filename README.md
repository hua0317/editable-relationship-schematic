# 可编辑科研示意图生成与编辑（editable-relationship-schematic）

把「材料 → 实体关系清单 → 可编辑图稿 → 合规导出」走成一条可复核的链路：
图面每个科学实体、关系、数值、单位都能追溯到来源材料的逐字片段；图例与数据
逐项一致且改数据可重绘；交付物同时包含可继续编辑的主源文件与符合期刊参数的
导出件。

## 适用场景

- 依据论文/机制描述绘制机制图、通路图、流程图、结构关系图（schematic）。
- 依据真实数据表绘制数据图表（chart：bar/line/scatter），图例由数据驱动。
- 编辑既有图稿：本 Skill 的 spec（改 spec 重渲染）或既有 SVG（保源编辑）。
- 按期刊/模板参数导出投稿用图（单栏 89mm / 1.5 栏 120mm / 双栏 183mm，
  PNG ≥300dpi，PDF 内嵌字体，SVG 文字可选中）。

不适用：统计方法与数值计算、海报封面版式、艺术插画、论文正文写作。

## 依赖与安装

- Python 3.9+；脚本仅用标准库 + matplotlib（渲染必需）。无第三方安装步骤；
  matplotlib 缺失时渲染步骤如实报错，核对类脚本仍可用。
- 可选后端（脚本自动探测，缺失仅记警告）：pdftotext / PyMuPDF / pypdf
  （PDF 文本提取）；pandas（xlsx 数据表）；Pillow（TIFF 导出）；
  cairosvg / rsvg-convert / inkscape / chromium（既有 SVG 重导出）。
- 字体：默认 DejaVu Sans（matplotlib 自带）。使用其他字体请先安装到系统
  （中文图注：`apt-get install fonts-noto-cjk` 或安装 Noto Sans CJK SC /
  Source Han Sans / SimHei / Microsoft YaHei 任一）；
  字体缺失自动回退并在 render_report.json 记录实际字体，不静默假设。
- 全部资源为 UTF-8 文本，无符号链接；脚本路径自定位（SKILL.md 同级 scripts/）。

## 调用步骤（最小流程）

```bash
SK=/path/to/this/skill            # 评测平台上为 /skills/weekly-skill
python3 $SK/scripts/extract_case.py --case /input/case.json --input /input \
    --outdir /app/work/parsed --workdir /app/work --output /app/output
# 阅读材料，填写 /app/work/er_list.md 与 /app/work/figure_spec.json
python3 $SK/scripts/validate_spec.py --spec /app/work/figure_spec.json \
    --corpus /app/work/parsed --corpus /input \
    --report /app/work/check/validate_report.json
python3 $SK/scripts/render_figure.py --spec /app/work/figure_spec.json \
    --outdir /app/output/figure --report /app/work/check/render_report.json
python3 $SK/scripts/export_check.py --spec /app/work/figure_spec.json \
    --figdir /app/output/figure --corpus /app/work/parsed --corpus /input \
    --report /app/work/check/export_report.json
python3 $SK/scripts/build_result.py --case /input/case.json \
    --answers /app/work/answers.json --outdir /app/output \
    --include /app/work/er_list.md --include /app/work/check/export_report.json
```

改图任务用 `scripts/edit_svg.py`（见 SKILL.md 第 5b 节）。

## 输入 / 输出

- 输入：`/input/case.json`（case_id、task、output_contract）、`/input/task.md`、
  材料文件（PDF/文本/CSV/SVG/图片）。
- 输出：`/app/output/result.json`（case_id + output_contract 全部字段 + status +
  evidence + sources + uncertainties + change_log）、`figure/figure_spec.json`
  （主可编辑源）、`figure/figure.svg|.pdf|.png`（源文件与导出件）、核对报告
  （validate/render/export/edit）与 er_list.md（来源与修改记录）。

## 关键方法

1. **抽取与生成约束分离**：实体/关系先入 er_list（逐字 quote），图面内容只许
   来自清单；正确性由确定性脚本核对，与 LLM 生成分离。
2. **受控图形语法**：关系类型固定映射图元（抑制=T 杠、激活=箭头、结合=无线、
   包含=分组框、间接=虚线），方向严格按材料。
3. **图例-数据映射**：图例项=实体 kind 或数据 series 取值，颜色唯一且数量
   相等；图表直接读数据文件渲染，数字不经手抄。
4. **可编辑源文件**：figure_spec.json（结构化主源）+ 分层 SVG（真实 <text>、
   命名 <g> 图层）；改 spec/数据重渲染即同步更新。
5. **导出合规复检**：SVG 无内嵌位图、PNG 有效 dpi≥300、PDF 字体嵌入、字体
   真实安装，导出时刻重跑一致性核对。

## 限制与失败处理

- 自动布局为分层启发式，复杂反馈回路可能需 `layout.ranks` 人工固定；
  脚本会 warning 提示环。
- 扫描版 PDF 无文字层时 quote 核对不可用：按 OCR 结果或图号定位，页码记为
  不可用，写入 uncertainties。
- 既有 SVG 重导出依赖环境渲染器；全部缺失时交付编辑后 SVG 并如实记录
  "未重导出"。
- 材料缺失、描述矛盾、数据与图例冲突：一律显性化为 uncertainties /
  human_confirm / partial status，不静默补全。

## 自查与维护

- `python3 scripts/selfcheck.py`：内置合成回归题集（正例 + 多类负例 + 编辑
  路径 + 一键管线端到端），一条命令确认核对与渲染脚本行为稳定；修改脚本后
  必跑。
- `templates/checklist.md`：按评分点逐项的交稿自查清单。
- `references/edit_flow.md`：改图任务专用的保源编辑流程（仅改图任务需要读）。
- `examples/fixtures/`：两组完整可跑的合成教学题（含跑法与预期）。
- 版本：v2.0（2026-12）——一键管线架构：`run_case.py` 自动完成
  清点→抽取→门禁→渲染→复检→公式化 result.json（content_map 逐元素溯源、
  compliance_checks 逐条三元组 + 闸门枚举、export_artifact 含 sha256 与
  渲染证据、gain_evidence 可复算增益指标），Agent 只做审阅精化。
- 维护：新增关系类型需同步更新 `templates/visual_grammar.md`、
  `validate_spec.py` 词表、`auto_extract.py` 动词表与渲染图元四处。

## 开源与复用

templates/ 下的图形语法、色板、期刊导出预设与 er_list 模板可脱离本
Skill 直接复用于其他绘图流程。本包开源仓库（赛题附加分项，见
GITHUB_URL.txt，第一行为仓库链接）：
<https://github.com/hua0317/editable-relationship-schematic>
