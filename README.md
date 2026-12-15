# Maker 双机异构媒体制作系统（`maker1` Mac 导演台 + `maker2` Windows GPU/CPU 渲染节点）

将 **AI/Agent 创意与审片**（留在 MacBook）和 **纯硬件重度像素渲染**（交给 Windows `i7-14600KF + RTX 4060`）彻底解耦：

- **固定复用底层库**：[`7skulll/libs@1cbcf7c`](https://github.com/7skulll/libs/commit/1cbcf7c384eeaad2a0baa512b6b95798192c1a2b)（内置 `detect_hw_encoders`、`h264_nvenc` / `h264_videotoolbox`、`qtrle` 无损透明层、`workers` 多进程分片并行、编码器感知/流复制拼接与并行 Contact Sheet）
- **Agent 行为规范**：见 [AGENTS.md](AGENTS.md)（**禁止在 Mac 上直接跑全片长视频渲染**）
- **双机架构设计文档**：见 [docs/windows_render_node_plan.md](docs/windows_render_node_plan.md)

---

## 一、双系统分工

| 子系统 | 运行机器 | 核心职责 | 入口命令 |
| :--- | :--- | :--- | :--- |
| **`maker1`** | **MacBook** | 脚本/HTML 创作、MiniMax `speech-2.8-hd` 配音（带单句缓存，兜底 `edge-tts`）、Layer 1 静帧与 DOM 硬检、打包推送工单、拉回 Contact Sheet 终审 | `maker1` |
| **`maker2`** | **Windows (14600KF + 4060)** | 纯硬件算力执行：多核分片截帧 + `qtrle` 无损透明 + 4060 `h264_nvenc` 叠合/转场/调色颗粒封装 + 分幕缓存 + 12 宫格 Contact Sheet 与 QA | `maker2` |

---

## 二、快速安装

### MacBook 端（`maker1`）

```bash
uv venv .venv --python 3.13
uv pip install --python .venv/bin/python -e ".[dev]"
git clone https://gitee.com/guanyue-li/makerjobs.git ~/Desktop/makerjobs
```

### Windows 端（`maker2`，i7-14600KF + RTX 4060）

*(前提：已安装 `Git`、`Python 3.12`、`Gyan.FFmpeg`)*

```powershell
git clone https://github.com/7skulll/maker.git
cd maker
.\scripts\windows_setup_maker2.ps1
git clone https://gitee.com/guanyue-li/makerjobs.git D:\makerjobs
```

---

## 三、日常双机协作（推荐 Gitee 共享工单总线）

### 1. Mac 端（`maker1`）：审完 Layer 1 静帧 → 一键推给 Windows

```bash
# Layer 1 极速 DOM 硬检 + 关键帧静帧（<15 秒）
.venv/bin/maker1 audit <bundle_dir>

# 推送工单包到 Gitee（https://gitee.com/guanyue-li/makerjobs）
.venv/bin/maker1 push-git <bundle_dir> --repo ~/Desktop/makerjobs --mode final

# 几分钟后拉回 12 宫格 Contact Sheet 与 QA 报告审片
.venv/bin/maker1 pull-git <job_slug> --repo ~/Desktop/makerjobs
```

### 2. Windows 端（`maker2`）：自动监听渲染（14600KF + 4060）

```powershell
# 模式 A：常驻自动轮询 Gitee 新工单（每 20 秒检查一次，渲完自动回传 Contact Sheet + QA）
.\.venv\Scripts\maker2.exe watch-git D:\makerjobs --poll-sec 20

# 模式 B：单次执行（适合 Windows Agent 人工交接）
.\.venv\Scripts\maker2.exe watch-git D:\makerjobs --once

# 模式 C：启动局域网/Tailscale HTTP 算力服（带实时 Web 监控仪表盘）
.\.venv\Scripts\maker2.exe serve --host 0.0.0.0 --port 8090
```

> 终片 `.mp4` 保存在 Windows 本地 `D:\makerjobs\local_outputs\<job_slug>\`（已被 `.gitignore` 屏蔽，不污染 Git 历史也不触发 100MB 单文件限制）。

---

## 四、运行测试

```bash
.venv/bin/pytest -v
```
