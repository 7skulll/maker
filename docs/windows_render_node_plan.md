# 双机异构算力与 Windows 渲染节点方案（MacBook + i7-14600KF / RTX 4060）

> **目标**：在不妥协任何画质（甚至优于单机 V3）的前提下，将单期 3 分钟 1080p 混合媒介视频的渲染耗时从 MacBook 的 **35–40 分钟** 压降至 **2–5 分钟**，实现人机流水线重叠与硬件资源利用最大化。  
> **底层前置已完成**：`7skulll/libs` 已升级并推送至 `main`（commit `1cbcf7c`），内置 GPU 硬件编码自动探测（NVENC / VideoToolbox / QSV / VAAPI）、无损透明中间层（`qtrle` / `ffv1`）、多进程分片并行渲染（`workers`）、编码器感知/流复制无损拼接与并行 Contact Sheet。

---

## 一、两台电脑的精准定位与任务路由

### 1. 角色分工

- **MacBook（Control & Creative Plane｜总控大脑 + 创意导演台）**
  - **定位**：便携交互、选题与脚本编写、HTML 动效创作、Layer 1 极速静帧审片（高色准视网膜屏）、最终成片审片与发布。
  - **硬原则**：不跑超过 30 秒的重度像素渲染，永远保持静音不卡顿，不让 GB 级中间视频塞满轻薄本硬盘。
- **Windows 台式机：i7-14600KF + RTX 4060（Compute & Render Plane｜私有异构算力工场）**
  - **定位**：常驻无人值守 GPU/CPU 算力服务器，彻底吃掉所有高并发 CPU 截帧、无损透明叠合、NVENC 硬件压片与海量缓存 I/O。
  - **硬原则**：只安装轻量的 **`libs` + Playwright + FFmpeg(Full)**（以及后续极简 `render-node` 服务端），**不需要完整移植 `maker`**（Web/SQLite/资产管理留在 Mac）。

### 2. 全链路任务路由表（含外部 API 黄金分工）

| 生产环节 | 执行位置 | 使用资源 | 选型依据 |
| :--- | :--- | :--- | :--- |
| 1. 选题、去 AI 味写稿、分镜规划（`draft`） | **MacBook** | Mac + 云端 LLM | 随时随地零延迟交互 |
| 2. 拟真配音 + 字/词级时间戳 | **商用 API**（Mac 调） | **MiniMax `speech-2.8-hd`**（兜底 `edge-tts`） | 单期 3 分钟仅 ~¥0.56，中英混读极自然，带单句哈希缓存，零 4060 显存负担 |
| 3. 电影底板生成（4 张/期） | 外部生图 API 或 Windows | 外部生图 / 4060 CUDA | 按审美需求选用，音乐使用极简低频铺底或本地复用库 |
| 4. HTML 动效编写 + Layer 1 静帧/DOM 硬检 | **MacBook** | Mac 本机（~10 秒） | 极速本地反馈闭环，0 缺陷后再提交终渲 |
| 5. HTML 逐帧渲染（5000+ 帧） | **Windows 台式机** | **i7-14600KF 20 线程**（4–6 并发 Chromium） | 确定性 `seekFrame` 分片并发，速度 4–5× |
| 6. 底板推拉、透明叠合、转场、调色颗粒封装 | **Windows 台式机** | **RTX 4060 第 8 代 NVENC** | 1080p 编码 300+ fps，独立硬件电路不占 CUDA 显存 |
| 7. 终审（12 宫格 Contact Sheet）与 B 站发布 | **MacBook** | Mac 视网膜屏 | 先拉 1MB Contact Sheet 秒审，确认无误再拉终片 |

```mermaid
flowchart LR
    subgraph Mac["MacBook（总控导演台）"]
        A["draft 写稿 + MiniMax Speech 2.8 配音"] --> B["maker 写 HTML + Layer 1 静帧/DOM 硬检"]
        B --> C["打包 20MB 渲染工单包 render_bundle"]
        F["拉回 1MB Contact Sheet 审片 + 1080p 终片发布"]
    end

    subgraph Win["Windows 算力工场（i7-14600KF + RTX 4060）"]
        D["render_lane: 4-6 进程 Chromium 分片 + 无损 Alpha + 4060 NVENC"]
        E["分幕哈希缓存 + apply_color_grade + 12宫格 Contact Sheet + QA"]
        D --> E
    end

    C -- "Tailscale 加密内网（局域网直连 / 跨网隧道）" --> D
    E -- "自动回传 / 按需拉取" --> F
```

---

## 二、两条并行落地方案（共享 90% 底层基建）

两套方案共用同一套 Windows 基础环境、同一份最新版 `libs` 以及同一份 `render_manifest.json` 工单协议，可无缝过渡：

| 方案 | 协作方式 | 核心优势 | 适用阶段 |
| :--- | :--- | :--- | :--- |
| **方案 A（推荐终态）：Tailscale + `render-node` 专用算力服** | Windows 常驻极简 FastAPI 算力服（SQLite 队列 + Web 监控页）；Mac 过完 Layer 1 后一键 `POST` 工单包，支持 Mac 合盖出门 | 全自动无人值守、支持多任务排队、在家/出门全通用、未来可插拔挂载 `gpu_lane`（Whisper/Flux） | 日常高频量产主力 |
| **方案 B（零等待过渡）：Windows 独立 Agent + 人工交接** | Mac 导出自包含 `handoff_<选题>.zip`（内含 `HANDOFF.md` + `render_manifest.json` + 相对路径素材）；传到 Windows 后由 Windows Agent 调本机 `libs` 跑完终渲 | 零服务端部署、异常时 Windows Agent 可现场看日志自愈修复 | Windows 刚装完环境即可立刻开跑 |

---

## 三、核心性能优化策略（画质零妥协，耗时压至 2–5 分钟）

1. **硬件编码高画质参数（`libs.media_kit.build_video_encode_args`）**
   - 传 `encoder="auto"` 在 RTX 4060 上自动解析为 `h264_nvenc`（`-preset p5..p7 -rc vbr -cq 19 -b:v 0 -pix_fmt yuv420p` 并锁死 `bt709`），画质对标 `libx264 crf 19`，编码速度提升 **10×+**。
2. **多进程分片并行（`workers=4..6`）**
   - `render_html_frames(..., workers=4, encoder="auto")` 自动把 `[start_frame, end_frame)` 切分给多个独立 Chromium 进程并发截帧，最后 FFmpeg `-c copy` 零重编无损拼合，逐像素 100% 一致。
3. **单遍直出 + 极速无损透明层**
   - **常规静图底板幕（推荐优先）**：将电影底板 PNG 直接作为 HTML 底层 `<img>` 用 `eval_camera` 做平滑推拉，和顶层动效在 Chromium 内**一次成型直出 NVENC MP4**，直接省掉底板编码、透明中间文件与二次叠合三道重工序（耗时压至 **2–3 分钟**且更锐利）。
   - **确需透明叠合的实拍/多轨幕**：使用 `render_html_frames(..., transparent=True, alpha_codec="qtrle")`（QuickTime RLE 数学无损 Alpha，比 `libvpx-vp9` 快 4–5 倍且画质无损），叠合后自动清理临时文件。
4. **两档渲染模式 + 分幕哈希缓存**
   - `preview` 档：`960×540 / 15fps / workers=6 / nvenc p1`，**20 秒内**出完整带配音动态样片审节奏；
   - `final` 档：`1920×1080 / 30fps / workers=6 / nvenc p7 cq19`；
   - 按 `sha256(act_html + plate_hash + 渲染参数)` 缓存每幕成品视频，**终审只改一幕时其余幕 0 秒命中缓存，30 秒重出新版终片**。
5. **跨平台像素级字体一致**
   - 将免费商用字体（**HarmonyOS Sans SC** 或 **Noto Sans SC** Regular/Bold）放进 `shared_assets/fonts/` 或随工单包 `fonts/` 携带，HTML 内 `@font-face` 本地加载，彻底杜绝 Mac 苹方 ↔ Windows 微软雅黑换行偏移。

---

## 四、标准工单包规范（`render_bundle/`）

所有路径**必须使用相对路径**（严禁出现 `/Users/macbook` 或 `C:\` 绝对路径），同时兼容 `render-node` 自动消费与 Windows Agent 人工交接：

```text
render_bundle_<job_id>/
├── HANDOFF.md               # 给人工/Windows Agent 的一页验收说明
├── render_manifest.json     # 机器可读调度清单（画幅/帧率/各幕类型/转场/调色/encoder）
├── scenes/
│   ├── act1.html
│   └── ...
├── plates/
│   ├── plate_01_lab_surface.png
│   └── ...
├── audio/
│   └── master_14lufs.m4a
└── fonts/                   # 可选：随包自带字体（或引用 Windows shared_assets）
```

---

## 五、Windows 端（14600KF + 4060）一次性装机操作手册

> 全程请使用 **管理员身份打开 PowerShell** 执行，预计 5–8 分钟完成。

### 第 1 步：一键安装 4 个基础工具

```powershell
winget install -e --id Tailscale.Tailscale
winget install -e --id Git.Git
winget install -e --id Python.Python.3.12
winget install -e --id Gyan.FFmpeg
```

> **重要**：全部安装完成后，**关闭并重新打开一个新的管理员 PowerShell 窗口**，确保 `git`、`python`、`ffmpeg` 进入 `PATH`。

### 第 2 步：配置 Tailscale 虚拟内网 + OpenSSH + 防休眠

1. **Tailscale（在家走局域网直连，出门自动跨网加密隧道）**：
   - 打开右下角托盘 Tailscale → 使用与 MacBook **相同的账号**登录；
   - 右键托盘图标 → **Preferences** → 勾选 **Run unattended（无人值守运行）**（确保重启停在锁屏界面也能自动上线）；
   - 打开管理后台 [https://login.tailscale.com/admin/machines](https://login.tailscale.com/admin/machines)，找到这台 Windows，点右侧 `...` → **Disable key expiry（禁用密钥过期）**，并记下它的 `100.x.y.z` IP（可顺手改名为 `win-4060`）。
2. **开启系统自带 OpenSSH Server + 插电永不睡眠**：
   ```powershell
   Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
   Start-Service sshd
   Set-Service -Name sshd -StartupType Automatic
   powercfg /change standby-timeout-ac 0
   ```
   *(可选：若不想 24 小时开机，可配智能插座 + 主板 BIOS 开启 `Restore AC Power Loss = Power On`，需要渲染时手机通电 30 秒上线，渲完远程关机。)*

### 第 3 步：拉取最新版 `libs` 并安装运行环境

（以 `D:\render_studio` 为例，若无 D 盘可改为 `C:\render_studio`）

```powershell
mkdir D:\render_studio
cd D:\render_studio
git clone https://github.com/7skulll/libs.git

py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e "D:\render_studio\libs[image,motion]" pytest
playwright install chromium
```

### 第 4 步：终极真机验收（RTX 4060 NVENC + 无损 Alpha + 分片并行）

仍在激活 `.venv` 的 PowerShell 中运行：

```powershell
python -c "from libs.media_kit import detect_hw_encoders; print(detect_hw_encoders(refresh=True))"
pytest D:\render_studio\libs\tests\test_hw_gpu_render.py -v
```

**验收通过标志**：
- 第一条命令输出包含：`'preferred_h264': 'h264_nvenc', 'preferred_backend': 'nvenc', 'has_gpu': True`；
- 第二条命令 **3 个测试用例全部 `PASSED`**。

---

## 六、后续推进路线图

1. **阶段 1（当前）**：完成上述 Windows 4 步环境搭建与 `test_hw_gpu_render.py` 真机验收；在 Mac 终端执行 `tailscale ping win-4060` 确认内网互通。
2. **阶段 2（免密直连 + `render-node` V1）**：
   - 配置 Mac → Windows SSH 公钥免密登录（`ssh win-4060`）；
   - 搭建 Windows 轻量 `render-node`（FastAPI + SQLite 队列 + Web 监控页 + `render_lane` 执行器 + 分幕缓存 + Windows 开机自启）；
   - 配套 Mac 端一键提交与拉片脚本（同时支持生成 `handoff.zip` 走 Windows Agent 人工交接）。
3. **阶段 3（声画闭环升级）**：
   - 在 `maker` 中接入 **MiniMax `speech-2.8-hd`**（带单句哈希缓存与固定频道 `voice_id`），彻底消除配音 AI 味；
   - 拿 V3 完整项目做端到端真机压测，验证 **20 秒动态预演 + 2–5 分钟 1080p 终片** 达标。
4. **阶段 4（按需扩展 `gpu_lane`）**：在 `render-node` 中按插件按需挂载 4060 本地 Whisper 词级对齐或 Flux 电影底板生成，实现双车道并发满载。
