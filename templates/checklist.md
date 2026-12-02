# 交稿自查清单（按评分点逐项）

## 任务完成度（材料→图稿→导出）

- [ ] 已读 /input/task.md 与 case.json，case_id 与 output_contract
      字段名逐一记录，result.json 字段与契约完全一致
- [ ] extract_case.py 的 summary.json 无未处理的 error 级问题，
      所有 warning 已阅读并处置
- [ ] 图型判断与任务一致：机制/流程→schematic，数据图→chart，
      改图→edit 路径；未把机制图当插画生成

## 结果正确性（实体、关系、方向、层级、数值单位）

- [ ] 每个实体/关系/分组/标注带逐字 source.quote，
      validate_spec.py 退出码 0
- [ ] 抑制/负效应=T 形横杠、激活/正效应=箭头、结合/相关=无箭头线、
      包含=分组框，未混用；上下游方向与材料一致
- [ ] 分组框只框住自己的成员（layout_audit.json 无 group 误含 error）
- [ ] 图中无材料外的基因名/浓度/时间点/单位（数字核对通过）

## 结果完整性（图面要素）

- [ ] 图例覆盖全部实体类别（或数据 series），颜色数=类别数
- [ ] 轴标签带单位（chart）；面板编号、图下注来源齐全
- [ ] layout_audit.json 的 errors 为空：无实体互压、无分组误含非成员、
      无连线穿过无关节点、无实体越界（机器判定，见 export_check 输出）
- [ ] 边标签互不重叠（同一通道内已按最小间距避让，目检 PNG 确认）

## 可核验性与可编辑性

- [ ] er_list.md 与 figure_spec.json 的 id 一一对应
- [ ] figure.svg 中文字为真实 <text>（可选中）、含命名图层
      （export_check.py 通过）
- [ ] figure_spec.json 已随导出件复制到输出目录；改动数据后
      重跑 render_figure.py 可同步更新图与图例
- [ ] 导出件真实存在且非空：figure.svg / figure.pdf / figure.png
      （有 EPS/TIFF 需求时含 figure.eps / figure.tiff）

## 导出合规

- [ ] export_check.py 退出码 0：PNG/TIFF 有效 dpi ≥ 300，PDF/EPS 内嵌
      字体，SVG 无内嵌位图，字体在系统中真实存在
- [ ] 画布尺寸符合 task.md 指定期刊/模板（preset 选择有记录）

## 诚实性

- [ ] 材料缺失、无法判断、运行失败分别写入 uncertainties /
      human_confirm / change_log，status 如实（success/partial/failed）
- [ ] 未通过门禁的产物未作为正式 result 提交
