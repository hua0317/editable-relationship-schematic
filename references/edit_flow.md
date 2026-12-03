# 保源编辑流程（改图任务专用）

仅当 task 要求编辑既有图稿时读本文件；生成任务不需要。

## 输入分支

- **输入是本 Skill 的 figure_spec.json**：改 spec 重渲染（首选，图例/布局自动
  同步），走标准流程第 5–6 步。
- **输入是既有 SVG**（第三方图稿）：按下面的 ops 流程。

## ops 编辑流程

1. **先列清单，不要通读 SVG**：列出可寻址元素（id | 标签 | 文本 | 填充 |
   描边）。大型 SVG 先 `--texts` 只看带文字元素，`--limit N` 控制条数
   （默认 200），避免单次响应超长被截断：

   ```bash
   python3 $SK/scripts/edit_svg.py --svg /input/figure.svg --list --texts
   ```

2. **写显式操作清单** `/app/work/ops.json`：`set_text` / `set_fill` /
   `set_stroke` / `set_font_size` / `translate`，按元素 id 或精确文本
   定位，每条写 `reason`（依据 task 的哪条要求）。不确定 id 时用
   `{"match": {"text": "精确旧文本"}, ...}` 按文本定位。

3. **执行编辑**：

   ```bash
   python3 $SK/scripts/edit_svg.py --svg /input/figure.svg --ops /app/work/ops.json \
       --out /app/output/figure/figure_edited.svg --export-dir /app/output/figure \
       --report /app/work/check/edit_report.json
   ```

   脚本只改目标元素，其余元素逐一哈希核对（edit_report.json 报告改动数
   与保留验证数）；XML 声明、DOCTYPE、注释（含溯源注释）与命名空间前缀
   （Inkscape/sodipodi 等）原样保留。

4. **重导出**：按 cairosvg → rsvg-convert → inkscape → chromium headless
   实测探测；全部不可用时如实记录"未重导出"，**不得假装已导出**。

5. **编辑产物同样过导出复检**：

   ```bash
   python3 $SK/scripts/export_check.py --svg /app/output/figure/figure_edited.svg \
       --png /app/output/figure/figure_edited.png --pdf /app/output/figure/figure_edited.pdf \
       --figdir /app/output/figure --report /app/work/check/export_edited.json
   ```

6. **新标签/数值仍需过来源核对**：把新内容登记进 er_list 与 spec 后用
   validate_spec.py 核对（改图引入的任何文字都不能是材料外内容）。

## result.json（编辑任务）

在 `result.edited_source`（或契约指定字段）放编辑后 SVG 路径，
`change_log` 逐条记录改动（目标、旧值、新值、原因）；未改动的元素
以 edit_report 的保留验证数为证。
