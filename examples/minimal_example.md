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

## 调用方式（v2.0：一键管线 + 审阅精化）

```bash
SK=/skills/weekly-skill
# 第一条命令：自动完成 清点->抽取->门禁->渲染->复检->公式化 result.json
python3 $SK/scripts/run_case.py --case /input/case.json --input /input \
    --work /app/work --out /app/output
# 之后对照材料审阅 /app/work/figure_spec.json（本例自动抽取可得：
#   entities: LigandE/ReceptorF/KinaseA/FactorB/ProteinC（各带逐字 quote）
#   relations: activates×2、phosphorylates、inhibits（T 杠）；
#   人工补上 kind 与 groups: Cytoplasm{KinaseA, FactorB}），按 SKILL.md
#   第 2 步的四条单命令重跑门禁与组装。
```

## 示意输出（示例）

```
/app/output/
├── result.json            # case_id=demo-001, status=complete,
│                          # result 含契约键；content_map/compliance_checks
│                          # /export_artifact/gain_evidence 全量内嵌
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
