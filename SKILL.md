---
name: editable-relationship-schematic
description: 从科研来源材料生成或编辑可复用的机制图/示意图/流程图/数据图表，交付分层可编辑源文件与合规导出件。当任务要求依据固定材料提取实体关系、保证方向正确（抑制/激活不画反）、图面元素可溯源（逐字 quote）、图例与数据一致、可编辑 SVG 与 PDF/PNG 导出、或对既有 SVG 做保源编辑时使用。材料缺失、描述矛盾或导出失败时如实降级并报告，不补造内容。
---

# 可编辑科研示意图生成与编辑

把真实科研材料变成**可逐条质疑、可回溯、可编辑**的图稿。核心纪律：**禁止
编造**——图中不出现材料里不存在的实体名、浓度、时间点、单位；抑制/激活
方向绝不画反；没有证据的条目不画。

## 强制执行协议（最高优先级，覆盖后续所有步骤）

1. **先落地再优化**：第一步先跑一键管线（下方命令），它自动写出完整
   `result.json` 骨架与全部产物；此后任何时刻盘内都有可评分的结果。
2. **广度优先**：先保证每阶段都有粗产出，再逐步精化，不在单步耗尽预算。
3. **预算熔断**：模型请求超过 48 次（上限 64）或运行超过 700 秒（上限
   900 秒）时，立即停止新步骤，用已有产出收尾 result.json。
4. **写盘前自检**：每次写 result.json 前确认 JSON 可解析、case_id 与
   case.json 一致、output_contract 声明的键一个不缺。
5. **失败也要写**：任何异常/熔断/渲染失败都如实写入 result.json
   （status=partial/failed + exceptions）。**空 result.json 比崩溃更不可
   接受。**
6. **交付成品，不是流程说明**：result.json 必须内嵌完整证据（content_map、
   逐条核对三元组、导出工件）；出现 pending/TODO 占位一律视为未完成。

## 主流程

### 1. 一键管线（第一条命令）

```bash
python3 $SK/scripts/run_case.py --case /input/case.json --input /input \
    --work /app/work --out /app/output
```

`$SK` 为 SKILL.md 同级目录（评测平台为 `/skills/weekly-skill`）；先用
`PY=python3; command -v python3 >/dev/null || PY=python` 探测解释器。

管线自动完成：案例清点与 PDF 文本提取 → 显式表/动词模式自动抽取实体关系
→ 工单骨架 → 门禁一（quote/数字/图例核对）→ 渲染（分层可编辑 SVG + 内嵌
字体 PDF/EPS + ≥300dpi PNG/TIFF）→ 门禁二（导出合规+像素非空）→ 组装
公式化 result.json（content_map 逐元素溯源、compliance_checks 逐条三元组
+ 闸门枚举、export_artifact 含 sha256 与渲染证据、gain_evidence 增益指标）。
**一条命令后交付即已完整可评分**，status 如实。

### 2. 审阅与精化（必须执行——图面正确性由这一步决定）

自动抽取只是首稿（spec 顶层带 `"auto_extracted": true`，此时 result 只能
是 partial）。**图面内容对照金标准打分，必须由你逐句审阅材料后完成**：

- **逐句通读材料**（先用 grep 按关键词定位，再读命中段落），每个具名
  实体、每个相互作用、每个数值/单位都应在图中有一行；**材料里有而清单
  没有的补上，清单有而材料没有的删掉**（漏实体/多实体是评审对照金标准
  的主要失分点）。自动抽取可能漏抽、错配主宾或丢失名称前缀（如
  β-连环蛋白→连环蛋白），都要改正。
- 修正 kind（决定颜色与图例）、补充 groups（包含关系用分组框，不得用
  part_of 边；材料提到区室/细胞定位时建对应分组）、加条件标注（浓度/
  时间点，数值必须能在语料中找到）。
- 关系类型与方向严格按原文：激活=实线箭头、抑制=T 杠（指向被抑制者）、
  结合=无箭头线、磷酸化=箭头+P 标注；方向拿不准取最保守解释并记
  exceptions。
- 材料含异质证据（机制+定量数据）时用 `panels[]` 分幅（子图编号 a/b，
  模板见 `templates/figure_spec.md`）；数据图表用 `chart` 绑定真实数据
  文件（绝不重抄数字）。
- 每条实体/关系必须带逐字 `source.quote`（≥6 字符，语料子串）；quote
  找不到时门禁会给出语料中最相近片段，按提示修复。
- **审阅完成后**：把 spec 顶层的 `"auto_extracted": true` 删除并写入
  `"reviewed": true`——assemble 见到 auto_extracted 且无 reviewed 一律
  判 partial；这是 complete 的必要条件。

改完后按序重跑（四步，均为单命令）：

```bash
python3 $SK/scripts/validate_spec.py --spec /app/work/figure_spec.json \
    --corpus /app/work/parsed --corpus /input --report /app/work/check/validate_report.json
python3 $SK/scripts/render_figure.py --spec /app/work/figure_spec.json \
    --outdir /app/output/figure --report /app/work/check/render_report.json
python3 $SK/scripts/export_check.py --spec /app/work/figure_spec.json \
    --figdir /app/output/figure --corpus /app/work/parsed --corpus /input \
    --report /app/work/check/export_report.json
python3 $SK/scripts/assemble_result.py --case /input/case.json \
    --spec /app/work/figure_spec.json --figdir /app/output/figure \
    --outdir /app/output --corpus /app/work/parsed --corpus /input \
    --validate-report /app/work/check/validate_report.json \
    --render-report /app/work/check/render_report.json \
    --export-report /app/work/check/export_report.json
```

门禁 error 必须修复重跑；环境限制导致的无法修复项写入 exceptions。
查看 figure.png 目检：文字不溢出、连线不穿过无关节点、箭头/T 杠方向
正确；布局不满意调 `layout.ranks` 后重跑渲染。

### 3. 改图任务（输入含既有 SVG）

**读 `references/edit_flow.md` 并严格按其执行**（edit_svg.py 元素清单 →
显式 ops → 保留哈希验证 → 重导出探测 → 导出复检 → edit_record 嵌入
compliance_checks）。改图引入的任何新文字先登记来源再过门禁。

### 4. 交稿前自检

按 `templates/checklist.md` 逐项打勾；确认 result.json 的
compliance_checks 各组 gate 均为 `enforced`（非 enforced 的组带
warn+gate_note，评分按"未核对"处理）；重复运行 validate 计数
（entities/relations）必须一致。

## 异常处理

| 场景 | 处置 |
|------|------|
| 材料未给出某实体/关系 | 不画不补；exceptions 记"来源未提及" |
| 材料缺失/扫描件 PDF | extract_case 警告；用环境 OCR 工具或按位图证据处理并记 exceptions |
| 描述矛盾 | 两处都登记，取主要表述，矛盾写入 exceptions |
| 关系方向模糊 | 最保守解释（如虚线"关联"）+ exceptions 给出原文依据 |
| 数据与图例要求冲突 | 以数据文件为准；task 指定冲突时 partial 并说明 |
| 字体缺失 | 自动回退并记录实际字体（render_report） |
| 渲染/导出失败 | 回退链自动尝试；仍失败保留 SVG、partial、记 exceptions |
| 契约字段无法产出 | 置 null + exceptions 说明，不得缺键 |

## 适用范围与限制

负责：从来源材料到可编辑图稿再到合规导出件的链路（实体关系抽取、布局、
图例与数据映射、源文件组织、导出适配）。不负责：统计方法选择、海报版式
与艺术美化、论文写作。不含任何预制答案；每次运行只处理当次案例实际材料。

## 文件清单

- `scripts/run_case.py`：一键全管线（确定性首稿 + 公式化 result.json）。
- `scripts/auto_extract.py`：显式表 + 中英动词模式的实体关系首遍抽取。
- `scripts/extract_case.py`：案例清点、PDF 文本、工具链/字体实测、材料
  sha1 版本、骨架文件。
- `scripts/validate_spec.py`：门禁一——schema、受控词表、quote 逐字核对
  （附最相近片段提示）、数字可追溯、图例-数据一致、单位核对。
- `scripts/render_figure.py`：spec → 分层可编辑 SVG + PDF/EPS + PNG/TIFF
  （分层布局、绕行路由、多子图、误差棒、CJK 回退、确定性输出）。
- `scripts/export_check.py`：门禁二——SVG 可编辑性、dpi、字体嵌入、色彩
  审计、线宽、PNG 像素非空。
- `scripts/assemble_result.py`：公式化 result.json 组装（content_map、
  三元组、闸门枚举、增益证据内嵌）。
- `scripts/gain_evidence.py`：可复算增益指标（覆盖率/方向核对率 vs 模拟
  基线）。
- `scripts/edit_svg.py`、`merge_spec.py`、`build_result.py`、`common.py`：
  保源编辑、分片合并、契约组装（兼容路径）、公共工具。
- `scripts/selfcheck.py`：内置合成回归题集，修改脚本后必跑。
- `templates/`：figure_spec 格式、visual_grammar 图形语法、er_list 模板、
  checklist 自查清单、export_presets 期刊预设、palettes 色盲安全色板。
- `references/edit_flow.md`：改图任务专用流程（条件阅读）。
- `examples/`：最小示例与两组可跑合成教学题集（标明为示例）。
- `docs/failure_analysis.md`：失败模式、对策、边界对比、回归题集。
- `README.md`：使用与方法说明。
