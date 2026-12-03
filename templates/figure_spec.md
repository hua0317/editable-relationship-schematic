# figure_spec.json 格式说明（可编辑主源文件）

`figure_spec.json` 是图稿的**主可编辑源**：改 spec（或绑定的数据文件）
后重跑 `render_figure.py`，图面、图例、数据映射同步更新。渲染器另产出
分层 SVG（文字为真实 `<text>`，图层为命名 `<g>`）、内嵌字体 PDF、
高分辨率 PNG。

## 顶层结构

```json
{
  "spec_version": "1.0",
  "case_id": "<从 case.json 复制>",
  "figure": {
    "type": "schematic",            // schematic | chart
    "preset": "journal_2col",       // templates/export_presets.json 中的键
    "orientation": "LR",            // LR | TB（示意图主方向）
    "width_mm": 183,                // 可选，覆盖 preset
    "panel_label": "a",             // 可选，子图编号
    "footnote": "Source: paper.pdf" // 可选，图下注明来源
  },
  "entities":   [ ... ],
  "relations":  [ ... ],
  "groups":     [ ... ],
  "legend":     { "categories": [], "show_relation_glyphs": true },
  "chart":      null,
  "annotations": [ ... ],
  "layout":     { "ranks": {}, "positions": {} }
}
```

## 分片写与合并（spec 较大时）

单次响应写不完整个 JSON 时（token 上限截断是头号原因），分片写
`/app/work/spec_parts/`：

- `base.json`：顶层字段（spec_version/case_id/figure/legend/layout 等，
  不含实体关系数组）；
- `entities.json`、`relations.json`（关系很多可再分 `relations_2.json`
  续写）、`groups.json`、`annotations.json`、`panels.json`：各为对应数组。

然后 `python3 $SK/scripts/merge_spec.py --parts /app/work/spec_parts
--out /app/work/figure_spec.json` 合并为完整 spec，再进 validate 门禁。

## entities[]（科学实体）

```json
{"id": "e2", "label": "TGF-β receptor", "kind": "receptor",
 "source": {"file": "paper.pdf", "page": 3,
            "quote": "TGF-β binds its receptor TβRII"}}
```

- `kind` 决定颜色并进入图例（如 ligand/receptor/kinase/TF/metabolite/process）。
- `source.quote` 必须是来源文本中的**逐字片段**（空格归一化后子串匹配，
  ≥6 字符）；脚本按 `source.file` 定位核对，找不到即 error。

## relations[]（实体间关系）

```json
{"id": "r1", "type": "inhibits", "from": "e5", "to": "e2",
 "style": "solid", "label": "",
 "source": {"file": "paper.pdf", "page": 4, "quote": "Smad7 inhibits TβRI"}}
```

- `type` 必须取自受控词表（见 templates/visual_grammar.md）；
  包含关系用 `groups`，不得用 `part_of` 边。
- `style`: `solid` | `dashed`（间接/推测）。
- `label` 中的数值（浓度、时间、剂量）必须与来源一致。

## groups[]（包含/分区，可嵌套）

```json
{"id": "cell", "label": "Cell", "members": [],
 "source": {"file": "paper.pdf", "page": 3, "quote": "..."}},
{"id": "g1", "label": "Cytoplasm", "parent": "cell",
 "members": ["e3", "e4"],
 "source": {"file": "paper.pdf", "page": 3, "quote": "in the cytoplasm"}}
```

- `parent` 可选，指向另一分组 id，表达嵌套区室（Cell > Cytoplasm >
  Nucleus）；含子分组的外层只画轮廓，叶子分组浅色填充。
- `parent` 必须指向已声明的分组、不得成环（validate_spec.py error）。

## chart（type=chart 时）

```json
"chart": {
  "kind": "bar",                    // bar | line | scatter
  "data_file": "/input/data.csv",   // 真实源数据，绝不重抄数字
                                    // CSV/TSV；pandas 可用时支持 xlsx
  "x": "time_h", "y": ["signal"], "series": "treatment",
  "xlabel": "Time (h)", "ylabel": "Signal (a.u.)",
  "units": {"x": "h", "y": "a.u."},
  "error": "signal_sd"              // 可选：误差列；缺省自动识别
                                    // <y>_err / <y>_sd / <y>_sem
}
```

- 图例项自动取自 `series` 列取值；无 series 且 `y` 为多列时按列分组
  （图例=列名）。显式给出 `legend.categories` 时必须与数据取值/列名
  完全一致（validate_spec.py 强制）。
- 轴标签必须带单位；`units` 与标签不一致触发 warning。
- 数据含误差列（`<y>_sd` / `<y>_sem` / `<y>_err` 或 `error` 指定）时
  自动画误差棒。

## panels[]（多子图）

```json
{
  "figure": {"preset": "journal_2col", "panel_grid": [1, 2]},
  "panels": [
    {"figure": {"type": "schematic", "panel_label": "a"},
     "entities": [...], "relations": [...], "groups": [...],
     "legend": {...}, "annotations": [...], "layout": {...}},
    {"figure": {"type": "chart", "panel_label": "b"},
     "chart": {...}, "legend": {...}}
  ]
}
```

- 每个子图是一个完整子 spec（字段与单图相同），子图编号缺省按 a、b、c…
  自动分配；`panel_grid: [行, 列]` 控制排布（缺省自动）。
- 整张图导出为同一份 figure.svg/pdf/png；图层 gid 带 `panels/<编号>/`
  前缀；每个子图的实体/关系/图例独立过 validate_spec 核对。

## annotations[]（图内文字）

```json
{"id": "a1", "text": "serum starvation 24 h",
 "source": {"file": "paper.pdf", "page": 5,
            "quote": "after 24 h of serum starvation"}}
```

图内出现的每个独立数值都要能在来源语料或绑定数据文件中找到
（p53、IL-2、H3K27 这类名称中的数字不算数值）。确需材料外说明性
文字时给该条目加 `"allow_numbers": true` 和 `"note": "<理由>"`，
降级为 warning 并进入人工确认清单。

## layout（可选覆盖）

`ranks`: `{"e1": 0, "e2": 1}` 显式分层；`positions`: `{"e1": [x_mm, y_mm]}`
显式坐标（mm，y 向下）。反馈回路等自动分层不满意时使用。

## legend

- schematic：缺省时按实体 kind 自动生成；显式给出时 categories 的
  标签集合必须等于实际使用的 kind 集合，颜色互不重复。
- chart：缺省时按数据 series 取值生成。
- `show_relation_glyphs`: 图例中是否列出本图用到的关系图元。
