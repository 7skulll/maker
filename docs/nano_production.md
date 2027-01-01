# 从候选镜头到编码后复查

制作方法参考 NVIDIA [Nano Code2Video](https://github.com/NVlabs/nanolize/tree/main/nano-code2video) 的 [分工和镜头比较](https://github.com/NVlabs/nanolize/blob/main/nano-code2video/harness/README.md)、[运动检查](https://github.com/NVlabs/nanolize/blob/main/nano-code2video/harness/docs/TIME.md) 和 [数据验证](https://github.com/NVlabs/nanolize/blob/main/nano-code2video/harness/docs/PROOF.md)。Maker 采用现有离线 SDK、锁音分镜和单机渲染节点，自行实现以下功能。无需安装 NVIDIA 软件、Slurm 或另一个播放器。

## 1. 先解决画面里最难说明的关系

锁音导演包中的 `audition_plan.json` 给出风险镜头、来源到邻镜的连续段、人员任务和备选脚本路径。与 `shot_work.json`、`motion_plan.json` 和同版参考图一起使用。独立脚本可分发给不同作者，工具不会自行开启制作会话。默认只在核心机制难懂、两个构思难以取舍或相同位置反复退回时做双方案。简单镜头沿用 compose 和 pilot。

以照片检索为例。先让两种构思沿用原照、原文、时长和切点。主方案让照片随胶片走向挡板，备选让缩图探针逐行查验并退回。在去字图上寻找观众能追踪的物件，核对文字缺席和事实否认有没有被混淆。最后才讨论景别、遮挡和材质。不要只换配色。共用的绘制和数据放在 common 文件，变动限制在相关镜头。

## 2. 试做、对比、选择

复制初始 film.example.json 后，将分工计划的 variants 合并到 film.json。已有项目可以直接声明。下例中的 close 只改摄影，alt 更换动作脚本。contact 是相机变换后的屏幕归一化区域，前两项为中心，第三项为边长占画面短边比例。

```json
{
  "variants": {
    "alt": {"SH09":{"script":"SH09_alt.js","contact":[0.44,0.52,0.32]}},
    "close": {"SH09":{"camera":[[0,540,960,1],[0.6,490,930,1.2],[1,540,960,1]]}}
  }
}
```

在仓库根目录执行，项目名和镜号按实际替换。

```bash
export PYTHONPATH=.
M=.venv/bin/maker1
N=output/my_project
D="$N/director"
"$M" audition "$D" "$N/film.json" --shot SH09 --variants main,alt
```

每次比较 2–6 个候选。省略 --variants 则包含 main 和全部已声明版本。命令调用 compose 和 pilot，输出 auditions 下的匿名对照页。按同一个镜号横向看原图、去字、接触点和跨镜四帧。编号对应的 JSON 含机位名、试镜输入指纹、抽样耗时及可选试审结果。identical_samples 只反映抽样图是否与前一候选之一完全一致。

正式制作需带 --critique 试审，会为各未试审候选调用独立会话并消耗额度。试审结果分开记录，不自动选优。按观察明确选用，沿用用户锁定项，重要取舍和退回理由记入项目记录。以下假设此次 B 对应 alt。

```bash
"$M" audition "$D" "$N/film.json" --shot SH09 --variants main,alt --critique
# R 指向该次返回的 index.html 所在目录
"$M" compose "$D" "$N/film.json" --variant alt --pick "$R/B.json"
B="$N/cut_alt/bundle"
"$M" audit "$B" --director "$D"
```

--pick 会在临时目录重建该段，拒绝版本名或镜头内容变化。未入选的其余脚本可以在试镜后补齐。比较记录不授予交付资格。完整片按原流程逐镜验图、填表、audit --review、独立审片和有声复核，交接前全量复查。候选图相同、未审、超时都不代表动作通过。

## 3. 用秒或原始帧编排动作

新编译的场景统一映射渲染帧率到导演原始帧率。30 fps 的第 28 帧在 15 fps 预演中通过第 14 帧访问。各幕独立取整，短促动作仍可能因降帧漏采。旧工单需重新编译、验收。

compose 自动安装 mechanics.js。手写工单用 init-motion 后相对引用 vendor/mechanics.js。可调用 MakerMechanics，或者在镜头脚本中使用 api.mechanics。以下是接触、回弹与承重台响应共用同一个时间基准的示例，单位按设计像素和秒换算，属于示意。

```js
const {W,H,seconds,mechanics,box}=api;
const falling=mechanics.drop(seconds, H*.32, H*1.6, .36);
const t=seconds-falling.hit;
const compression= t<0 ? 0 : 10*(mechanics.spring(t,5,.6)-mechanics.spring(t-.08,5,.6));
box(W*.32,H*.62+compression,W*.36,14,'#597587');
box(W*.5-22,H*.30+falling.y-44+compression,44,44,'#de8030',6);
```

drop 以静止为初态，向下为正，按恒定重力和恢复系数解析计算落点与碰撞。spring 是阻尼系统单位阶跃响应。api.localFrame 为幕内原始帧。api.project(x,y) 在当前变换下返回归一化屏幕坐标。mechanics.path(points,localFrame) 对帧数据做分段线性插值。避免将已投影屏幕点再次套入移动相机。

## 4. Windows 从实际视频找返工位置

maker2 在渲染后扫描有 actions.json 的硬切工单，Git 和 HTTP 随 qa_report.json 带回 motion_scan。有可见峰值时另带 motion_peaks.jpg，最多显示 48 组。pull-git 通过 motion_feedback 列出待观察事件和轨迹异常。核对工单摘要、动作表、清单、峰值图和可用的终片哈希，stale 或 unavailable 需追查。ready 仍仅表示渲染任务状态。

在 Windows 可对已有同版视频单独分析，先按 AGENTS.md 做 doctor。输出目录需为新目录。命令不启动渲染，不修改原报告。离线分析需自行核对视频 SHA-256 和工单版本。

```powershell
.\.venv\Scripts\maker2.exe motion-scan $Bundle $Video $NewOutput
```

长边缩至 320 像素的灰度图逐帧流式解码，排除幕间和 V2 素材切点跳变。在 contact 内统计亮度差至少 16 的像素占比，无 contact 时用全画面。同幕多动作按计划中帧之间的中点划窗。planned、peak 和 window 都使用输出视频的全局帧。低于 0.3% 标 low_change，峰值偏离超过 0.2 秒且超过 2 帧标 offset。建议看峰值前后及计划位置，字幕、摄影机、曝光都可能造成变化。缺动作表、重叠转场标 skipped，分析失败标 unavailable。测量不代替已有技术检查、独立审片和有声判断。

## 5. 可选的屏幕轨迹核对

仅适合背景简单、单个高反差目标的镜头。在 film.json 对应镜头声明 trajectory。手写工单放在 act.props。每个点给出幕内原始帧和预期画面中心比例。

```json
{"trajectory":{"points":[[0,0.2,0.4],[15,0.5,0.6],[29,0.8,0.4]],"polarity":"light","threshold":200,"tolerance":0.04}}
```

以独立计算或分镜设计的屏幕位置为预期。实际视频按亮度阈值取外接框中心，dark 可定位深色目标。误差为归一化横纵坐标的欧氏距离。超差记 deviation，无目标记 missing，外接框超过画面一半记 ambiguous，多个原始采样映射到同一帧记 aliased。字幕、高光和其他同色物体会干扰结果。这里只核对位置，无法验证物体身份、受力模型或科学结论。

## 6. 多 Agent 自动调度

锁音后可使用 maker1 crew 生成两组候选、调用试审和按所选版本扩片。自动调度与原有手工分工均可用。Windows 的 Blender 预审、冻结、透明合成和回传详见 [双机制作与 Windows 接班单](studio_handoff.md)。
