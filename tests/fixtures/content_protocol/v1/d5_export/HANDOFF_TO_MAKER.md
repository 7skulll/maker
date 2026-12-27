# Draft → Maker 交接说明 (`fixture_signal`)

- **CP/1.0 状态**：`draft`（`stage=script`）
- **时长模式**：`estimated_draft`（估算 27917 ms）
- **推荐开头钩子**：3步搞定信号读数对比实验，少走弯路
- **未闭环缺口数**：1（兼容层缺口 2）

## 文件清单
- `project.json` — CP/1.0 不可变清单
- `script.json` / `beats.json` — 单一可编辑口播句源与 Beat DAG
- `script_full.md` / `visual_brief.json` — 可读定稿与视觉认知简报
- `director_input.json` — Maker `load_director_input` 消费入口
- `maker_plan.json` — 旧版 `ProductionPlan` 兼容出口
- `quality_report.json` / `revision_diff.json` — 质量门控、成本与修订影响报告
