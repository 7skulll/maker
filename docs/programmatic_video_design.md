# Maker 2D 程序化视频改造与 Libs 扩展边界设计

> 状态：已微调定稿（优先落地 Maker 侧改造，Libs 侧扩展按同契约后续合入并无缝切换）。

## 边界划分总原则（对齐 `LIBS_STANDARD.md`）

判断一项能力放 `libs` 还是放 `maker`，只看一条硬标准：

- **放 `libs`**：语义长期稳定、无业务耦合、跨项目（maker、独立 Agent 脚本、其他视频项目）都会复用的确定性数学计算、通用校验原语、引擎无关渲染底层。
- **放 `maker`（不建议进 `libs`）**：具体审美风格与视觉资产、HTML 业务组件/镜头模板、任务数据契约（Pydantic Plan）、三层预演审批状态机、缓存失效策略与产品级质检门禁。
- **放 `libs/skills/video-produce`**：面向编码 Agent 的创作纪律、迭代止损规则与审片停止条件。

> 按 `LIBS_STANDARD.md` 第 4 节约定：Maker 可先用本地适配模块完成验证与落地，待 `libs` 扩展合入并锁版本后，将本地适配层一键切换为直接导入 `libs.motion_kit` 公开接口。

---

## 一、规划写进 `libs` 的扩展清单（后续阶段实施）

鉴于现有 `libs/motion_kit.py` 已超过 2000 行，**实施阶段 1 前直接将 `libs/motion_kit.py` 拆为内部子包 `libs/motion_kit/`**（如 `camera.py`、`primitives.py`、`render.py`、`review.py`），通过 `__init__.py` 保持 `from libs.motion_kit import ...` 100% 向后兼容；同步更新 `libs/README.md` 任务索引、`libs/docs/motion.md` 与 `libs/skills/video-produce/SKILL.md`。

### 1. 2D 虚拟摄像机纯计算原语（纯标准库，无 I/O）

| 公开入口 | 核心职责与约束 | 参考来源 |
| :--- | :--- | :--- |
| `eval_camera(frame, keyframes, *, viewport, mode="smooth_zoom", rho=1.4142, shake=None)` | 给定关键帧列表，按帧输出 `x/y/zoom/rotation_deg`、锁死 `transform-origin: 0 0` 的 `css_transform` 与 `visible_world_rect`。强制校验运镜区间不重叠；`mode="smooth_zoom"` 走 Van Wijk & Nuij 双曲弧线（自动先拉远再落焦），`mode="direct"` 走对数缩放 + 常规缓动；`shake` 走确定性正弦叠加微漂移。 | D3 `interpolateZoom` + HyperFrames Scroll Camera Story |
| `frame_to_fit_box(box, *, viewport, padding=0.12)` | 输入世界包围盒 `(x0, y0, x1, y1)`，自动反推出将其居中框入视口并保留边距的 `{"x", "y", "zoom"}`。 | Motion Canvas Camera / Manim `MovingCameraScene` |
| `eval_parallax(camera_state, *, depth=1.0, viewport, anchor)` | 按图层深度（`0.0` 固定 HUD、`0.25` 背景、`1.0` 主世界、`1.2` 前景）输出该层独立的 `css_transform`。 | 通用 2.5D 视差数学 |
| `sample_camera_track(total_frames, keyframes, *, layers=(...), ...)` | 一次性采样全片或指定区间的各图层变换表，便于直接序列化进 `props` 喂给前端 `seekFrame`。 | 确定性轨道预计算 |

### 2. 2D 动效与视觉 Token 纯计算原语（纯标准库，无 I/O）

| 公开入口 | 核心职责与约束 | 为什么进 `libs` |
| :--- | :--- | :--- |
| `plan_stagger(count, *, start_frame, stagger_frames=4, duration_frames=18)` | 生成多元素交错入场的精确起止帧区间表。 | 消除齐刷刷僵硬入场，所有 2D 视频通用。 |
| `eval_stroke_reveal(frame, start_frame, end_frame, path_length, *, easing=...)` | 计算 SVG 路径描边生长的 `stroke_dasharray` / `stroke_dashoffset`。 | 折线、箭头、地图路线、高亮下划线高频复用。 |
| `eval_mask_reveal(frame, start_frame, end_frame, *, direction="up", easing=...)` | 计算大标题/卡片裁切揭示的 `clip_path`（`inset(...)`）。 | 替代廉价 `opacity` 淡入的通用基础动效。 |
| `check_contrast_ratio(fg_hex, bg_hex)` | 计算 WCAG 2.1 相对亮度对比度，返回比值及 AA/AAA 达标标记。 | 纯数学校验，防止任何主题配出看不清的字。 |
| `resolve_type_scale(width, height, *, base_ratio=0.032, ratios=...)` | 按画幅短边比例换算多档字号（`hero/h1/h2/body/caption/stat`）。 | 统一解决 16:9 横屏与 9:16 竖屏字号错配。 |
| `export_theme_css_vars(tokens, *, prefix="theme")` | 将结构化语义 Token 字典校验并序列化为 `:root { --theme-*: ...; }` CSS 块。 | 只提供格式契约与导出机制，不绑死具体业务配色。 |

### 3. 确定性渲染与审片底层增强（显式 I/O，保持向后兼容）

- `render_html_frames()` 增量升级（**保持返回 `pathlib.Path` 签名不变**）：
  - **区间渲染参数**：保留必填 `duration_frames: int`，新增 `start_frame: int = 0`、`end_frame: int | None = None`（默认等于 `duration_frames`）。前端 `window.seekFrame(frame_idx, fps, props)` 始终接收全局帧号 `range(start_frame, end_frame)`，确保局部重渲与多进程分片时动画相位一致。
  - **网络沙箱开关**：新增 `block_external_requests: bool = True` 与 `allowed_local_roots: Sequence[str | pathlib.Path] = ()`，仅放行 `data:`、`about:blank`、入口 HTML 文件及显式授权的本地目录。
  - **浏览器路径与编码预设**：新增 `browser_executable_path: str | pathlib.Path | None = None`（对接上层本机 Chromium 自动发现）与 `preset: str = "medium"`（预览阶段可传 `"ultrafast"`）。
  - **WebGL 后端可选**：`webgl_backend: Literal["auto", "swiftshader", "hardware"] = "auto"`，允许 macOS 本机有 GPU 时不强制走纯 CPU SwiftShader。
- **独立 DOM 硬检函数**：新增 `audit_html_frames(html_source, *, frames, width, height, fps=30, props=None, safe_zone=None, block_external_requests=True, browser_executable_path=None) -> dict[str, Any]`，在不破坏 `render_html_frames()` 返回类型的前提下，采样指定帧的 DOM 溢出（`scrollHeight > clientHeight` / `scrollWidth > clientWidth`）、安全区越界、字体加载状态（`document.fonts`）。
- **静帧直出模式**：新增 `render_html_still(html_source, output_path, *, frame, width, height, fps=30, props=None, transparent=False, block_external_requests=True, browser_executable_path=None) -> pathlib.Path`，专供 Layer 1 版式静帧预演（毫秒级出单张 PNG，不启动 FFmpeg）。
- `render_contact_sheet()` 增强：
  - 新增 `time_range: tuple[float, float] | None = None`，支持针对单个镜头或转场区间（如 `4.0s–5.5s`）做高密度局部 Strip 抽帧审片。

### 4. Agent 创作与审片纪律（`libs/skills/video-produce/SKILL.md`）

- 补充逐层叠加与剥离排错法：主体与主运动 → 摄像机 → 背景动态 → 表面质感；反复改崩时强制回退最简层，严禁叠床架屋打补丁。
- 补充硬性停止门禁：每轮审片先过 DOM 硬检，再对照关键帧三联图列出具体视觉缺陷清单，差异清零前禁止进入终渲。

---

## 二、Maker 仓库内改造清单（本轮优先实施）

### 1. 具体美术风格包与 Token 注册表（落 `maker/profiles/themes.py`）

- 沉淀 `editorial_dark`（B 站财经/科普深色风）与 `clean_light`（浅色极简风）两套具体风格包：Radix 色阶语义配色、默认字体栈、颗粒/纸纹参数、默认 Motion Envelope 节奏与 WCAG 对比度自检。
- 提供 `get_theme(theme_id)`、`list_themes()`、`export_theme_css(theme_id, width, height)`，供 Block 模板与图文卡片复用。

### 2. 可编辑 2D 镜头块注册表（落 `maker/renderers/templates/motion_blocks/` 与 `maker/renderers/motion_blocks.py`）

- 沉淀 5 个高频 2D 镜头 HTML 骨架，全部使用 `container-type: size` + `cqmin` 容器单位、`var(--theme-*)` CSS 变量，并实现确定性 `window.seekFrame(frame, fps, props)` 及默认 `preview_frame_ratio`（入场完成后的稳定代表帧，避免 Layer 1 静帧拍到空白）：
  1. `world_canvas.html`：4 层 2.5D 摄像机世界画布（HUD / 背景 / 主世界 / 前景视差）
  2. `stat_counter.html`：大数字滚动冲击卡（支持单位、副标题、同比标签与高亮下划线）
  3. `timeline_steps.html`：时间线推进（交错入场节点 + SVG 路径描边连接线）
  4. `bar_compare.html`：对比柱状图（多组数据平滑生长 + 数值标签 + 注释角标）
  5. `flow_diagram.html`：机制流程图（节点卡片 + 箭头描边生长 + 焦点高亮）

### 3. `programmatic` 镜头契约与 Previs/Final 槽位（落 `maker/contracts/plans.py`）

- 在 `VideoClipPlan` 中新增 `media_kind = "programmatic"`：
  - `asset_id` 放宽为 `str | None = None`，通过 `model_validator` 按 `media_kind` 分支校验：`video`/`image` 必有 `asset_id` 且满足 `0 <= source_start_ms < source_end_ms`；`programmatic` 必有 `block_template` 或 `html_asset_id`。
  - 新增字段：`block_template`、`html_asset_id`、`theme_id`、`camera_keyframes`、`props`、`preview_frame`（Layer 1 代表帧，未指定时按模板默认稳定帧比例自动计算）、`motion_events`、`previs_slots`（记录 `layout_still` / `animatic` / `final` 产物槽位）。
- **叠加轨边界决策（采用方案 B 渐进落地）**：本轮 `VideoClipPlan` 保持主轨全屏拼接语义（避免引入渲染器未消费的死字段），透明叠加层后续按 `VideoOutputPlan.overlays` 独立轨道对接 `libs.motion_kit.overlay_visual_layer`。

### 4. 分镜级增量缓存、Programmatic 渲染与 Layer 1 静帧预演（落 `maker/renderers/video.py`）

- 引入 `ContentCache` 实现 clip 级增量缓存（缓存键覆盖 `clip_kind` + `html_hash` + `props_hash` + `theme_id` + `camera_keyframes` + `w` + `h` + `fps` + `stage`），单镜修改不重渲其余分镜。
- 在 `VideoRenderer` 接通 `media_kind == "programmatic"` 渲染路径，并提供 `render_layout_stills()` 供 Layer 1 静帧版式预演与 DOM 硬检。
- 在 `VideoRenderResult` 记录 `programmatic_audits` 与 `layout_stills`，无缝衔接质检门禁。

### 5. 产品级质量报告与发布门禁（落 `maker/quality/video_qa.py`）

- 将 programmatic 镜头的 DOM 溢出、安全区越界、字体加载/回退状态与 Contact Sheet 路径统一装配进 `QualityReport`：
  - `programmatic_dom_overflow`：`severity="error"`（阻断发布）
  - `programmatic_safe_zone`：`severity="warning"`（交人工复核）
  - `programmatic_font_fallback`：`severity="warning"`（提示使用了回退字体）

### 6. 存量代码清理与共享浏览器辅助（落 `maker/renderers/`）

- 抽离 `maker/renderers/_browser.py`：统一本机 Playwright Chromium 自动发现、严格沙箱路由（`block_external_requests`）、静帧截图 `render_html_still`、DOM 硬检 `audit_html_frames` 以及本地带沙箱/preset 的 `render_html_frames_sandboxed`（待 `libs` 补齐后直接切换调用 `libs.motion_kit`）。
- 更新 `maker/renderers/graphics.py` 复用 `_browser.py`。
- 清理 `maker/renderers/video.py` 冗余裁图：当 `plan.image_motion != "static"` 时跳过未使用的 Pillow `prepared_img` 裁图。

---

## 三、实施顺序（先 Maker，后 Libs）

1. **阶段 A（本轮落地 Maker）**：落盘本设计文档 → 抽离 `_browser.py` 与清理 `video.py` → 沉淀主题风格包与 5 个 2D Block 模板 → 扩展 `VideoClipPlan` 与 `VideoRenderer`（programmatic + clip 缓存 + Layer 1 静帧）→ 升级 `video_qa.py` → 补齐单元测试全绿。
2. **阶段 B（后续扩 Libs）**：拆分 `libs/motion_kit/` 子包，实现 2D Camera（配 D3 数值回归单测）、动效/Token 原语、`render_html_still`、`audit_html_frames`、`render_html_frames` 增量参数与 `render_contact_sheet(time_range=...)`，更新 `libs/README.md`、`libs/docs/motion.md` 与 `SKILL.md`。
3. **阶段 C（联调与锁版本）**：将 Maker 里的 `_browser.py` / 主题导出适配层切换为直接调用 `libs.motion_kit`，挑 `ai_debt_crack_bilibili` 2–3 个镜头真片验证，锁定 `maker/pyproject.toml` 中的 `libs` commit SHA 并更新 `maker/docs/libs_gaps.md`。
