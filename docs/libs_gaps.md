# `7skulll/libs` 复用清单与能力缺口记录

本文档基于固定提交 `bf7c55756a4c0e7024a7ef448cdf177764e1dcc6`（`7skulll-libs==3.0.0`），记录 **Maker** 项目实际复用的 `libs` 能力、**`libs` 中尚未提供但制作系统必需的能力**，以及我们优先选用的成熟开源方案。

---

## 一、已直接复用的 `libs` 能力（零重复造轮子）

| 模块 | 复用的公开入口 | 在 Maker 中的用途 |
|---|---|---|
| `libs.core` | `write_json`, `write_text` | 原子落盘时间线、Markdown、HTML、Manifest JSON |
| `libs.core` | `cache_key`, `ContentCache` | 卡片单页增量渲染缓存与输出方案指纹（局部失效） |
| `libs.core` | `BudgetLedger`, `BudgetExceededError` | 外部供应商三段式费用账本（预留/结算/释放） |
| `libs.core` | `clean_text` | 清洗 Brief、标题、大纲与 `draft` 导入文案 |
| `libs.media_kit` | `probe_media`, `probe_audio` | 上传探测尺寸/时长/编码、成片回读 |
| `libs.media_kit` | `trim_media`, `extract_frame` | 视频片段裁剪、封面抽帧 |
| `libs.media_kit` | `AudioTrack`, `AudioDucking`, `mix_audio_tracks`, `normalize_audio_loudness` | 旁白+BGM 闪避混音与 EBU R128 响度归一化 |
| `libs.media_kit` | `schedule_subtitle_cues`, `merge_subtitle_cues`, `write_srt`, `read_subtitles` | 字幕排布、防重叠归整、SRT 生成与质检回读 |
| `libs.media_kit` | `verify_video_output`, `measure_loudness`, `detect_black_frames`, `detect_silences` | 成片技术规格校验、LUFS 响度测量、黑场与静音检测 |
| `libs.media_kit` | `validate_timeline_cuts`, `score_slideshow_risk`, `check_shot_variation` | 渲染前时间线静态预检与分镜诊断 |
| `libs.media_kit` | `synthesize_pulse_wav` | 离线测试与 Mock 供应商音频生成 |
| `libs.image_kit` | `plan_image_fit`, `fit_text_in_box` | 封面/视频图片 cover/contain 裁切几何、标题字号测量 |
| `libs.motion_kit` | `render_html_frames`, `render_html_still`, `audit_html_frames`, `render_contact_sheet`, `render_motion_image_clip`, `concatenate_with_transitions`, `write_styled_ass`, `burn_subtitles`, `eval_camera`, `frame_to_fit_box`, `eval_parallax`, `sample_camera_track`, `check_contrast_ratio`, `resolve_type_scale`, `export_theme_css_vars` | 2D 程序化镜头沙箱逐帧渲染、Layer 1 静帧直出、DOM 溢出与安全区硬检、局部 Contact Sheet、动效与视觉 Token 计算、Ken Burns 运镜与转场合成 |
| `libs.content_kit` | `count_text`, `check_text_length` | 中英混排字数统计与单页文案长度校验 |
| `libs.document_kit` | `parse_markdown_outline` | 解析 Markdown 大纲为轮播分页与文章章节 |
| `libs.guard_kit` | `validate_path_scope`, `validate_egress_url`, `build_audit_event` | 项目路径越界防护、外部供应商域名/私网拦截与安全审计事件 |

---

## 二、`libs` 中没有的能力（缺口记录与成熟开源替代）

以下能力在 `7skulll/libs@bf7c557` 中不存在，项目优先引入成熟开源库实现，避免重复造轮子：

### 1. 视频多片段拼接与静态图片转视频片段（Video Assembly & Still-to-Video）— ✅ 已补入本地 `libs.media_kit`
- **原缺口描述**：`bf7c557` 版本的 `libs.media_kit` 缺少静图转视频片段、多段统一规格后拼接与独立音轨封装。
- **已补入能力**：已在 `/Users/macbook/Desktop/libs/media_kit.py` 新增 `concatenate_videos`（支持 `audio_mode="drop" | "keep"`）、`render_image_clip`、`mux_video_audio`（支持 `mismatch_policy="pad_audio" | "shortest" | "error"` 及 `audio_path=None` 静音封装），并已在 [maker/renderers/video.py](file:///Users/macbook/Desktop/maker/maker/renderers/video.py) 全量切换调用，彻底移除了 Maker 中的手写 FFmpeg 拼接/封装命令。

### 2. HTML/CSS 模板渲染为精确尺寸 PNG 及 DOM 文本溢出检测（Headless Browser Card Rendering）— ✅ 已补入本地 `libs.motion_kit`
- **原缺口描述**：`libs.image_kit.fit_text_in_box` 仅支持基于 Pillow 的单字体纯文本墨迹框测量，缺少现代 HTML/CSS 渲染、浏览器沙箱与 DOM 溢出硬检。
- **已补入能力**：已在 `/Users/macbook/Desktop/libs/motion_kit/html_render.py` 补齐 `render_html_still()`（静帧直出 PNG）、`audit_html_frames()`（DOM 溢出 / 安全区越界 / 字体加载状态硬检）与增强版 `render_html_frames()`（支持 `start_frame`/`end_frame` 区间渲染、`block_external_requests` 网络沙箱、`preset` 与本机 Chromium 自动发现）；已在 [maker/renderers/video.py](file:///Users/macbook/Desktop/maker/maker/renderers/video.py) 与 [maker/profiles/themes.py](file:///Users/macbook/Desktop/maker/maker/profiles/themes.py) 全量切换调用。图文卡片渲染（[maker/renderers/graphics.py](file:///Users/macbook/Desktop/maker/maker/renderers/graphics.py)）保留复用共享沙箱辅助 [_browser.py](file:///Users/macbook/Desktop/maker/maker/renderers/_browser.py) 与 Pillow 回退路径。

### 3. Markdown 转 HTML 渲染（Markdown-to-HTML）
- **缺口描述**：`libs.document_kit` 仅提供 `parse_markdown_outline`（提取标题与列表树），**没有**将 Markdown 正文渲染为 HTML 的入口。
- **成熟开源替代**：直接复用 `libs[outline]` 已引入的成熟库 `markdown-it-py` + `Jinja2`。
- **上游建议**：可在 `libs.document_kit` 补充 `render_markdown_html`。

### 4. 二进制文件魔数与 MIME 类型识别（Magic-Byte MIME Detection）
- **缺口描述**：`libs.media_kit.probe_media` 依赖 `ffprobe`，不负责通用上传文件的魔数识别（例如区分图片、字体、音频、视频、文档或伪造扩展名）。
- **成熟开源替代**：`filetype`（纯 Python 魔数检测，无 `libmagic` 系统 C 库依赖）+ `Pillow`（图片解码与像素上限检查）。
- **上游建议**：可在 `libs.core` 或 `libs.media_kit` 增加轻量的文件类型嗅探辅助函数。

### 5. 任务队列、租约认领与幂等/版本化持久化（SQLite WAL Job Queue & Leasing）
- **缺口描述**：`libs` 定位为无状态领域操作库，不包含多表持久化、事务性任务租约（lease/heartbeat/fencing）、项目级幂等键、产物清单/ZIP 打包和 SSE 事件流。
- **成熟开源替代**：Python 标准库 `sqlite3`（WAL 模式 + `BEGIN IMMEDIATE` 事务租约）、`FastAPI`、`Pydantic v2`、`sse-starlette`、`Typer` + `httpx`。
- **上游建议**：属于应用服务层职责，无需合入 `libs`。

### 6. 外部 AI 供应商任务状态机（TTS / AI 生图超时查单防重计费）
- **缺口描述**：`libs.core.BudgetLedger` 提供了费用预留/结算/释放账本，`libs.guard_kit` 提供了外发 URL 校验与审计事件，但**没有**统一的外部异步生成任务网关（记录 `external_task_id`、超时先查单再决定是否交回人工确认、取消上游任务）。
- **实现方式**：在 `maker/adapters/providers.py` 中组合 `BudgetLedger` + `guard_kit` 实现，并提供 `MockExternalProvider` 用于离线与集成测试。

### 7. 系统字体发现与中文字体回退策略
- **缺口描述**：`libs.image_kit.fit_text_in_box` 明确要求调用方传入具体字体文件路径且不处理自动换行与字体回退。
- **实现方式**：在渲染层结合项目已登记字体素材（`role="font"`）与系统字体回退列表，并在 `QualityReport` 中显式报告 `font_fallback_used`。
