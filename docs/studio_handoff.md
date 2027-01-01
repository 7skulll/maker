# Maker 双机制作与 Windows 接班单

本次交付是代码更新和技术自检。没有投递正式视频工单。请避免旧版 watch-git 和新版同时监听。软件包不含账号、项目音轨、成片、Blender 或虚拟环境。

## Windows 从 GitHub 更新

在 Maker 源码仓库核对 origin 为 `https://github.com/7skulll/maker.git`，确认当前为 main 且没有待保护的修改，再执行 `git pull --ff-only origin main`。不要在 Gitee 的 makerjobs 工单库执行源码更新。若本地目录有改动或分叉，请保留原目录，另建干净工作树验证。

在更新后的源码根目录使用 `.\scripts\maker2.cmd` 替代下文的 `.\maker2.cmd`，默认复用根目录的 .venv。使用已有环境时，MAKER_PYTHON 指向该环境的 python.exe。先检查 doctor，再按以下步骤执行。切换版本前等旧任务结束，避免两个监听器同时接单。

## Windows 已有 Maker2 环境

解压到独立目录，打开该目录的 PowerShell。按实际路径填写以下变量。启动器使用已有虚拟环境，但优先加载解压目录中的 Maker 代码。不会修改旧仓库。若整套源码已同步并按开发模式安装，可直接用该版本的 maker2.exe 替代下文的 maker2.cmd。

```powershell
$env:MAKER_PYTHON = 'D:\render_studio\maker\.venv\Scripts\python.exe'
$env:BLENDER_PATH = 'C:\Program Files\Blender Foundation\Blender 5.1\blender.exe'
$env:MAKER2_BLENDER_PATH = $env:BLENDER_PATH
$env:MAKER2_DATA_DIR = 'D:\render_studio\maker2_data'
$jobs = 'D:\render_studio\makerjobs'
.\maker2.cmd doctor
.\maker2.cmd blender doctor
.\maker2.cmd blender smoke
```

- 首次运行核对 preferred_h264 为 h264_nvenc、playwright_installed 为 true、硬件 WebGL 可用。检查 ffmpeg、ffprobe、Git 在 PATH，工单仓库有拉取与推送权限。用 `git -C $jobs remote -v` 确认是 guanyue-li/makerjobs。若未克隆，执行 `git clone https://gitee.com/guanyue-li/makerjobs.git $jobs`。旧项目通过独立媒体库传输时继续设置 MAKER2_MEDIA_LIBRARY。
- 预期 Windows 使用 Blender 5.1、支持 OptiX 的 NVIDIA 驱动和 RTX 4060。后台制作使用安装包内固定驱动。blender doctor 中的交互 MCP 扩展和 STDIO 服务用于手工建模，自动几何场景不要求开启交互桥。新环境可先在解压根目录运行 scripts/windows_setup_maker2.ps1 并设置 MAKER_PYTHON 为新虚拟环境的 python.exe。
- smoke 首次会打印预览文件和一条带两个摘要的 blender freeze 命令。查看三个姿态，确认橙色立方体从左向右转动，执行打印的命令，前面加 `.\maker2.cmd `。然后再运行 `.\maker2.cmd blender smoke`。检查 24 帧、h264_nvenc、motion 为 measured，播放蓝底合成 MP4 核对透明边缘。只在 Windows 运行。自检结果仅验证本机环境。
- 所有窗口必须设置同一 MAKER2_DATA_DIR，且该目录要在 Git 仓库之外。在新窗口重复设置变量。不要把项目源码目录用作工单库，也不要把 .blend、音视频或凭据提交到 Git。

## Git 常驻与确认

工单库保留旧任务时，优先指定完整工单名。下面的命令只接这一单，支持同名工单从预演切换到重新签发的终片。监听期间不要再开第二个进程。单次执行将 `--poll-sec 20` 换为 `--once`，在本机确认冻结后再跑一次。源码仓库的启动器是 `.\scripts\maker2.cmd`。

```powershell
$job = '替换为实际工单名'
.\maker2.cmd watch-git $jobs --only-job $job --poll-sec 20
```

精确筛选区分大小写，不支持通配符。指定工单且拉取失败时跳过本轮，避免渲染过期副本。省略 `--only-job` 会检查库内所有任务，包括过去未完成的任务。

`rendered_state.json` 中的 UTC 时间可用于分开统计接单 `received_at`、首批三维预览就绪 `blender_preview_at`、成功轮次引擎开始和结束 `render_started_at`、`render_finished_at`。同版反复轮询待冻结状态不会刷新前两个时间。三维预览到续跑的间隔包括审看和轮询，不算 GPU 渲染时间。无待冻结阶段时 `blender_preview_at` 为空。用 `mp4_sha256` 和 `mp4_size_bytes` 校验通过独立通道送达的有声 MP4。预演和终片分别归档。

全库监听仅在确实要处理所有任务时使用。

```powershell
.\maker2.cmd watch-git $jobs --poll-sec 20
```

也可运行 `.\maker2.cmd watch-git $jobs --once` 单次接单，此时确认后再执行一次。含 Blender 的新场景首次进入 waiting_blender。查看 `results/<job_slug>/rendered_state.json` 的 scenes 和对应图片。预览是透明前景的首、中、尾三帧，尚未合成背景。按场景逐个确认，不能批量代签。

```powershell
$job = '替换为实际工单名'
$state = Get-Content "$jobs\results\$job\rendered_state.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$state.scenes | Format-Table act,id,blend
$scene = $state.scenes[0]
Invoke-Item "$jobs\results\$job\$($scene.preview)"
# 核对本镜预览后再执行下一行。其他镜头逐个换索引、查看、确认。
.\maker2.cmd blender freeze $scene.id $scene.blend
```

不满意时在 Mac 修改场景并重新编译审片，不确认旧场景。确认只冻结当前镜头资产，不批准整片。常驻进程下一轮自动继续。确认后的重用以场景定义、帧数、原始帧率、画幅和驱动摘要为依据。场景或预览文件被改动时拒绝渲染。按错误原因修复，勿直接改 frozen.json。场景保存在 MAKER2_DATA_DIR/blender，合成 MP4 以 rendered_state.json 的 local_mp4_path 为准。成功状态下只认当前 git_artifacts 清单。Windows 回传 QA、接触表和可用的动作资料，Mac 仍须检查完整有声预演。

## HTTP 可选

在已有授权网络内运行 `.\maker2.cmd serve --host <本机局域网或Tailscale地址> --port 8090`，在两端配置同一 MAKER2_API_KEY，Mac 设置 MAKER2_URL。勿公开未认证接口。使用 Git 或 HTTP 其中一个执行同一任务。HTTP 等待冻结时 maker1 submit 返回任务号，指定 --pull-dir 可下载 blender_pending.json 和图片。Windows 可在 MAKER2_DATA_DIR/jobs/<任务号>/output 查看。仅通过 Windows 本机 CLI freeze，服务器自动续跑同一任务号。Mac 通过 maker1 status 和 maker1 pull 取回，不要重复 submit。

## Mac 生产调度

先做 direct、分镜审查和基准图核对，准备锁音的 film.json、主音轨和图片。需要已登录的 Codex CLI、Node.js、Chromium。下面命令分阶段执行。

```bash
export PYTHONPATH=.
M=.venv/bin/maker1
N=output/my_project
D="$N/director"
"$M" crew "$D" "$N/film.json" --shot auto --workers 2 --blender --plan-only
"$M" crew "$D" "$N/film.json" --shot auto --workers 2 --blender --critique
```

- 不需要三维前景时全程去掉 --blender。自动调度针对 Canvas 代码镜头。从锁音分镜选出来源、动作、邻镜。各镜动作作者和目标镜的另一位作者并行工作，摄影与可选三维作者读取动作结果后再并行，最终由编译器合并，分别调用 pilot。默认并发 2，最多 4。--plan-only 不调用模型。实际运行消耗 Codex 额度，含动作、摄影、可选三维和独立试审。发送相关分镜、字幕、风格、绘制 API 与共享绘制源码片段，请勿把密钥放进项目文件。
- 新建 crew/<摘要>/，不覆盖原片。每个作者在独立临时目录中以只读 Codex 会话返回结构化结果。动作生成 JS 函数体，使用 node --check 验语法。三维作者只能提交声明式几何参数。共享资源只读复制。只对可信项目运行生成代码。任务失败可按原命令续跑，已成功任务保留。需要返工请加入具体 --feedback，后续命令保留相同参数。创作输出在编译、浏览器和独立审查阶段仍可能被退回。
- 人工对照候选页和试审结果。选择通过试审的编号，用上一步返回的 index.html 所在目录替换 R。试审没有正式签发效力。

```bash
"$M" crew "$D" "$N/film.json" --shot auto --workers 2 --blender --expand "$R/A.json"
# B 为返回的完整 bundle，F 为返回的新 recipe
"$M" audit "$B" --director "$D"
# 查看实际抽样图和表单并逐镜填写后
"$M" audit "$B" --director "$D" --review "$B/_layer1_stills/motion_review.json"
# 同版技术与独立盲审均通过后
"$M" push-git "$B" --repo ~/Desktop/makerjobs --mode preview
"$M" pull-git "$J" --repo ~/Desktop/makerjobs
```

本地 HTML 和 Mac 试镜只展示底层。三维遮挡、阴影、字幕和接触在 Windows 合成预演复查。含 Blender 的工单保持原帧率，preview 减半画幅，非 Blender V1 保持原降帧规则。用户确认预演后，按选定编号 JSON 中的 variant 重新执行 `maker1 compose "$D" "$F" --variant "$V" --pick "$R/A.json" --final`，生成独立 cut_<版本>_final，重新 audit、复验和 final 交接。不得改触发器冒充终片。

## 已有 Blender 资产

Windows 本机通过 Blender MCP 或图形界面制作，确认相机、时间范围从 1 开始、关键帧、授权和依赖。打包外部资源并另存。用 `.\maker2.cmd blender register "D:\assets\shot.blend"` 登记可信本机文件，将输出摘要交给 Mac。在 film.json 对应镜头写 `"blender_scene":{"source_sha256":"替换为64位摘要"}`。也可以使用下述声明式定义。两者互斥，镜头需硬切。远程工单不接收 Blender Python 或任意本机路径。带外链库、未打包依赖、依赖脚本或合成器的场景需先在 Windows 本地整理、烘焙或另作素材。

```json
{"blender_scene":{"objects":[{"shape":"sphere","size":[1,1,1],"color":[0.9,0.4,0.1],"poses":[{"frame":0,"position":[-1,0,0]},{"frame":23,"position":[1,0,0]}]}]}}
```

支持 cube、sphere、cylinder、torus，Z 向上，旋转用度。示例要求该镜至少 24 帧。幕内原始第 0 帧对应 Blender 第 1 帧。前景由 Cycles OptiX 生成 RGBA PNG，转 qtrle 后覆盖 HTML，使用现有音轨和最终合成链路。尚不包含通用角色绑定、任意自然语言自动建模或完整物理正确性证明。
