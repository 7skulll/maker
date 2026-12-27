# M4 视频工单与双机验收

Mac 运行 maker1 scan-takes <director>。incoming/<task_id>/ 下的原文件只读，takes.json 按内容去重，记录 ffprobe 元数据与错误。使用 export-tasks --select 或显式 SHA-256 选择。参见 output/m4_lab/edit.json 的两幕三段示例。每个 cut 指定 shot_id、task_id、source_in_ms、duration_frames、fit（crop 或 pad）。每幕提供自包含透明 HTML 与 props。只支持 1 倍速硬切。已有导演包时复核时轴、选片和 M3 退回记录，之前检查过原件时重复提供 --assets。纯测试工单可独立输入剪辑表。编译 final 时每段需要 approved 为真。

运行 maker1 compile-video <director>，然后 maker1 audit <bundle>。Mac 不合成视频。本仓库 V2 预演默认宽高减半，保持清单帧率。旧 V1 的预演规则保持原样。Git 只传小资源，media/<sha256>.<容器> 需单独同步。Windows 默认从工单仓库根目录读取 media，也可设置 MAKER2_MEDIA_LIBRARY 指向含 media 的父目录。缺件等待，哈希错误拒渲，补齐后重新轮询。

## Windows 原工单复验步骤

将 output/m4_lab/m4_windows.zip 通过共享目录或移动硬盘复制到 Windows，解压至 D:\m4_kit。不要解压到 Git 仓库。切换到原 Windows maker 工程，在 PowerShell 中执行以下命令。以下使用最近回传的实际工单库路径，按本机克隆位置调整。脚本使用独立模块，原工程文件保持不变。

```powershell
.\.venv\Scripts\maker2.exe doctor
.\.venv\Scripts\python.exe D:\m4_kit\verify_m4_windows.py D:\render_studio\makerjobs
```

脚本核对 NVENC、Chromium、指定工单摘要和两份媒体，使用独立缓存验证三轮，预期冷启动 0/2、复跑 2/2、仅替换 B 为 A 的素材 1/2。复验只修改临时副本。按原始工单生成 960×540、30 fps、180 帧预演，检查响度 -14 ±1 LUFS，推回审片图、切点帧、字幕、QA 和 cache_probe.json。MP4 保留在 local_outputs。若现有常驻进程仍使用老版协议，请先暂停该进程。该包仅用于本工单，长期服务需部署新版代码。

Mac 使用 maker1 pull-git m4_video_preflight_v2 --repo ~/Desktop/makerjobs，检查帧 40/41、89/90、12 宫格、响度、实际缓存命中数与视频同步。未取得 Windows 回传前不得记为验收通过。

## 回传记录

2026-12-18 · Gitee 提交 `e270cae` · 工单 `m4_video_preflight_v2`。本次使用 Windows 引擎 1.2 和 4:3 编号测试色板。以下为该轮结果，后续项目遵循[制作标准](video_production_standard.md)。

- 触发器与整包摘要前缀 `2b7a3e46`，清单文件摘要前缀 `f238d7d0`。该节点的 `rendered_state.bundle_sha256` 实际存了清单哈希。使用 `cache_report.json` 中的 `job_trigger_sha256` 和 `rendered_manifest_sha256` 分别核对。
- 实际预演 1920×1080、30 fps、180 帧、6 秒，NVENC、−14.0 LUFS。12 宫格与 40/41、89/90 帧符合裁切、留边、裁切的切换预期。
- 冷启动 0/2，原样复跑 2/2，B 入点 500 → 600 ms 后 1/2，恢复 2/2。冷启动、原样复跑与恢复的输出哈希相同。
- **待补测**：原始 24 fps 素材转 30 fps，保持剪辑参数不变仅替换 B 的媒体哈希并验证 A 命中、B 重算。Mac 未收到可播放 MP4，实际听感及动态同步待审。未取得上述证据前不关闭 M4。
