"""Registry and renderer for editable 2D programmatic motion block templates."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from maker.profiles.themes import export_theme_css, get_theme

MOTION_BLOCKS_DIR = Path(__file__).parent / "templates" / "motion_blocks"


@dataclass(frozen=True)
class MotionBlockSpec:
    """Metadata and defaults for a built-in 2D/3D programmatic motion block."""

    block_id: str
    template_name: str
    description: str
    default_preview_ratio: float = 0.65
    requires_three: bool = False
    default_props: dict[str, Any] = field(default_factory=dict)


MOTION_BLOCK_REGISTRY: dict[str, MotionBlockSpec] = {
    "world_canvas": MotionBlockSpec(
        block_id="world_canvas",
        template_name="world_canvas.html",
        description="4 层 2.5D 摄像机世界画布（HUD / 背景视差 / 主世界节点 / 前景光斑）。",
        default_preview_ratio=0.55,
        default_props={
            "hud_tag": "SYSTEM OVERVIEW",
            "title": "宏观全景与局部聚焦",
            "subtitle": "2.5D 虚拟摄像机平滑运镜",
            "nodes": [
                {"id": "n1", "x": 260, "y": 240, "label": "核心假设", "value": "阶段一", "accent": True},
                {"id": "n2", "x": 640, "y": 360, "label": "杠杆传导", "value": "3.4x", "accent": False},
                {"id": "n3", "x": 1020, "y": 260, "label": "风险敞口", "value": "+185%", "accent": True},
            ],
        },
    ),
    "stat_counter": MotionBlockSpec(
        block_id="stat_counter",
        template_name="stat_counter.html",
        description="大数字滚动冲击卡（含前置标签、滚动指标、单位、同比徽章与说明文案）。",
        default_preview_ratio=0.72,
        default_props={
            "kicker": "KEY METRIC",
            "title": "AI 基础设施资本开支",
            "start_value": 0,
            "end_value": 320,
            "decimals": 0,
            "prefix": "$",
            "suffix": "B",
            "badge": "+64% YoY",
            "caption": "2026 全球头部云厂商年度资本支出合计",
        },
    ),
    "timeline_steps": MotionBlockSpec(
        block_id="timeline_steps",
        template_name="timeline_steps.html",
        description="时间线推进（交错入场里程碑节点 + SVG 路径描边生长）。",
        default_preview_ratio=0.75,
        default_props={
            "kicker": "TIMELINE",
            "title": "演进路径",
            "steps": [
                {"time": "2023", "heading": "算力抢跑", "detail": "大模型训练需求爆发"},
                {"time": "2024", "heading": "资本加码", "detail": "数据中心融资规模翻倍"},
                {"time": "2025", "heading": "折旧承压", "detail": "现金流与回报周期错配"},
                {"time": "2026", "heading": "出清重构", "detail": "效率优先替代纯规模扩张"},
            ],
        },
    ),
    "bar_compare": MotionBlockSpec(
        block_id="bar_compare",
        template_name="bar_compare.html",
        description="对比柱状图（多组数据平滑生长、数值标签与重点柱高亮）。",
        default_preview_ratio=0.75,
        default_props={
            "kicker": "COMPARISON",
            "title": "投入与产出对比",
            "unit": "亿美元",
            "items": [
                {"label": "算力采购", "value": 85, "highlight": False},
                {"label": "电力配套", "value": 52, "highlight": False},
                {"label": "实际营收", "value": 28, "highlight": True},
                {"label": "净现金流", "value": 14, "highlight": True},
            ],
        },
    ),
    "flow_diagram": MotionBlockSpec(
        block_id="flow_diagram",
        template_name="flow_diagram.html",
        description="机制流程图（多节点因果链路 + SVG 箭头描边生长 + 焦点轮换）。",
        default_preview_ratio=0.75,
        default_props={
            "kicker": "MECHANISM",
            "title": "风险传导机制",
            "nodes": [
                {"title": "债务融资", "desc": "高息举债扩建集群"},
                {"title": "算力折旧", "desc": "GPU 代际迭代加快"},
                {"title": "利润承压", "desc": "现金流覆盖率下降"},
            ],
            "footer": "环节依次触发，形成正向放大回路",
        },
    ),
    "three_data_stage": MotionBlockSpec(
        block_id="three_data_stage",
        template_name="three_data_stage.html",
        description="电影级 Three.js 3D 数据舞台（PBR 倒角棱柱 + 影棚反射 + ACES + Bloom + 2D 投影标注）。",
        default_preview_ratio=0.65,
        requires_three=True,
        default_props={
            "kicker": "3D CINEMATIC STAGE",
            "title": "算力与资本结构演进",
            "subtitle": "Three.js PBR 光影与 2D 矢量标注协同",
            "bars": [
                {"label": "2023", "value": 42, "prefix": "$", "unit": "B", "accent": False},
                {"label": "2024", "value": 78, "prefix": "$", "unit": "B", "accent": False},
                {"label": "2025", "value": 145, "prefix": "$", "unit": "B", "accent": False},
                {"label": "2026", "value": 230, "prefix": "$", "unit": "B", "accent": True},
            ],
        },
    ),
    "three_hud_overlay": MotionBlockSpec(
        block_id="three_hud_overlay",
        template_name="three_hud_overlay.html",
        description="Three.js 透明 3D 全息叠层（专为 hybrid_overlay 实拍/AI 视频底板设计，带真实 Alpha 通道）。",
        default_preview_ratio=0.60,
        requires_three=True,
        default_props={
            "kicker": "3D HYBRID OVERLAY",
            "title": "实拍底板 + 3D 透明叠层",
            "rig_x": 2.1,
        },
    ),
}


def list_motion_blocks() -> list[dict[str, Any]]:
    """Return metadata for all registered 2D/3D motion blocks."""
    return [
        {
            "block_id": spec.block_id,
            "template_name": spec.template_name,
            "description": spec.description,
            "default_preview_ratio": spec.default_preview_ratio,
            "requires_three": spec.requires_three,
        }
        for spec in MOTION_BLOCK_REGISTRY.values()
    ]


def get_motion_block(block_id: str) -> MotionBlockSpec:
    """Resolve a motion block spec by ID."""
    if block_id not in MOTION_BLOCK_REGISTRY:
        available = ", ".join(sorted(MOTION_BLOCK_REGISTRY))
        raise KeyError(f"Unknown block_template {block_id!r}; available: {available}")
    return MOTION_BLOCK_REGISTRY[block_id]


def resolve_preview_frame(
    *,
    duration_frames: int,
    preview_frame: int | None = None,
    block_template: str | None = None,
) -> int:
    """Pick a settled representative frame for Layer 1 still preview."""
    max_frame = max(0, duration_frames - 1)
    if preview_frame is not None:
        return max(0, min(max_frame, int(preview_frame)))
    ratio = 0.65
    if block_template and block_template in MOTION_BLOCK_REGISTRY:
        ratio = MOTION_BLOCK_REGISTRY[block_template].default_preview_ratio
    return max(0, min(max_frame, int(round(max_frame * ratio))))


def render_motion_block_html(
    block_id: str,
    *,
    width: int = 1280,
    height: int = 720,
    theme_id: str = "editorial_dark",
    props: dict[str, Any] | None = None,
    camera_keyframes: list[dict[str, Any]] | None = None,
    fps: int = 30,
    duration_frames: int = 90,
    vendor_script_path: str = "../vendor/maker-three.bundle.js",
) -> str:
    """Render a self-contained HTML document for a 2D or Three.js 3D programmatic motion block."""
    spec = get_motion_block(block_id)
    theme = get_theme(theme_id)
    theme_css = export_theme_css(theme_id, width=width, height=height)

    merged_props: dict[str, Any] = dict(spec.default_props)
    if props:
        merged_props.update(props)

    runtime_config = {
        "block_id": block_id,
        "theme_id": theme_id,
        "width": width,
        "height": height,
        "fps": fps,
        "duration_frames": duration_frames,
        "motion": {
            "enter_frames": theme.motion.enter_frames,
            "stagger_frames": theme.motion.stagger_frames,
            "easing": theme.motion.easing,
        },
        "camera_keyframes": camera_keyframes or [],
        "props": merged_props,
    }

    env = Environment(
        loader=FileSystemLoader(str(MOTION_BLOCKS_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template(spec.template_name)
    return template.render(
        theme_css=theme_css,
        width=width,
        height=height,
        config_json=json.dumps(runtime_config, ensure_ascii=False),
        props=merged_props,
        vendor_script_path=vendor_script_path,
    )
