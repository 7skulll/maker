"""Rebuild the two documentary cuts using the original Audio-First mixer and maker1."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from build_20261215_hot_audio import REPO_ROOT, synth_episode
from libs.media_kit import AudioTrack, mix_audio_tracks, normalize_audio_loudness, synthesize_pulse_wav
from maker.maker1.minimax_tts import MiniMaxTTSClient
from maker.protocol.render_bundle import RenderManifest

HERE = Path(__file__).resolve().parent
ACT_ASSETS = {
    "collapse": ("cat.jpg", "car.jpg"),
    "results": ("results.svg",),
    "hardware": ("rack.jpg",),
    "evidence": ("pareto.png",),
}
# Offsets from individual narration cues. Match the changes of state on screen.
ACCENTS = {
    "collapse": ((0, 2.6, "cut"), (0, 5.0, "impact")),
    "projector": ((1, 0.6, "cut"),),
    "supply": ((1, 1.9, "impact"),),
    "results": ((0, 3.8, "cut"),),
    "queue": ((0, 0.08, "cut"), (1, 0.8, "cut"), (1, 3.0, "impact")),
    "dependency": ((1, 4.7, "impact"),),
    "hardware": ((1, 2.1, "cut"),),
    "evidence": ((1, 3.7, "cut"),),
}
DATA = {
    "jepa": {
        "slug": "jepa_sadl_supply_demand_20261215_v3",
        "title": "一只猫和一辆车，为什么会变成同一个点？",
        "acts": [
            ("collapse", "表征坍缩", [
                "一只猫。一辆车。你一眼就能分开，可模型偏偏把它们挤成了同一个点。",
                "这里的每一个点，都代表模型眼里的一张图。两团点一旦挤在一起，区别就没了。",
                "这叫表征坍缩。浙大的孙俊涵和合作者在论文里追问，为什么只看输出，有时看不出模型出了问题？",
            ]),
            ("projector", "只看输出会漏掉什么", [
                "先看投影头的输出。点分得挺开，乍一看，每张图都留下了自己的位置。",
                "现在往前退一步，回到编码器。原来在这里，不同样本的表示已经挤成了一小团。",
                "论文分析了带批归一化的投影头。它会扣掉样本共享的那部分信息，输出看起来分得开，未必能反映编码器的状态。",
            ]),
            ("supply", "SADL 的单边约束", [
                "作者把编码器里样本之间的差异叫作供给，把输出希望保留的区分度叫作需求。",
                "供给够用时，额外的惩罚是零。供给跌破需求时，差多少，就针对缺口加一项约束。",
                "这就是 SADL。它把约束加到编码器，用原来的模型结构，也没有增加可训练参数。",
            ]),
            ("results", "论文验证了什么", [
                "在作者报告的一组四任务实验里，十个随机种子中，原方案有五次坍缩，加上 SADL 后是零次。",
                "论文还测试了早期的控制表现。图里并排的是不同正则化方法加上 SADL 前后的成功率。",
                "所以这项工作的回答很具体。训练表征时，除了看输出是否分得开，还要回到编码器，看看输入之间的差异还剩多少。",
            ]),
        ],
        "assets": {
            "cat.jpg": ("Domestic_Cat.jpg", "Halved sandwich · Public domain"),
            "car.jpg": ("1991_Toyota_Corolla_E100_sedan_white_front.jpg", "Throwawayacc222 · CC0"),
            "results.svg": ("https://raw.githubusercontent.com/zju3dv/SADL/main/assets/sadl-epoch1-regularizers.svg", "Sun et al. / zju3dv/SADL · 官方项目图"),
        },
        "sources": [
            "SADL 论文与实验范围：https://arxiv.org/abs/2611.21596",
            "官方代码、原图及结果说明：https://github.com/zju3dv/SADL",
        ],
        "license": "https://raw.githubusercontent.com/zju3dv/SADL/main/LICENSE",
    },
    "deepseek": {
        "slug": "deepseek_v41_folded_timeline_20261215_v3",
        "title": "DeepSeek 让工具少排几次队",
        "acts": [
            ("queue", "从排队到并行", [
                "查一个问题，AI可能得先读文件、查资料，再跑个测试。三件事如果挨个排队，每一步都要单独等。",
                "如果这三件事互不依赖，就可以一起发出去。等最慢的那一路返回，模型再写结论。",
                "这就是 DeepSeek 十二月更新公开强调的改进。总输出长度接近，靠并行调用工具，减少了往返和等待。",
            ]),
            ("dependency", "三路并发，一道汇合", [
                "用这个任务做个示意。读文件、查资料、跑检查，三路同时出发，各自把结果送回来。",
                "但写报告必须等结果齐。哪一路没回来，写报告就留在门外。",
                "把先后关系画成图，就能看清哪里可以并发，哪里必须等待。真正省下的是独立任务之间的排队时间。",
            ]),
            ("hardware", "工具时延和训练算力", [
                "这些等待发生在模型使用工具的时候。官方还确认了英伟达与昇腾九五零的联合训练。训练集群里，也有一道相似的等待题。",
                "想象两种速度不同的加速卡同时做工。各分一半，先做完的卡得等另一边到齐。",
                "如果负载能按实际吞吐分配，快卡多拿一点，慢卡少拿一点，两边就有机会更接近同时完成。这是通用示意。",
            ]),
            ("evidence", "实测图该怎么读", [
                "回到公开数据。官方这张图把任务得分和实际用时放在一起。靠左代表更快，靠上代表得分更高。",
                "模型卡还给了终端任务的分数。旧版三十九点二，新版六十一点一。这两项都是在 Claude Code 框架下测的。",
                "复测自己的任务，可以同时记下总用时和成功率。任务要是一直串着等，再快的并发调度也没多少发挥空间。",
            ]),
        ],
        "assets": {
            "rack.jpg": ("Front_of_server_racks_at_NERSC.jpg", "Derrick Coetzee · CC0 · NERSC 机房示意"),
            "pareto.png": ("https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214/resolve/main/assets/dsv41_pareto.png", "DeepSeek 官方模型卡 · 原图"),
        },
        "sources": [
            "1214 模型卡、并行工具调用、Pareto 图及 Terminal-Bench 4.1 口径：https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214",
            "联合训练硬件来源：https://api-docs.deepseek.com/updates/",
            "终端与训练负载画面为机制演示。机房为 NERSC 摄影素材。",
        ],
        "license": "https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214/raw/main/LICENSE",
    },
}


def fetch_assets(root: Path, data: dict) -> None:
    assets = root / "plates"
    assets.mkdir(parents=True, exist_ok=True)
    credits = list(data["sources"])
    for name, (origin, credit) in data["assets"].items():
        if origin.startswith("https://"):
            url = source = origin
        else:
            digest = hashlib.md5(origin.encode(), usedforsecurity=False).hexdigest()
            url = f"https://upload.wikimedia.org/wikipedia/commons/{digest[0]}/{digest[:2]}/{quote(origin)}"
            source = f"https://commons.wikimedia.org/wiki/File:{quote(origin)}"
        path = assets / name
        if not path.exists():
            request = Request(url, headers={"User-Agent": "Maker editorial assets/1.0"})
            with urlopen(request, timeout=25) as response:
                path.write_bytes(response.read())
        credits.append(f"{name} | {credit} | {source}")
    license_file = root / "SOURCE_LICENSE.txt"
    if not license_file.exists():
        with urlopen(Request(data["license"], headers={"User-Agent": "Maker editorial assets/1.0"}), timeout=25) as response:
            license_file.write_bytes(response.read())
    (root / "SOURCES.md").write_text("# 素材与数据来源\n\n" + "\n\n".join(credits) + "\n", encoding="utf-8")


def mix_editorial_accents(root: Path, timeline: dict) -> None:
    work = root / "_audio_work"
    presets = {"cut": (720, 0.076, 0.075), "impact": (115, 0.24, 0.13)}
    for name, (frequency, length, amplitude) in presets.items():
        synthesize_pulse_wav(work / f"{name}.wav", duration_sec=length + 0.03,
                             first_beat_sec=0, pulse_freq_hz=frequency,
                             pulse_duration_sec=length, pulse_amp=amplitude)
    tracks = [AudioTrack(work / "voice_bus.wav")]
    for act in timeline["acts"]:
        for cue, offset, name in ACCENTS[act["act_id"]]:
            start = act["global_start_sec"] + act["cues"][cue]["start_sec"] + offset
            tracks.append(AudioTrack(work / f"{name}.wav", start_sec=start))
    mixed = work / "editorial_mix.wav"
    mix_audio_tracks(tracks, mixed, duration_sec=timeline["total_video_sec"])
    normalize_audio_loudness(mixed, root / "audio" / "master.m4a", target_lufs=-14, true_peak_dbtp=-1.5)


def build(key: str, data: dict, stage: str) -> None:
    root = REPO_ROOT / "output" / data["slug"]
    timeline_path = root / "_audio_timeline.json"
    if stage == "audio":
        spec = {
            "project_name": data["title"],
            "trace_id": "bili_editorial_revisions_20261215",
            "voice_speed": 1.02,
            "acts": [
                {"act_id": name, "title": title, "lead_in": 0.42, "tail_out": 0.66,
                 "lines": [(line, []) for line in voice]}
                for name, title, voice in data["acts"]
            ],
        }
        synth_episode(data["slug"], spec, MiniMaxTTSClient())
        mix_editorial_accents(root, json.loads(timeline_path.read_text(encoding="utf-8")))
        return
    fetch_assets(root, data)
    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    scenes = root / "scenes"
    scenes.mkdir(exist_ok=True)
    source = (HERE / "editorial_revisions.js").read_text(encoding="utf-8")
    act_specs = []
    for act in timeline["acts"]:
        name = act["act_id"]
        config = json.dumps({"episode": key, **act}, ensure_ascii=False).replace("</", "<\\/")
        act_assets = ACT_ASSETS.get(name, ())
        images = "".join(f'<img hidden data-asset="{asset}" src="../plates/{asset}">' for asset in act_assets)
        body = f'<canvas width="1920" height="1080" aria-label="{act["title"]}"></canvas>{images}'
        html = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                '<style>html,body{margin:0;width:100%;height:100%;overflow:hidden}'
                'canvas{display:block;width:100%;height:100%}</style>'
                f'<body>{body}<script>const scene = {config};\n{source}</script></body></html>')
        (scenes / f"{name}.html").write_text(html, encoding="utf-8")
        act_specs.append({
            "act_id": name, "html_path": f"scenes/{name}.html", "duration_frames": act["duration_frames"],
            "transition_in": act["transition_in"], "transition_sec": act["transition_sec"],
            "props": {"asset_sha256": {
                asset: hashlib.sha256((root / "plates" / asset).read_bytes()).hexdigest()
                for asset in act_assets
            }} if act_assets else {},
        })
    manifest = RenderManifest(
        project_name=data["title"], job_slug=data["slug"], trace_id=timeline["trace_id"],
        fps=timeline["fps"], audio={"master_audio_path": "audio/master.m4a"},
        color_grade={"enabled": False}, acts=act_specs, subtitles=timeline["subtitles"], cover_time_sec=1.5,
    )
    (root / "render_manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", choices=DATA)
    parser.add_argument("stage", choices=("audio", "scenes"))
    args = parser.parse_args()
    build(args.episode, DATA[args.episode], args.stage)


if __name__ == "__main__":
    main()
