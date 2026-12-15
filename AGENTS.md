# Maker 工作区 Agent 执行铁律（双机分工：Mac `maker1` + Windows `maker2`）

> **每次新开会话操作本仓库视频制作任务前，必须先遵守本文件约定。**

## 一、核心硬件分工红线（禁止在 Mac 上跑长视频渲染！）

本仓库已拆分为两套协同系统，**严格按算力特长分工**：

1. **MacBook（`maker1`：总控大脑 + 创意导演台）—— 只做轻算力与 AI/Agent 决策**
   - ✅ 允许在 Mac 执行：
     - 选题、去 AI 味口播稿、分镜设计；
     - Audio-First 配音合成（优先 MiniMax `speech-2.8-hd` API，无 Key 兜底 `edge-tts`）与 SFX/BGM 混音；
     - 编写自包含 HTML/Canvas/SVG 动效场景（全部使用相对路径，严禁硬编码 `/Users/` 或 `C:\`）；
     - **Layer 1 极速自检**：`maker1 audit <bundle_dir>`（DOM 硬检 + 关键帧静帧拼图，耗时 <15 秒）；
     - 打包并推送工单给 Windows：`maker1 push-git`（Gitee 共享总线）或 `maker1 submit`（HTTP 直连 `maker2`）；
     - 拉回 12 宫格 Contact Sheet 与 `qa_report.json` 做视觉终审。
   - ❌ **严禁在 Mac 上执行（除非用户明确要求“就在本机 Mac 渲染”）**：
     - 禁止在 Mac 上调用 `render_html_frames()` 渲染全片或超过 30 秒的 1080p 视频；
     - 禁止在 Mac 上跑多幕 `overlay_visual_layer` / `apply_color_grade` 终片合成；
     - 不使用本地模型生图（底板由上游提供或外部 API 生成）。

2. **Windows 台式机（`maker2`：i7-14600KF + RTX 4060 纯硬件渲染服务器）—— 包圆全部像素计算**
   - 负责：14600KF 多进程分片截帧（`workers=4..6`）+ 无损透明层（`alpha_codec="qtrle"`）+ RTX 4060 `h264_nvenc` 叠合/转场/电影调色颗粒/音画封装 + 分幕 SHA-256 缓存 + 12 宫格 Contact Sheet 与质检。

---

## 二、标准默认交付路径（优先 Gitee 共享工单仓库）

- **Gitee 共享工单仓库**：`https://gitee.com/guanyue-li/makerjobs`
- **Mac 本地默认克隆目录**：`~/Desktop/makerjobs`（若不存在先提示或 `git clone`）

### 标准 4 步执行流（Mac 端 Agent 必循）

1. **构建标准相对路径工单目录**（符合 `maker.protocol.render_bundle.RenderManifest`）：
   ```text
   <bundle_dir>/
   ├── render_manifest.json    # 纯相对路径，render_mode="preview" 或 "final"，encoder="auto"
   ├── scenes/*.html           # 确定性 window.seekFrame(frame, fps, props)
   ├── plates/*.png            # 可选电影底板
   └── audio/master.m4a        # Audio-First -14 LUFS 主音轨
   ```
2. **Mac 端跑 Layer 1 硬检与静帧自检（必须通过）**：
   ```bash
   .venv/bin/maker1 audit <bundle_dir>
   ```
   确认 `dom_overflow=False`、`safe_zone_violation=False`、查看静帧拼图确认 0 叠字/0 穿帮。
3. **一键推送工单给 Windows `maker2` 渲染（绝不在 Mac 渲全片）**：
   ```bash
   .venv/bin/maker1 push-git <bundle_dir> --repo ~/Desktop/makerjobs --mode final
   ```
   *(若 Windows 已启动 `maker2 serve` 且已知 `MAKER2_URL`，也可用 `.venv/bin/maker1 submit <bundle_dir> --server <URL> --mode final --pull-dir ./out` 直连推送。)*
4. **Windows 渲完后，Mac 拉回审片**：
   ```bash
   .venv/bin/maker1 pull-git <job_slug> --repo ~/Desktop/makerjobs
   ```
   查看 `~/Desktop/makerjobs/results/<job_slug>/` 下的 12 宫格 Contact Sheet 与 `qa_report.json`；终片 `.mp4` 保留在 Windows 本地 `local_outputs/<job_slug>/`（`.gitignore` 已屏蔽大视频防止触发 Gitee 100MB 限制）。

---

## 三、Windows 端 `maker2` 常用命令速查

```powershell
# 1. 硬件体检（验证 RTX 4060 h264_nvenc）
.\.venv\Scripts\maker2.exe doctor

# 2. 自动监听 Gitee 共享工单仓库（推荐，每 20 秒轮询，新任务自动 4060 渲染并回传 Contact Sheet）
.\.venv\Scripts\maker2.exe watch-git D:\makerjobs --poll-sec 20

# 3. 单次拉取并渲染（适合 Windows Agent 人工交接模式）
.\.venv\Scripts\maker2.exe watch-git D:\makerjobs --once

# 4. 或直接启动 HTTP 算力服（带 Web 监控页）
.\.venv\Scripts\maker2.exe serve --host 0.0.0.0 --port 8090
```
