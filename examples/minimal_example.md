# 最小调用示例（示例材料与示意输出，非正式案例结果）

> 说明：以下为**合成示例**，仅用于说明接口与完整使用流程，不是平台正式
> 案例的答案，也不代表正式测评输出。

## 示例输入（合成）

`/input/case.json`：

```json
{
  "case_id": "demo-001",
  "task": "根据 materials.txt 绘制机制示意图并导出投稿用图",
  "output_contract": {
    "editable_source": "可编辑源文件",
    "exports": "导出件与合规检查",
    "provenance": "来源与修改记录"
  }
}
```

`/input/materials.txt`（合成文本）：

```
After 2 h of stimulation, KinaseA phosphorylates FactorB in the cytoplasm.
ProteinC inhibits FactorB. LigandE activates ReceptorF, and ReceptorF
activates KinaseA.
```

## 调用方式

```bash
SK=/skills/weekly-skill
python3 $SK/scripts/extract_case.py --case /input/case.json --input /input \
    --outdir /app/work/parsed --workdir /app/work --output /app/output
# 按 templates/figure_spec.md 填写 /app/work/figure_spec.json：
#   entities: LigandE/ReceptorF/KinaseA/FactorB/ProteinC（各带逐字 quote）
#   relations: activates×2、phosphorylates、inhibits（T 杠）
#   groups: Cytoplasm{KinaseA, FactorB}
python3 $SK/scripts/validate_spec.py --spec /app/work/figure_spec.json \
    --corpus /app/work/parsed --corpus /input \
    --report /app/work/check/validate_report.json      # -> pass
python3 $SK/scripts/render_figure.py --spec /app/work/figure_spec.json \
    --outdir /app/output/figure --report /app/work/check/render_report.json
python3 $SK/scripts/export_check.py --spec /app/work/figure_spec.json \
    --figdir /app/output/figure --corpus /app/work/parsed --corpus /input \
    --report /app/work/check/export_report.json        # -> pass
python3 $SK/scripts/build_result.py --case /input/case.json \
    --answers /app/work/answers.json --outdir /app/output \
    --include /app/work/er_list.md --include /app/work/check/export_report.json
```

## 示意输出（示例）

```
/app/output/
├── result.json            # case_id=demo-001, status=success,
│                          # result 含 editable_source/exports/provenance
├── er_list.md             # 5 实体 + 4 关系 + 1 分组，逐字 quote 登记
├── export_report.json     # SVG 24 个 <text>、图层 entities/relations/
│                          # groups/legend 齐全；PNG 4322×1990px≈600dpi；
│                          # PDF 1 页、内嵌 DejaVuSans
└── figure/
    ├── figure_spec.json   # 主可编辑源（改它重渲染即同步更新）
    ├── figure.svg         # 分层可编辑源：真实 <text>、命名 <g> 图层
    ├── figure.pdf         # 矢量导出，字体嵌入
    └── figure.png         # 183mm 双栏，600dpi 预览
```

`result.json` 的 `result.editable_source`（示意）：

```json
{"spec": "figure/figure_spec.json", "svg": "figure/figure.svg",
 "layers": ["entities", "relations", "groups", "legend", "annotations"],
 "editable_text": true}
```

数据更新重绘（示意）：修改绑定的 CSV 后重跑 `render_figure.py`，
折线图与图例按新数据同步更新，无需手改图面。

编辑既有 SVG（示意）：`ops.json` 写
`[{"op":"set_text","target":{"text":"FactorB"},"value":"FactorB*",
"reason":"task rename"}]`，运行 `edit_svg.py` 后 edit_report.json 报告
1 个元素改动、其余元素哈希验证保留。
