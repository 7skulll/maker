"""Tests for Maker 2D programmatic video themes, motion blocks, contracts, caching, and QA gates."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from maker.config import Settings
from maker.contracts.plans import CameraKeyframePlan, VideoClipPlan, VideoOutputPlan
from maker.profiles.themes import (
    THEME_PACKS,
    check_contrast_ratio,
    export_theme_css,
    list_themes,
    resolve_type_scale,
)
from maker.quality.video_qa import verify_video_quality
from maker.renderers._browser import audit_html_frames
from maker.renderers.motion_blocks import (
    MOTION_BLOCK_REGISTRY,
    list_motion_blocks,
    render_motion_block_html,
    resolve_preview_frame,
)
from maker.renderers.video import VideoRenderer


def test_themes_contrast_and_css_export() -> None:
    themes = list_themes()
    assert len(themes) >= 2
    for theme_id, pack in THEME_PACKS.items():
        contrast = check_contrast_ratio(pack.tokens["text"], pack.tokens["bg"])
        assert contrast["aa_normal"] is True, f"{theme_id} primary text must pass WCAG AA"
        css = export_theme_css(theme_id, width=1280, height=720)
        assert ":root {" in css
        assert "--theme-bg:" in css
        assert "--theme-fs-hero:" in css

    landscape = resolve_type_scale(1920, 1080)
    portrait = resolve_type_scale(1080, 1920)
    assert landscape == portrait
    assert landscape["stat"] > landscape["hero"] > landscape["h1"] > landscape["body"] > landscape["caption"]


def test_motion_blocks_registry_and_html_rendering() -> None:
    blocks = list_motion_blocks()
    assert {b["block_id"] for b in blocks} == {
        "world_canvas",
        "stat_counter",
        "timeline_steps",
        "bar_compare",
        "flow_diagram",
        "three_data_stage",
        "three_hud_overlay",
    }
    for block_id in MOTION_BLOCK_REGISTRY:
        html = render_motion_block_html(block_id, width=1280, height=720, theme_id="editorial_dark")
        assert "window.seekFrame" in html
        assert "container-type: size" in html
        assert "--theme-bg:" in html

    assert resolve_preview_frame(duration_frames=90, preview_frame=12, block_template="stat_counter") == 12
    auto_frame = resolve_preview_frame(duration_frames=90, block_template="stat_counter")
    assert 40 <= auto_frame < 90


def test_video_clip_plan_programmatic_contract_validation() -> None:
    # Programmatic clip does not require asset_id
    clip = VideoClipPlan(
        clip_id="p1",
        media_kind="programmatic",
        output_start_ms=0,
        output_end_ms=2000,
        block_template="stat_counter",
        theme_id="editorial_dark",
        props={"end_value": 420},
    )
    assert clip.asset_id is None

    # Programmatic clip without block_template or html_asset_id must fail
    with pytest.raises(ValidationError):
        VideoClipPlan(
            clip_id="p_bad",
            media_kind="programmatic",
            output_start_ms=0,
            output_end_ms=2000,
        )

    # Image/video clip still requires asset_id and valid source interval
    with pytest.raises(ValidationError):
        VideoClipPlan(
            clip_id="img_bad",
            media_kind="image",
            source_start_ms=0,
            source_end_ms=1000,
            output_start_ms=0,
            output_end_ms=1000,
        )


def test_layer1_stills_dom_audit_and_overflow_detection(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data")
    settings.ensure_dirs()
    renderer = VideoRenderer(settings)

    plan = VideoOutputPlan(
        output_id="vid_prog_still",
        width_px=640,
        height_px=360,
        fps=15,
        target_duration_ms=2000,
        planned_duration_ms=2000,
        clips=[
            VideoClipPlan(
                clip_id="c_stat",
                media_kind="programmatic",
                output_start_ms=0,
                output_end_ms=1000,
                block_template="stat_counter",
                theme_id="editorial_dark",
                props={"title": "年度资本开支", "end_value": 320, "prefix": "$", "suffix": "B"},
            ),
            VideoClipPlan(
                clip_id="c_bar",
                media_kind="programmatic",
                output_start_ms=1000,
                output_end_ms=2000,
                block_template="bar_compare",
                theme_id="clean_light",
            ),
        ],
    )

    stills = renderer.render_layout_stills(
        plan=plan,
        asset_paths={},
        output_dir=tmp_path / "stills",
        stage="final",
    )
    assert set(stills.keys()) == {"c_stat", "c_bar"}
    for cid, info in stills.items():
        assert Path(info["still_path"]).exists()
        assert info["audit"]["dom_overflow"] is False, f"{cid} should not overflow"
        assert info["audit"]["safe_zone_violation"] is False, f"{cid} should stay in safe zone"

    # Deliberately overflowing HTML must be caught by audit_html_frames
    overflow_html = """<!DOCTYPE html><html><body style="margin:0;">
    <div id="box" data-overflow-check="true" style="width:100px;height:40px;overflow:hidden;font-size:32px;">
      Line 1<br>Line 2<br>Line 3<br>Line 4
    </div></body></html>"""
    bad_audit = audit_html_frames(overflow_html, frames=[0], width=640, height=360, fps=15)
    assert bad_audit["dom_overflow"] is True
    assert bad_audit["ok"] is False


def test_programmatic_video_render_incremental_cache_and_qa(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data", preview_scale_factor=1.0)
    settings.ensure_dirs()
    renderer = VideoRenderer(settings)

    clip1 = VideoClipPlan(
        clip_id="c1_world",
        media_kind="programmatic",
        output_start_ms=0,
        output_end_ms=1000,
        block_template="world_canvas",
        theme_id="editorial_dark",
        camera_keyframes=[
            CameraKeyframePlan(frame=0, x=320, y=180, zoom=1.0),
            CameraKeyframePlan(frame=12, x=400, y=200, zoom=1.3),
        ],
    )
    clip2 = VideoClipPlan(
        clip_id="c2_flow",
        media_kind="programmatic",
        output_start_ms=1000,
        output_end_ms=2000,
        block_template="flow_diagram",
        theme_id="clean_light",
        props={"title": "第一版传导链路"},
    )
    plan1 = VideoOutputPlan(
        output_id="vid_prog",
        width_px=640,
        height_px=360,
        fps=12,
        target_duration_ms=2000,
        planned_duration_ms=2000,
        generate_contact_sheet=True,
        clips=[clip1, clip2],
    )

    res1 = renderer.render(plan=plan1, asset_paths={}, attempt_dir=tmp_path / "run1", stage="preview")
    assert res1.mp4_path.exists()
    assert res1.contact_sheet_path is not None and res1.contact_sheet_path.exists()
    assert set(res1.layout_stills.keys()) == {"c1_world", "c2_flow"}
    assert res1.clip_cache_hits == 0

    qa1 = verify_video_quality(
        plan=plan1,
        plan_revision=1,
        stage="preview",
        mp4_path=res1.mp4_path,
        srt_path=res1.srt_path,
        expected_width=res1.width_px,
        expected_height=res1.height_px,
        settings=settings,
        programmatic_audits=res1.programmatic_audits,
        contact_sheet_path=res1.contact_sheet_path,
        layout_stills=res1.layout_stills,
    )
    assert qa1.passed is True
    assert any(c.code == "programmatic_dom_overflow" and c.passed for c in qa1.checks)

    # Simulate DOM overflow failure in QA gate -> must block (passed=False)
    qa_blocked = verify_video_quality(
        plan=plan1,
        plan_revision=1,
        stage="preview",
        mp4_path=res1.mp4_path,
        srt_path=res1.srt_path,
        expected_width=res1.width_px,
        expected_height=res1.height_px,
        settings=settings,
        programmatic_audits={"c1_world": {"ok": False, "dom_overflow": True, "safe_zone_violation": False, "failed_fonts": []}},
    )
    assert qa_blocked.passed is False

    # Modify only clip2 props -> clip1 must hit clip_cache!
    clip2_v2 = clip2.model_copy(update={"props": {"title": "第二版传导链路"}})
    plan2 = plan1.model_copy(update={"clips": [clip1, clip2_v2]})
    res2 = renderer.render(plan=plan2, asset_paths={}, attempt_dir=tmp_path / "run2", stage="preview")
    assert res2.mp4_path.exists()
    assert res2.clip_cache_hits == 1
