"""Audio-First voiceover + master -14 LUFS mix builder for the remaining 3 S-tier 2026-12-15 episodes:
1. apple_intel_cn_6gb_lora_20261215
2. openai_skydive_realtime_26x_20261215
3. wechat_wemm_omni_space_20261215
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
    "apple_intel_cn_6gb_lora_20261215": {
        "project_name": "国行苹果智能上线：6GB本地模型、内存带宽墙与动态LoRA换弹夹",
        "trace_id": "tr_bili_ai_3b1b_5hot_20261215",
        "acts": [
            {
                "act_id": "act1_ram_slit",
                "title": "开篇奇观：6.2GB进度条背后，手机内存只剩一条狭缝",
                "lead_in": 0.45,
                "tail_out": 0.65,
                "lines": [
                    ("今天，国行苹果智能终于正式推送了。点开设置，第一眼就能看到一个大约六点二GB的本地模型下载进度条。", ["六点二GB"]),
                    ("把手机的运行内存切开看：系统底层、高清相机、微信和常驻后台，早就把空间塞得满满当当。", ["塞得满满当当"]),
                    ("留给AI常驻的，其实只剩下底部一条极其狭窄的物理缝隙。", ["物理缝隙"]),
                    ("如果硬塞一个传统云端大模型，手机瞬间就会杀光后台甚至闪退。苹果怎么在这条缝隙里塞进十种AI功能？", ["瞬间杀光后台"]),
                ],
            },
            {
                "act_id": "act2_bandwidth_wall",
                "title": "物理死局：为什么iPhone 15标准版被踢出局？",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("很多人吐槽这是商业刀法，但从硬件物理看，真正的拦路虎叫内存带宽墙。", ["内存带宽墙"]),
                    ("大模型每吐出一个字，都要把几十亿个参数从内存搬进计算核心。瓶颈往往不是算力，而是搬运通道太窄。", ["搬运通道太窄"]),
                    ("六GB老机型通道本就拥挤，权重方块瞬间堵死；而八GB以上统一内存配合低比特量化，才能让参数丝滑流动。", ["低比特量化", "丝滑流动"]),
                    ("顺便说一句，刚升级完手机短暂发烫，正是因为芯片在后台疯狂构建本地语义索引和预热缓存。", ["本地语义索引"]),
                ],
            },
            {
                "act_id": "act3_lora_magazine",
                "title": "几何魔法：一底多挂的动态LoRA换弹夹",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("更优雅的巧思在于：苹果并没有给写邮件、总结通知和照片消除分别塞十个大模型。", ["十个大模型"]),
                    ("芯片里只常驻一个压缩后的三B通用底座矩阵，真正干活的，是叠在它上面的动态LoRA适配器。", ["三B通用底座", "动态LoRA"]),
                    ("在几何上，它把庞大的参数增量拆成两片极薄的低秩矩阵A和B，体积只有几十兆。", ["低秩矩阵A和B", "几十兆"]),
                    ("切换任务时，芯片就像战术换弹夹一样，毫秒级热插拔不同的彩色矩阵片，真正做到一底多挂。", ["毫秒级热插拔", "一底多挂"]),
                ],
            },
            {
                "act_id": "act4_qwen_routing",
                "title": "国行三级路由：端侧芯片与阿里千问的隐私边界",
                "lead_in": 0.50,
                "tail_out": 0.85,
                "lines": [
                    ("落实到国行版本，你发出的每一句指令都会经过一条清晰的端云路由。", ["端云路由"]),
                    ("日常改写、通知摘要和本地识图，全部留在端侧芯片内循环，数据根本不出手机。", ["数据不出手机"]),
                    ("只有遇到开放世界知识或复杂跨模态推理时，才会经由加密通道呼叫本土合作的阿里千问大模型。", ["阿里千问"]),
                    ("今天上线的首批功能只是起点，更完整的跨App智能体还在路上。你今天升级体验了吗？评论区报一下你的机型和流畅度。", ["跨App智能体"]),
                ],
            },
        ],
    },
    "openai_skydive_realtime_26x_20261215": {
        "project_name": "提速26倍！OpenAI Skydive如何用实时视频流改写AI看时间的方式",
        "trace_id": "tr_bili_ai_3b1b_5hot_20261215",
        "acts": [
            {
                "act_id": "act1_26x_split",
                "title": "分屏奇观：从看PPT点鼠标，到26倍实时直播接管",
                "lead_in": 0.45,
                "tail_out": 0.65,
                "lines": [
                    ("左边是传统AI操作电脑：截一张图、发呆三秒、点一下鼠标，像在翻卡顿的PPT。", ["卡顿的PPT"]),
                    ("右边是OpenAI刚刚登陆macOS的Skydive：操作如丝般顺滑，官方实测最高提速整整二十六倍。", ["二十六倍"]),
                    ("最反直觉的真相是，底层显卡根本没有突然快二十六倍。", ["底层显卡"]),
                    ("OpenAI真正改写的，是AI观察时间维度的几何方式。", ["时间维度"]),
                ],
            },
            {
                "act_id": "act2_strobe_ball",
                "title": "频闪灯下接飞球：为什么截图式Agent天生存在死锁？",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("想象一下，把你关进一间黑屋子，每两秒钟闪一次频闪灯，让你去接一颗高速飞球。", ["频闪灯", "接飞球"]),
                    ("等你算好上一帧的抛物线伸出手时，球在黑暗间隙里早就飞偏了，机械手只能次次扑空。", ["次次扑空"]),
                    ("传统截图式Agent正是如此：截屏编码、长文重算、输出坐标、等动画播完再重截，陷入死循环。", ["串联死锁"]),
                    ("在动态弹出的网页和桌面软件面前，这种离散采样天生就慢半拍。", ["离散采样"]),
                ],
            },
            {
                "act_id": "act3_three_streams",
                "title": "连续控制环：视频流、动作流与语音流的实时融合",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("Skydive的破局，是把离散截图彻底换成了连续的低延迟桌面视频流。", ["连续桌面视频流"]),
                    ("模型不再每步傻傻重看整张静图，而是像视频编码器一样，只紧盯画面里的增量变化。", ["增量变化"]),
                    ("屏幕上看这三条平行光轨：视觉流、动作流和全双工语音流同步奔涌。", ["三条平行光轨"]),
                    ("当AI正准备点错按钮时，你开口喊一句别点那个，语音脉冲瞬间就能把动作曲线在半空掰弯，像极了汽车L2辅助驾驶。", ["半空掰弯", "L2辅助驾驶"]),
                ],
            },
            {
                "act_id": "act4_250ms_brake",
                "title": "250毫秒物理边界：高速AI时代的人机刹车片",
                "lead_in": 0.50,
                "tail_out": 0.85,
                "lines": [
                    ("但速度一旦快过人类眼睛的二百五十毫秒反应极限，一个新的生死命题就出现了：刹车片怎么造？", ["二百五十毫秒", "刹车片"]),
                    ("Skydive给出了两道硬防线：只要你物理微动鼠标或双击ESC，硬件级中断立刻抢回控制权。", ["硬件级中断"]),
                    ("而一旦高速轨迹撞上支付、删库、发消息这类不可逆红线，状态机必须强制降速停泊，等待人类确认。", ["强制降速停泊"]),
                    ("如果AI点鼠标真的比你眨眼还快，你敢把哪类工作交给它？评论区留下你的安全红线。", ["安全红线"]),
                ],
            },
        ],
    },
    "wechat_wemm_omni_space_20261215": {
        "project_name": "微信开源WeMM-Embedding-Omni：当声音和照片在高维宇宙相撞",
        "trace_id": "tr_bili_ai_3b1b_5hot_20261215",
        "acts": [
            {
                "act_id": "act1_sound_hits_photo",
                "title": "开篇实验：一段黑屏碎裂声，如何精准撞上碎杯照片？",
                "lead_in": 0.45,
                "tail_out": 0.65,
                "lines": [
                    ("把一段全黑画面、只有玻璃碎裂声的音频丢进搜索框。", ["玻璃碎裂声"]),
                    ("在高维向量宇宙里，青色声波点沿测地线滑行，竟然一头精准撞上了一张金色碎杯照片。", ["精准撞上"]),
                    ("这就是微信视觉团队刚刚开源的全模态向量模型家族：WeMM-Embedding-Omni。", ["WeMM-Embedding-Omni"]),
                    ("声音是波形，照片是像素，文字是符号，物理形态八竿子打不着，凭什么能算几何距离？", ["几何距离"]),
                ],
            },
            {
                "act_id": "act2_modality_gap",
                "title": "反直觉真相：传统多模态AI眼里的模态鸿沟",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("过去大家以为双塔多模态模型早就打通了图文，但几何透视会揭开一个尴尬真相。", ["尴尬真相"]),
                    ("在高维球面上，所有照片向量死死抱团在北半球，而文字和声音向量则挤在南半球。", ["南北两极抱团"]),
                    ("中间裂开一道巨大的发光峡谷，学术界称之为模态鸿沟。", ["模态鸿沟"]),
                    ("甚至出现一种怪象：两张毫不相干的照片，距离反而比图文配对的真爱更近。视频里一旦带上音轨，更是被迫拆开硬拼。", ["拆开硬拼"]),
                ],
            },
            {
                "act_id": "act3_gravity_springs",
                "title": "几何手术：对比学习引力场与35B-A3B稀疏路由",
                "lead_in": 0.50,
                "tail_out": 0.65,
                "lines": [
                    ("微信团队动了三场几何手术来填平这道峡谷。", ["三场几何手术"]),
                    ("第一步，原生音视频联合编码，不再把音轨当作二等公民剥离。", ["原生音视频"]),
                    ("第二步，对比学习粒子力学：正样本之间生出青色引力弹簧拼命拉近，难负样本被金色斥力波推开，最终把南北两极熔合成平滑共享流形。", ["引力弹簧", "共享流形"]),
                    ("第三步，从零点九B稠密版扩展到三十五B激活三B的MoE稀疏路由，让动态门控兼顾高分辨率与低延迟。", ["MoE稀疏路由"]),
                ],
            },
            {
                "act_id": "act4_wechat_tri_beam",
                "title": "落地推演：当14亿人的视频、语音和商品共用一张地图",
                "lead_in": 0.50,
                "tail_out": 0.85,
                "lines": [
                    ("把这张统一向量地图放大，你会看清它在国民级生态里的真实拼图。", ["真实拼图"]),
                    ("同一套坐标系向外射出三条光路：跨模态全局搜索、视频号原生音画理解，以及配合WeMM-Ecom的电商同款核验。", ["三条光路", "WeMM-Ecom"]),
                    ("普通开发者也能直接用零点九B小模型在消费级显卡跑起本地检索，而云端则由三十五B大模型托底。", ["消费级显卡"]),
                    ("统一向量空间是通往世界模型的基石，还是仍有信息压缩边界？点赞收藏进合集，评论区聊聊你最想看哪个AI黑盒拆解。", ["AI黑盒拆解"]),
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
        act_global_start = (global_cursor - TRANSITION_SEC) if act_idx > 0 else 0.0
        local_t = float(act["lead_in"]) + (TRANSITION_SEC if act_idx > 0 else 0.0)

        act_cues: list[dict[str, Any]] = []
        for line_idx, (text, highlights) in enumerate(act["lines"]):
            wav_path = work_audio / f"{act_id}_l{line_idx:02d}.wav"
            tts.synthesize(text, wav_path, speed=1.06, trim_silence=True)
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
            global_cues.append({"start_sec": g_start, "end_sec": g_end, "text": text})
            voice_events.append((wav_path, g_start))
            local_t += dur + 0.34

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

    subprocess.run(
        [
            "ffmpeg", "-y", "-nostdin", "-v", "error",
            *inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", "[mixed]",
            "-ar", "48000", "-ac", "2",
            str(raw_voice_wav),
        ],
        check=True,
    )

    subprocess.run(
        [
            "ffmpeg", "-y", "-nostdin", "-v", "error",
            "-i", str(raw_voice_wav),
            "-af",
            "highpass=f=65,acompressor=threshold=-18dB:ratio=2.2:attack=8:release=120,"
            "loudnorm=I=-14.0:TP=-1.5:LRA=7.0",
            "-ar", "48000", "-ac", "2",
            "-c:a", "aac", "-b:a", "192k",
            str(master_m4a),
        ],
        check=True,
    )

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
