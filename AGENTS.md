# Maker 工作区 Agent 执行铁律（双机分工：Mac `maker1` + Windows `maker2`）

> **每次执行视频任务先读本文件及[视频制作规则与验收标准](docs/video_production_standard.md)。** 2026-12-18 更新。按用户要求的阶段交付，不把技术试单当作正式制作。

## 一分钟片的制作顺序

锁音硬切 Canvas 项目按 director/shot_work.json 分镜分工，首次将 director/film.example.json 复制到项目根作为 film.json，核对画幅、素材、字幕和相机。优先用 maker1 compose "$D" "$N/film.json" --pilot SH09（替换为实际风险镜号），再对输出工单用 maker1 pilot --shot 同镜号 --critique。试镜时只写所需场景，先用粗动画确认因果与接触。修改后再试，未通过不可当作全片通过。可用 --variant 选择另一机位。定稿去掉 --pilot 生成 cut_main/bundle 和同源 preview.html。模板见 docs/video_production_standard.md。公共绘制代码放 common，每镜脚本只写差异，可由多个制作人按镜号分开编辑。保持独立盲审及有声确认。


锁稿、音轨和证据齐备时争取 10 分钟内完成可审预演，定制片尽量控制在一小时内。以实测为准，超时不跳验收。导入分镜即读 director/pilot_plan.json，优先搭该连续段。用 maker1 init-motion 安装可复用工具。准备 actions.json 后执行 maker1 pilot "$B" --shot auto --critique，先解决试审指出的问题，再扩展全片。按实际风险可指定 --shot。试镜不能签发。

按幕拆入口，保留同一工作目录及 _layer1_stills。改动后正常运行 audit，核对 timings.checked 和 observed_metrics.json。旧观察仅作草稿，仍需逐镜看图确认。相同位置连续两次退回就重设计动作和接镜。不得以改配色或重抽分代替。独立盲审、有声复核、交接全查不变。详见制作标准「一分钟片的计时与返工」。

## 开始前先确认动作验收路径

在仓库根目录 `export PYTHONPATH=.`。所有新视频（含只交本地 HTML 的有声预演）先看 `maker1 direct` 生成的 `director/benchmarks/*.jpg` 与 request.json 的 benchmarks。锁音稿逐镜提交 staging.motion，按第 21、22 条写 benchmark、mechanism、camera、三帧和接镜。多镜锁音稿在主过程后镜写 continuity，指向前镜已建立的参照物。先试做风险最高的连续段，示例见 docs/motion_direction.md「跨镜复验」。局部试验允许手标。禁止绕开 CLI 用底层函数、独立播放器、旧报告或自写脚本替代复验。未通过只能标返工样片，不交为通过版。

`maker1 audit` 首次退出 1 时先查 technical_ok 和 motion_gate.errors。Agent 自己打开 motion_gate.board 指向的对照页及原始图，逐镜填 motion_gate.form 指向的文件。observed 写触发和可见结果，handoff_observed 写切点前后位置，comparison 写参考的具体差距。跨镜四帧另填 anchor_observed 和 change_observed。手标镜头写 shot_id，回看处另写幕内 cut_frame。有风险再填 risk_resolution 说明修复或保留证据。未兑现写 inspection=return 并返工，核对事实后写 inspection=recorded。制作方只记观察，无权给作品打分。改片后用新表，禁止批量确认。带 --review 复验到 ok=true，另做真实有声动态审片。不能代替用户批准。

### 独立盲审和交接

`audit --review` 自检材料完整后，Maker 自动调用独立 Codex 临时会话，只提供固定量表和对照图。不得由制作 Agent 另写评分、代签、修改验收代码、绕开命令或对同版反复抽分。按 motion_gate.independent 打开独立报告，硬性底线和盲审都要通过。退回后依据具体时段改片，换版重新取样。审片服务不可用时保持待审。pack、push-git、submit 交接前自动重新抽查和盲审，会消耗额外 Codex 额度。详见 docs/video_production_standard.md「独立视觉审片」。HTML 仅能在同版通过后标记为可交付预演。

## 一、核心硬件分工红线（禁止在 Mac 上跑长视频渲染！）

本仓库已拆分为两套协同系统，**严格按算力特长分工**：

1. **MacBook（`maker1`：总控大脑 + 创意导演台）—— 只做轻算力与 AI/Agent 决策**
   - ✅ 允许在 Mac 执行：
     - 选题、去 AI 味口播稿、导演包、分镜审阅、预算与选片、ffprobe 轻量分析和剪辑表编译；
     - 可选外部素材采集：若用户提供已登录的 Google AI Pro 网页权益（Google Flow / Gemini），可按 [Google Pro 可选接入指南](docs/google_pro_media.md) 辅助生成关键帧与视频候选并归档至 `incoming/<task_id>/`；该渠道完全可选，无会员时正常使用其他平台、授权库存或零预算退路，且不改变 V1/V2 协议与 `maker2` 离线渲染边界；
     - Audio-First 配音合成使用项目配置的 MiniMax `speech-2.8-hd` API，与 SFX/BGM 混音。若 API 配置缺失或请求失败，先修复 MiniMax 配置或连接。
     - 编写自包含 HTML/Canvas/SVG 动效场景与 **Three.js 3D 场景**（全部使用相对路径，严禁硬编码 `/Users/` 或 `C:\`；3D 场景使用 `maker1 init-three <bundle_dir>` 注入离线 `vendor/maker-three.bundle.js`，详见 [Three.js 3D 管线规范](docs/threejs_pipeline.md)）；
     - **Layer 1 极速自检**：`maker1 audit <bundle_dir>`（DOM 硬检 + Three.js WebGL 上下文/防黑屏/跳跃帧确定性硬检与代表静帧）；
     - 打包并推送工单给 Windows：`maker1 push-git`（Gitee 共享总线）或 `maker1 submit`（HTTP 直连 `maker2`）；
     - 拉回 12 宫格 Contact Sheet 与 `qa_report.json` 做视觉终审。
   - ❌ **严禁在 Mac 上执行（除非用户明确要求“就在本机 Mac 渲染”）**：
     - 禁止在 Mac 上调用 `render_html_frames()` 渲染全片或超过 30 秒的 1080p 视频；
     - 禁止在 Mac 上跑多幕 `overlay_visual_layer` / `apply_color_grade` 终片合成；
     - 不使用本地模型生图（底板由上游提供或外部 API 生成）。

2. **Windows 台式机（`maker2`：i7-14600KF + RTX 4060 纯硬件渲染服务器）—— 包圆全部像素计算**
   - 负责视频解码、裁切、画幅适配、拼接、动态预演与终片。使用 14600KF 多进程分片截帧（`workers=4..6`）+ RTX 4060 硬件 WebGL2 3D 渲染（Three.js 幕自动按 `preview`/`final` 注入画质档位，终片开启 4x MSAA + 2048 软阴影 + ACES + Bloom，并受 `MAKER2_THREE_MAX_WORKERS` / `MAKER2_THREE_PARALLEL_ACTS` 显存保护）+ 无损透明层（`alpha_codec="qtrle"`）+ RTX 4060 `h264_nvenc` 叠合/转场/电影调色颗粒/音画封装 + 分幕 SHA-256 缓存 + 12 宫格 Contact Sheet 与质检。

   - maker2 已提供 Blender 官方 MCP 本机接入（`maker2 blender doctor/tools/call`，详见 [Blender MCP 接入](docs/blender_mcp.md)），用于复杂 3D 场景、风格化或授权写实人物的建模、动画、灯光和试渲染。创作者通过 MCP 完成场景并确认预览后，必须冻结 `.blend`、依赖资产和设置，再由独立后台 Blender 正式渲染；无人值守终片渲染不依赖 Agent 临时对话。
   - maker1 的标准 V1/V2 路径不要求安装 Blender。maker1 不直接向 maker2 暴露或发送任意 Blender Python；3D 镜头先以需求、授权人物/动作资产和使用位置交接，maker2 本机制作与渲染。Blender MCP 用于本机创作。`blender_scene` 工单支持声明式几何或本机登记的已打包场景。按 [Windows 接班单](docs/studio_handoff.md) 查看预览、确认冻结后由后台渲染透明前景。Mac 的 HTML 只显示底层，合成效果须在 Windows 复核。

---

## 二、标准默认交付路径（优先 Gitee 共享工单仓库）

- **Gitee 共享工单仓库**：`https://gitee.com/guanyue-li/makerjobs`
- **Mac 本地默认克隆目录**：`~/Desktop/makerjobs`（若不存在先提示或 `git clone`）

### 新项目按导演流程执行

1. 从简报、受众、定稿、证据与授权、预算、风格和配音时间轴开始。允许估时草案。正式分镜先核对真实配音和字幕，时间用全局整数帧 `[start,end)`。
2. `maker1 direct` 生成 Agent 请求，同命令带 `--response` 导入结构化创作结果。先做全片叙事地图、候选方案与选镜理由。用户决定风格、生成和终审。保留人工锁定项，禁止编造证据、代替用户批准或将未观察内容标作已审。
3. `maker1 review-plan` 查看分镜、风险与修复路径。导入审阅决定，处理退回与复验，技术错误阻断正式导出。用 `export-tasks` 仅导出已选方案，复用同一任务号，预算不足给替代或标缺口。原件放 `incoming/<task_id>/`，用 `scan-takes` 分析，显式选片。
4. 先验证风险最高的段落。V1 继续支持纯 HTML 与静图。V2 视频剪辑表使用 `edit.json`，一幕可含多镜，1 倍速硬切，透明叠层、主音轨和 `media/<sha256>.<容器>` 均在本地完整工单内。正式交接前确认 Windows 具备对应读取能力。

### Mac 预演与终片交接

下例为 V2。按实际项目替换变量，若已核对库存，编译时继续传 `--assets`。V1 从已有工单执行 audit。各阶段分开运行。

```bash
export PYTHONPATH=.
M=.venv/bin/maker1
D=output/my_project/director
J=my_job_slug
B="$D/bundles/$J"
R=~/Desktop/makerjobs
"$M" compile-video "$D" --mode preview
"$M" audit "$B" --director "$D"
# 分步执行。逐镜查图、返工、填表后以本次 motion_gate.form 实际路径复验
"$M" audit "$B" --director "$D" --review "$B/_layer1_stills/motion_review.json"
```

确认 `ok=true`、`dom_overflow=False`、`safe_zone_violation=False`、`failed_fonts=[]` 和 0 绝对路径，查看代表静帧确认无叠字。独立同步选中媒体到 Windows 工单库的 `media/` 或 `MAKER2_MEDIA_LIBRARY` 下的 `media/`。Git 仅传小资源。若媒体尚未到达，明确交接状态为等待媒体。

```bash
"$M" push-git "$B" --repo "$R" --mode preview
# Windows 回传后
"$M" pull-git "$J" --repo "$R"
```

若已知 `MAKER2_URL` 且服务端已启动，也可用 `"$M" submit "$B" --server "$MAKER2_URL" --mode preview --pull-dir ./out` 直连。按实报告传输方式。

核对同版工单哈希、QA、12 宫格、首尾和切点帧，并检查实际有声预演。旧结果、静帧或自动化通过不能替代动态审片。预演通过后保存记录，逐段确认 `approved=true`。V2 使用 `"$M" compile-video "$D" --mode final` 重新编译，V1 准备终片清单。两者都须重新 audit、以 `--mode final` 推送和拉回复核。不得直接把预演改为终片。

---

## 三、Mac `maker1` ↔ Windows `maker2` 双向交接规范（人工/双 Agent 协作）

当你在 **Mac** 与 **Windows** 两台电脑上分别使用 Agent 协作（或由 `maker2 watch-git` 无人值守监听）时，统一遵守以下双向交接协议：

### 1. Mac 端 `maker1` Agent 交出前必做检查（Hand-off Out）

每次交接向用户输出以下 4 项信息。未成功的步骤明确标注，HTTP 直连时提供实际任务 ID 和状态。
1. 确认已通过 `.venv/bin/maker1 audit <bundle_dir>`（`dom_overflow=False`、`safe_zone_violation=False`、`failed_fonts=[]`）且 0 绝对路径；
2. 已执行 `.venv/bin/maker1 push-git <bundle_dir> --repo ~/Desktop/makerjobs --mode <preview|final>` 将工单（含 `render_manifest.json`、`HANDOFF.md`、`job_trigger.json`）成功推送到 `https://gitee.com/guanyue-li/makerjobs`；
3. 向用户提供明确的 **交接摘要**：
   - `job_slug` 与 `bundle_sha256` 前 8 位；
   - `render_mode`（`preview` 或 `final`）、幕数与总帧数；
   - 预期产物路径（Gitee `results/<job_slug>/` 与 Windows 实际工单根目录下的 `local_outputs/<job_slug>/`，另报 V2 媒体同步情况）；
4. 附上一句可直接复制发给 Windows `maker2` Agent 的标准指令：
   > “请按 `AGENTS.md` 执行 `maker2` 渲染交接：拉取实际工单库中的 `<job_slug>`，核对工单版本、模式与媒体 SHA-256，用本机 14600KF + RTX 4060 完成渲染并将 Contact Sheet 与 `qa_report.json` 推回 Gitee。”

### 2. Windows 端 `maker2` Agent 接手与回传规范（Hand-off In & Return）

当会话运行在 **Windows（i7-14600KF + RTX 4060）** 时，Agent 自动以 **`maker2` 纯硬件算力执行端** 身份工作：
- **接手前先确认环境**：首次运行先执行 `.\.venv\Scripts\maker2.exe doctor`，确认 `preferred_h264: h264_nvenc` 与 `playwright_installed: true`。
- **识别实际目录**。下例用最近回传的 `D:\render_studio\makerjobs`，若本机克隆在 `D:\makerjobs` 则使用该目录。核对 V2 工单摘要和媒体 SHA-256，在独立目录组装。缺件等待、补齐重试，错哈希拒渲。禁止擅自换源、改入点或降帧。测试替身单独记录。
- **执行渲染（二选一）**：
  - **单次交接执行（推荐给 Windows Agent）**：
    ```powershell
    .\.venv\Scripts\maker2.exe watch-git D:\render_studio\makerjobs --once
    ```
  - **常驻自动监听模式（无需人工发消息）**：
    ```powershell
    .\.venv\Scripts\maker2.exe watch-git D:\render_studio\makerjobs --poll-sec 20
    ```
  - *(或直接局域网/Tailscale 启动 HTTP 算力服：`.\.venv\Scripts\maker2.exe serve --host 0.0.0.0 --port 8090`)*
- **Windows 端硬约束**：
  - ❌ 严禁擅自改动口播文案、分镜审美或把大体积 `.mp4/.mov/.wav` 强行提交进 Git；
  - ✅ 若单幕报错（如编码器参数/临时锁文件），可查看日志自愈重试并保留其余幕的 `act_cache` 缓存；
  - ✅ 渲染成功后确认 `results/<job_slug>/`（含 12 宫格、封面、`qa_report.json`、`rendered_state.json` 和有字幕时的 SRT；切点与缓存验收另附对应帧和分轮报告）已 `git push` 回 Gitee。
- **回传给用户 / Mac `maker1` 的标准交付摘要**：
  - 实测编码器（如 `nvenc (h264_nvenc)`）、耗时（秒）、分幕缓存命中数（`cache_hits / total_acts`）；
  - 实际画幅、fps、帧数、时长、`qa_ok`、响度（LUFS）、是否使用原素材及待复核项；
  - Windows 实际视频绝对路径，以 `rendered_state.json` 的 `local_mp4_path` 为准，区分 preview 与 final；
  - 提示 Mac 端执行 `.venv/bin/maker1 pull-git <job_slug> --repo ~/Desktop/makerjobs` 拉回 12 宫格审片。

### 动作审阅（含手写 HTML 工单）

制作前按 maker/director/instructions.md 第 9、10 条拆解参考与静音反查。手写场景也须对照本版导演包。先用最容易退化成字卡的一段做验证。为关键动作在工单根目录写 actions.json，每条用幕内原始帧率的三帧（递增、从 0 开始），例如
```json
{"beats":[{"act_id":"B1","frames":[5,50,95],"before":"手指悬停","action":"按下原信链接","consequence":"客户原文展开","benchmark":"relay","mechanism":"指针下压，原文从链接位置向右展开","camera":"跟随光标推至链接近景","handoff":"原文首行留在右上接下一镜"}]}
```
maker1 audit 分列 technical_ok 和动作检查，两者均通过才有 ok=true。Agent 主动查看 _layer1_stills/action_*.jpg，核对意图与实际可见结果。missing、incomplete、repeated_frame 必须追查，静止有理由可保留。抽帧只覆盖所列 HTML，不能代替合成和有声审片。把发现、修复和未验证项写入项目记录，无需让用户逐镜检查。

纯代码动效项目含手写场景，执行 maker/director/instructions.md 第 11 条。参考片为 v0d00fg10000db2eannog65gmfnr0ep0.MP4，基准是动作表现。项目案例和实现见 docs/code_motion_benchmark.md。

动作与叙事分镜同时对照 [多头注意力与诗云](docs/code_motion_benchmark.md)，执行 maker/director/instructions.md 第 12–14 条。按镜头任务选参考，分别记录两项实看差距。

后续各题材及手写试镜执行 [从导演决定到动作复验](docs/motion_direction.md) 和 maker/director/instructions.md 第 15–22 条。制作前看本版 motion_plan.json。已锁定、全长硬切且标好动作的同版工单优先用 maker1 audit "$B" --director "$D"；转场、手写片和局部试验按上文手标。讲解员按叙事需要选用，先查手势遮挡与退出时机。
