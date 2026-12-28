# Maker 双机异构媒体制作系统（`maker1` Mac 导演台 + `maker2` Windows GPU/CPU 渲染节点）

将 **AI/Agent 创意与审片**（留在 MacBook）和 **纯硬件重度像素渲染**（交给 Windows `i7-14600KF + RTX 4060`）彻底解耦：

- **固定复用底层库**：[`7skulll/libs@1cbcf7c`](https://github.com/7skulll/libs/commit/1cbcf7c384eeaad2a0baa512b6b95798192c1a2b)（内置 `detect_hw_encoders`、`h264_nvenc` / `h264_videotoolbox`、`qtrle` 无损透明层、`workers` 多进程分片并行、编码器感知/流复制拼接与并行 Contact Sheet）
- **日常制作入口**：[视频制作规则与验收标准](docs/video_production_standard.md)
- **Blender 官方 MCP 接入**：[maker2 Blender MCP](docs/blender_mcp.md)
- **可选素材渠道（Google Pro）**：[Google Flow + Gemini 接入指南](docs/google_pro_media.md)（非必需，无会员时无缝退回标准库存/图解/其他平台）
- **Agent 行为规范**：见 [AGENTS.md](AGENTS.md)（**禁止在 Mac 上直接跑全片长视频渲染**）
- **双机架构设计文档**：见 [docs/windows_render_node_plan.md](docs/windows_render_node_plan.md)

---

## 一、双系统分工

| 子系统 | 运行机器 | 核心职责 | 入口命令 |
| :--- | :--- | :--- | :--- |
| **`maker1`** | **MacBook** | 导演包、审阅、任务卡、选片、剪辑表与 HTML 创作、MiniMax `speech-2.8-hd` API 配音（带单句缓存）、Layer 1 静帧与 DOM 硬检、打包推送工单、回传复核与有声审片 | `maker1` |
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

## 三、日常制作

先读[制作标准](docs/video_production_standard.md)和[双机交接指令](AGENTS.md)。Windows 路径以实际克隆目录为准，支持 Gitee 工单或 HTTP 直连。

| 步骤 | 入口 | 产物 |
|---|---|---|
| [导演草案](docs/director_m1.md) | `maker1 direct` | 结构化请求、叙事、美术和分镜 |
| [审阅与修订](docs/director_m3.md) | `maker1 review-plan` | 可本地打开的审阅页和退回记录 |
| [任务与选片](docs/director_m2.md) | `maker1 export-tasks`、`maker1 scan-takes` | 预算、任务卡、候选和人工选择 |
| [双机制作](docs/director_m4.md) | `maker1 compile-video`、`audit`、`push-git` | V2 视频工单，原始媒体另行同步。V1 从已有工单开始审计 |
| 审片交付 | `maker2 doctor`、`watch-git`、`maker1 pull-git` | 先 preview，确认后重新编译并审计 final。视频留在 Windows |

## 四、运行测试

Mac 运行导演与协议轻量回归，涉及实际合成的全量测试放在 Windows。

```bash
.venv/bin/python -m pytest tests/test_director*.py tests/test_video_handoff.py tests/test_maker1_maker2_e2e.py::test_render_manifest_rejects_absolute_paths
```
