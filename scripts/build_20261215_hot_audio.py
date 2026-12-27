"""Audio-First voiceover + master -14 LUFS mix builder for the two 2026-12-15 S-tier Bilibili episodes.

Episodes:
1. jepa_sadl_supply_demand_20261215 (JEPA SADL 供需几何)
2. deepseek_v41_folded_timeline_20261215 (DeepSeek-V4.1-Flash 折叠时间轴 & 异构混训)

Produces portable Render Bundles under output/<job_slug>/:
- audio/master.m4a (-14 LUFS AAC 192k)
- _audio_timeline.json (act-local and global cue timestamps compensated for fade transitions)
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from maker.maker1.minimax_tts import MiniMaxTTSClient

REPO_ROOT = Path(__file__).resolve().parent.parent
FPS = 30
TRANSITION_SEC = 0.35


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


EPISODES: dict[str, dict[str, Any]] = {
    "jepa_sadl_supply_demand_20261215": {
        "project_name": "浙大博士刷屏外网的SADL供需几何：治好JEPA隐性坍缩",
        "trace_id": "tr_bili_ai_3b1b_5hot_20261215",
        "acts": [
            {
                "act_id": "act1_collapse_miracle",
                "title": "开篇奇观：Loss归零，大脑却缩成了死点",
                "lead_in": 0.45,
                "tail_out": 0.65,
                "lines": [
                    ("看屏幕上的这团星云。猫和汽车，正在坍缩成同一个白点。", ["坍缩成同一个白点"]),
                    ("更诡异的是，右上角的误差曲线，反而漂亮地掉到了零点零零零。", ["零点零零零"]),
                    ("AI拿了满分，但它的大脑其实已经彻底变傻了。这就是JEPA世界模型最致命的死穴：表征坍缩。", ["彻底变傻", "表征坍缩"]),
                    ("就在这个月，浙大博士生Junhan Sun在外网丢出一篇论文，宣称用一条极简几何约束治好了它，甚至直接引来图灵奖得主LeCun下场围观。", ["Junhan Sun", "LeCun"]),
                    ("奇怪，前人不是早就发明了各种防坍缩绝招吗？为什么JEPA还是会在暗处悄悄死掉？", ["悄悄死掉"]),
                ],
            },
            {
                "act_id": "act2_projector_illusion",
                "title": "反直觉反转：Projector的美颜滤镜骗局",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("答案藏在一个极其隐蔽的几何幻觉里。", ["几何幻觉"]),
                    ("过去几乎所有防坍缩方法，都把正则化约束加在最末端的Projector投影头之后。", ["Projector投影头"]),
                    ("你看右边监控面板：输出端的点云繁星满天，方差拉满，指标一片绿灯。", ["繁星满天"]),
                    ("但如果我们把镜头穿透Projector，直接退回左侧真正的编码器Encoder内部——", ["Encoder内部"]),
                    ("你会看到令人脊背发凉的一幕：所有样本其实早就挤成了微米级的一团死灰噪点。", ["死灰噪点"]),
                    ("带批归一化的Projector就像一层暴力美颜滤镜，把编码器里微弱的噪声强行拉伸成假繁荣，彻底骗过了监控。", ["暴力美颜滤镜", "假繁荣"]),
                ],
            },
            {
                "act_id": "act3_sadl_geometry",
                "title": "极简破局：SADL供需单边几何撑杆",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("怎么在源头治好这种隐性坍缩？浙大团队提出的SADL，思路优雅得像一道物理公理。", ["SADL", "物理公理"]),
                    ("它定义了两条标尺：蓝色是供给，代表Encoder内部保留的样本间距；金色是需求，代表Projector输出端要求的区分度。", ["供给", "需求"]),
                    ("当蓝色供给大于等于金色需求时，SADL彻底静默，损失函数为零，绝不干扰模型自由学习。", ["彻底静默"]),
                    ("但只要供给跌破需求的那一瞬间，青色单边撑杆立刻弹出，直接把压缩的点云重新撑成饱满的三维球体。", ["单边撑杆", "三维球体"]),
                    ("没有辅助网络，零新增参数，只有一个超参。哪怕砍掉预热、拉爆学习率，训练依然稳如泰山。", ["零新增参数", "稳如泰山"]),
                ],
            },
            {
                "act_id": "act4_world_model_horizon",
                "title": "冷静收束：离彻底解决JEPA还有多远？",
                "lead_in": 0.50,
                "tail_out": 0.85,
                "lines": [
                    ("回到热搜本身，我们可以保持一点科学家的冷静。", ["保持一点冷静"]),
                    ("从稳住表征几何的SADL，到同期探索无搜索控制的INTACT，这组工作漂亮地补上了世界模型的稳定性地基。", ["INTACT", "稳定性地基"]),
                    ("不过，表征不再坍缩，只是起点。长程物理因果推演和大规模泛化，依然是通往通用世界模型的硬仗。", ["长程物理因果", "大规模泛化"]),
                    ("这也是近期最能体现数学直觉之美的AI论文之一。点赞收藏存进知识库，评论区聊聊，你觉得JEPA和LLM谁会先摸到真正的世界模型？", ["数学直觉之美", "世界模型"]),
                ],
            },
        ],
    },
    "deepseek_v41_folded_timeline_20261215": {
        "project_name": "DeepSeek-V4.1-Flash：折叠时间轴与英伟达昇腾异构混训",
        "trace_id": "tr_bili_ai_3b1b_5hot_20261215",
        "acts": [
            {
                "act_id": "act1_idle_vacuum",
                "title": "视觉奇观：70%都在发呆的时间轴被抽成真空",
                "lead_in": 0.45,
                "tail_out": 0.65,
                "lines": [
                    ("同样输出一万字，为什么DeepSeek昨晚发布的新模型，操作电脑的耗时直接腰斩？", ["耗时直接腰斩"]),
                    ("把传统AI操控电脑的时间轴拉开，你会发现一个反直觉的真相。", ["反直觉的真相"]),
                    ("模型真正思考只占一小段亮青色，剩下整整百分之七十的暗灰色，全都在干等点击和工具返回。", ["百分之七十", "干等"]),
                    ("DeepSeek-V4.1-Flash做的第一场手术，就是把这条冗长的串行时间轴，强行折叠。", ["强行折叠"]),
                    ("所有暗灰色的等待黑洞被瞬间抽成真空，原本排长队的任务块垂直叠放，端到端延迟断崖式下跌。", ["抽成真空", "断崖式下跌"]),
                ],
            },
            {
                "act_id": "act2_dag_parallel",
                "title": "核心手术一：从单线排队到DAG并发光束",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("它怎么做到一心多用，还不会把电脑点乱？秘密在于有向无环图，也就是DAG依赖调度。", ["DAG依赖调度"]),
                    ("面对一个复杂任务，模型不再傻傻地读一个文件、等一次结果，再读下一个。", ["不再傻傻地"]),
                    ("它把没有前后依赖的检索、读表和脚本检查自动归入同一层级，同帧并发发射。", ["同帧并发发射"]),
                    ("而真正依赖前置结果的写入操作，则稳稳卡在汇聚节点之后，彻底避开状态冲突。", ["避开状态冲突"]),
                    ("再加上百万级上下文和KV缓存压缩，多路返回的海量信息同时涌入，显存水位依然波澜不惊。", ["百万级上下文", "KV缓存压缩"]),
                ],
            },
            {
                "act_id": "act3_hetero_cluster",
                "title": "核心手术二：英伟达+华为昇腾异构混训破局",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("更让工程圈沸腾的是，V4.1-Flash强化了电脑操控能力，API价格却纹丝不动。底气来自算力底层的异构混训。", ["纹丝不动", "异构混训"]),
                    ("把英伟达GPU和华为昇腾芯片混在同一个集群里训练，最大的噩梦是木桶效应。", ["木桶效应"]),
                    ("算力和带宽不同步，如果平均切分数据，快卡就会撞上一堵红色的同步等待墙，白白空转。", ["同步等待墙"]),
                    ("解法很像双速传送带：按芯片真实吞吐做非对称切片，再把跨卡通信的波纹藏进计算块里错峰重叠。", ["非对称切片", "错峰重叠"]),
                    ("配合MoE稀疏路由激活，快慢两路节点严丝合缝同时冲线，直接把训练和推理成本压到了地板价。", ["同时冲线", "地板价"]),
                ],
            },
            {
                "act_id": "act4_cua_bifurcation",
                "title": "路线分岔口：高吞吐异步 vs 实时视频流",
                "lead_in": 0.50,
                "tail_out": 0.85,
                "lines": [
                    ("把视角拉高，AI操作电脑正在分化出两条截然不同的工程路线。", ["两条工程路线"]),
                    ("横轴看延迟，纵轴看单次任务成本。DeepSeek锚定的是后台低成本、高吞吐的异步批处理。", ["高吞吐异步批处理"]),
                    ("而另一边，OpenAI的Skydive主打的则是前台毫秒级实时视频流的人机共驾。", ["实时视频流"]),
                    ("未来决定Agent胜负的，不再只是单次答对率，而是每一美元能换回多少有效动作吞吐。", ["有效动作吞吐"]),
                    ("下期我们就直接拆解提速二十六倍的Skydive控制环。关注不迷路，评论区聊聊你实测V4.1的真实感受。", ["Skydive控制环"]),
                ],
            },
        ],
    },
}


def synth_episode(job_slug: str, spec: dict[str, Any], tts: MiniMaxTTSClient) -> Path:
    bundle_dir = REPO_ROOT / "output" / job_slug
    work_audio = bundle_dir / "_audio_work"
    work_audio.mkdir(parents=True, exist_ok=True)
    audio_out_dir = bundle_dir / "audio"
    audio_out_dir.mkdir(parents=True, exist_ok=True)

    acts_meta: list[dict[str, Any]] = []
    global_cues: list[dict[str, Any]] = []
    voice_events: list[tuple[Path, float]] = []

    global_cursor = 0.0

    for act_idx, act in enumerate(spec["acts"]):
        act_id = act["act_id"]
        # Compensate for xfade overlap with previous act so audio stays frame-locked
        if act_idx > 0:
            act_global_start = global_cursor - TRANSITION_SEC
        else:
            act_global_start = 0.0

        local_t = float(act["lead_in"])
        if act_idx > 0:
            # Give extra buffer during fade-in so voice enters cleanly after transition
            local_t += TRANSITION_SEC

        act_cues: list[dict[str, Any]] = []
        for line_idx, (text, highlights) in enumerate(act["lines"]):
            wav_path = work_audio / f"{act_id}_l{line_idx:02d}.wav"
            tts.synthesize(text, wav_path, speed=spec.get("voice_speed", 1.06), trim_silence=True)
            dur = probe_duration(wav_path)
            start_local = round(local_t, 3)
            end_local = round(local_t + dur, 3)

            act_cues.append(
                {
                    "text": text,
                    "highlights": highlights,
                    "start_sec": start_local,
                    "end_sec": end_local,
                }
            )
            g_start = round(act_global_start + start_local, 3)
            g_end = round(act_global_start + end_local, 3)
            global_cues.append(
                {
                    "start_sec": g_start,
                    "end_sec": g_end,
                    "text": text,
                }
            )
            voice_events.append((wav_path, g_start))
            local_t += dur + 0.34  # crisp editorial breathing pause

        act_dur_sec = local_t - 0.34 + float(act["tail_out"])
        duration_frames = int(round(act_dur_sec * FPS))
        actual_act_sec = duration_frames / float(FPS)

        acts_meta.append(
            {
                "act_id": act_id,
                "title": act["title"],
                "duration_frames": duration_frames,
                "duration_sec": round(actual_act_sec, 3),
                "global_start_sec": round(act_global_start, 3),
                "transition_in": "hard_cut" if act_idx == 0 else "fade",
                "transition_sec": 0.0 if act_idx == 0 else TRANSITION_SEC,
                "cues": act_cues,
            }
        )
        global_cursor = act_global_start + actual_act_sec

    total_video_sec = round(global_cursor, 3)

    # Mix all voiceover wavs onto a clean 48kHz stereo timeline + subtle deep-space harmonic pad (-30dB)
    # and normalize to -14.0 LUFS AAC 192k master.m4a
    master_m4a = audio_out_dir / "master.m4a"
    raw_voice_wav = work_audio / "voice_bus.wav"

    inputs: list[str] = []
    filter_parts: list[str] = []
    mix_labels: list[str] = []

    for idx, (wav_path, start_sec) in enumerate(voice_events):
        inputs.extend(["-i", str(wav_path)])
        delay_ms = max(0, int(round(start_sec * 1000)))
        filter_parts.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms},apad[v{idx}]")
        mix_labels.append(f"[v{idx}]")

    # Subtle 3B1B deep-space ambient drone (55Hz + 110Hz + 165Hz ultra-soft sine pad, fade in/out)
    pad_idx = len(voice_events)
    fade_out_start = max(0.5, total_video_sec - 2.0)
    filter_parts.append(
        f"aevalsrc=0.018*sin(2*PI*55*t)+0.012*sin(2*PI*110*t)+0.007*sin(2*PI*165*t+0.5*sin(2*PI*0.18*t))"
        f":s=48000:c=stereo:d={total_video_sec:.3f},"
        f"lowpass=f=420,afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_start:.3f}:d=1.8[pad]"
    )
    mix_labels.append("[pad]")

    n_mix = len(mix_labels)
    filter_parts.append(
        f"{''.join(mix_labels)}amix=inputs={n_mix}:duration=first:dropout_transition=0:normalize=0,"
        f"atrim=0:{total_video_sec:.3f},asetpts=PTS-STARTPTS[mixed]"
    )

    cmd_voice = [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-v",
        "error",
        *inputs,
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[mixed]",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(raw_voice_wav),
    ]
    subprocess.run(cmd_voice, check=True)

    # Two-pass or accurate single-pass loudnorm to -14.0 LUFS / -1.5 dBTP
    cmd_norm = [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(raw_voice_wav),
        "-af",
        "highpass=f=65,acompressor=threshold=-18dB:ratio=2.2:attack=8:release=120,"
        "loudnorm=I=-14.0:TP=-1.5:LRA=7.0",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(master_m4a),
    ]
    subprocess.run(cmd_norm, check=True)

    timeline = {
        "job_slug": job_slug,
        "project_name": spec["project_name"],
        "trace_id": spec["trace_id"],
        "fps": FPS,
        "total_video_sec": total_video_sec,
        "master_audio_sec": round(probe_duration(master_m4a), 3),
        "acts": acts_meta,
        "subtitles": global_cues,
    }
    timeline_path = bundle_dir / "_audio_timeline.json"
    timeline_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] {job_slug}: {len(acts_meta)} acts, {total_video_sec:.2f}s video, master={timeline['master_audio_sec']:.2f}s")
    return timeline_path


def main() -> None:
    tts = MiniMaxTTSClient()
    for slug, spec in EPISODES.items():
        synth_episode(slug, spec, tts)


if __name__ == "__main__":
    main()
