# 合成教学题集（synthetic tutorial fixtures）

本目录提供两组**完整可跑**的合成小题，用于：熟悉工作流、复现文档中的
命令、验证本 Skill 在目标环境行为正常。两组题目均为虚构材料，
**仅为教学示例，不是正式测试案例，材料与预期形态不构成任何正式答案**。

## pathway/（机制示意图）

- `materials.txt`：虚构通路描述（配体→受体→激酶→转录因子 + 抑制）。
- `figure_spec.json`：按该材料填写的参考 spec（实体 5、关系 4、分组 1）。

跑法（在本仓库根目录）：

```bash
python3 scripts/validate_spec.py --spec examples/fixtures/pathway/figure_spec.json \
    --corpus examples/fixtures/pathway --report /tmp/v.json
python3 scripts/render_figure.py --spec examples/fixtures/pathway/figure_spec.json \
    --outdir /tmp/fig_pathway --report /tmp/r.json
python3 scripts/export_check.py --spec examples/fixtures/pathway/figure_spec.json \
    --figdir /tmp/fig_pathway --corpus examples/fixtures/pathway --report /tmp/e.json
```

预期：validate 0 errors；导出 SVG/PDF/PNG/EPS/TIFF；export_check 通过。

## chart/（数据图表）

- `data.csv`：虚构定量数据（3 条件 × signal，含 signal_sd 误差列）。
- `figure_spec.json`：bar 图 spec（误差棒自动识别 `_sd` 列）。

跑法同上（替换路径为 `examples/fixtures/chart`）。预期：带误差棒的
柱状图，图例/轴标签与数据一致。

## 自检

`python3 scripts/selfcheck.py` 内置更全的合成回归题集（正例 + 多类
负例 + 编辑路径），修改脚本后必跑。
