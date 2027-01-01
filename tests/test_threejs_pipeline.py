"""End-to-end tests for Three.js offline runtime, Layer 1 WebGL audit, and Maker1 <-> Maker2 3D rendering."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError
from typer.testing import CliRunner

from libs.media_kit import verify_video_output
from maker.maker1.bundler import audit_bundle, pack_bundle, validate_bundle_files
from maker.maker1.cli import app as maker1_app
from maker.maker2.config import Maker2Settings
from maker.maker2.engine import HardwareRenderEngine
from maker.protocol.render_bundle import ActRenderSpec, ColorGradeSpec, RenderManifest, ThreeQualitySpec
from maker.renderers.motion_blocks import list_motion_blocks, render_motion_block_html
from maker.renderers.three_runtime import (
    BUNDLE_VENDOR_REL,
    ensure_three_vendor_in_bundle,
    get_three_runtime_info,
    probe_chromium_webgl,
)


def test_three_runtime_metadata_and_bundle_injection(tmp_path: Path) -> None:
    info = get_three_runtime_info()
    assert info["available"] is True
    assert info["integrity_ok"] is True
    assert info["three_version"] == "0.188.0"
    assert info["size_bytes"] > 200_000

    blocks = {b["block_id"]: b for b in list_motion_blocks()}
    assert blocks["three_data_stage"]["requires_three"] is True
    assert blocks["three_hud_overlay"]["requires_three"] is True

    runner = CliRunner()
    res = runner.invoke(maker1_app, ["init-three", str(tmp_path)])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["bundle_rel_path"] == BUNDLE_VENDOR_REL
    assert (tmp_path / BUNDLE_VENDOR_REL).is_file()


def test_protocol_rejects_unsafe_extra_assets() -> None:
    with pytest.raises(ValidationError):
        ActRenderSpec(
            act_id="bad_abs",
            renderer="three",
            html_path="scenes/a.html",
            extra_assets=["/Users/macbook/vendor/three.js"],
            duration_frames=10,
        )
    with pytest.raises(ValidationError):
        ActRenderSpec(
            act_id="bad_escape",
            renderer="three",
            html_path="scenes/a.html",
            extra_assets=["../outside.glb"],
            duration_frames=10,
        )


def test_chromium_webgl_probe() -> None:
    probe = probe_chromium_webgl("auto")
    assert probe["ok"] is True, probe
    assert probe["is_webgl2"] is True
    assert probe["max_texture_size"] >= 2048


def test_layer1_audit_blocks_broken_or_nondeterministic_three_scene(tmp_path: Path) -> None:
    bundle_dir = tmp_path / "broken_three"
    (bundle_dir / "scenes").mkdir(parents=True)
    ensure_three_vendor_in_bundle(bundle_dir)

    # Deliberately non-deterministic scene (mutates global counter each seekFrame)
    bad_html = """<!DOCTYPE html>
<html><body style="margin:0;overflow:hidden;background:#090d16;">
<canvas id="c"></canvas>
<script src="../vendor/maker-three.bundle.js"></script>
<script>
const stage = MakerThree.createStage({ canvas: document.getElementById('c'), width: 320, height: 180 });
const mesh = new MakerThree.THREE.Mesh(
  new MakerThree.THREE.BoxGeometry(1.5, 1.5, 1.5),
  new MakerThree.THREE.MeshStandardMaterial({ color: 0x38bdf8 })
);
stage.scene.add(mesh);
let drift = 0;
window.seekFrame = function(frame, fps, props) {
  drift += 0.9;
  mesh.rotation.y = frame * 0.1 + drift;
  stage.render(frame);
};
window.seekFrame(0, 12, {});
</script></body></html>"""
    (bundle_dir / "scenes" / "bad.html").write_text(bad_html, encoding="utf-8")

    manifest = RenderManifest(
        project_name="Broken 3D Determinism",
        job_slug="broken_3d_det",
        width=320,
        height=180,
        fps=12,
        acts=[
            ActRenderSpec(
                act_id="bad_act",
                renderer="three",
                html_path="scenes/bad.html",
                extra_assets=[BUNDLE_VENDOR_REL],
                duration_frames=6,
            )
        ],
        color_grade=ColorGradeSpec(enabled=False),
    )
    (bundle_dir / "render_manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    audit = audit_bundle(bundle_dir)
    assert audit["ok"] is False
    assert audit["acts"]["bad_act"]["deterministic_ok"] is False


@pytest.mark.usefixtures("transport_only")
def test_threejs_opaque_and_transparent_hybrid_e2e_with_cache_invalidation(tmp_path: Path) -> None:
    bundle_dir = tmp_path / "three_e2e_bundle"
    (bundle_dir / "scenes").mkdir(parents=True)
    (bundle_dir / "plates").mkdir(parents=True)
    ensure_three_vendor_in_bundle(bundle_dir)

    # 1. Generate built-in opaque 3D stage & transparent 3D hybrid overlay
    opaque_html = render_motion_block_html(
        "three_data_stage",
        width=320,
        height=180,
        fps=12,
        duration_frames=6,
    )
    overlay_html = render_motion_block_html(
        "three_hud_overlay",
        width=320,
        height=180,
        fps=12,
        duration_frames=6,
    )
    (bundle_dir / "scenes" / "act1_3d.html").write_text(opaque_html, encoding="utf-8")
    (bundle_dir / "scenes" / "act2_3d_ov.html").write_text(overlay_html, encoding="utf-8")
    Image.new("RGB", (320, 180), (16, 28, 48)).save(bundle_dir / "plates" / "bg.png")

    manifest = RenderManifest(
        project_name="Three.js Dual-Machine Showcase",
        job_slug="three_dual_showcase",
        width=320,
        height=180,
        fps=12,
        render_mode="final",
        encoder="auto",
        alpha_codec="qtrle",
        workers=2,
        acts=[
            ActRenderSpec(
                act_id="act1_stage",
                mode="opaque_html",
                renderer="three",
                html_path="scenes/act1_3d.html",
                extra_assets=[BUNDLE_VENDOR_REL],
                duration_frames=6,
                three_quality=ThreeQualitySpec(bloom=True, bloom_strength=0.42, shadow_map_size=512),
            ),
            ActRenderSpec(
                act_id="act2_overlay",
                mode="hybrid_overlay",
                renderer="three",
                html_path="scenes/act2_3d_ov.html",
                plate_path="plates/bg.png",
                extra_assets=[BUNDLE_VENDOR_REL],
                duration_frames=6,
                transition_in="hard_cut",
                transition_sec=0.0,
            ),
        ],
        color_grade=ColorGradeSpec(enabled=False),
        contact_sheet_cols=2,
        contact_sheet_rows=1,
    )
    manifest_path = bundle_dir / "render_manifest.json"
    manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    assert validate_bundle_files(bundle_dir, manifest) == []

    # 2. Maker1 Layer 1 WebGL + DOM + Determinism audit on Mac
    audit = audit_bundle(bundle_dir)
    assert audit["ok"] is True, json.dumps(audit, ensure_ascii=False, indent=2)
    assert audit["three_acts"] == ["act1_stage", "act2_overlay"]
    for act_id in ("act1_stage", "act2_overlay"):
        rep = audit["acts"][act_id]
        assert rep["webgl_ok"] is True
        assert rep["console_errors"] == []
        assert rep["deterministic_ok"] is True
        assert rep["non_empty_ratio"] > 0.01
        assert Path(rep["still_path"]).is_file()

    # Pack portable zip and ensure HANDOFF.md mentions Three.js
    zip_path = pack_bundle(bundle_dir, tmp_path / "three_bundle.zip")
    assert zip_path.is_file()
    handoff = (bundle_dir / "HANDOFF.md").read_text(encoding="utf-8")
    assert "Three.js" in handoff and "act1_stage" in handoff

    # 3. Maker2 hardware render engine execution (cold render -> 0/2 cache hits)
    settings = Maker2Settings(
        data_dir=tmp_path / "maker2_data",
        default_workers=2,
        three_max_workers=2,
        three_parallel_acts=1,
    )
    engine = HardwareRenderEngine(settings)
    res1 = engine.execute_bundle(bundle_dir, tmp_path / "out_final_1")
    assert res1.cache_hits == 0
    assert res1.total_acts == 2
    assert res1.qa_summary["three_acts"] == ["act1_stage", "act2_overlay"]
    assert res1.mp4_path.is_file()
    ver = verify_video_output(res1.mp4_path, expected_width=320, expected_height=180, expected_pix_fmt="yuv420p")
    assert ver["ok"] is True, ver["issues"]

    # 4. Identical re-run -> 2/2 cache hits
    res2 = engine.execute_bundle(bundle_dir, tmp_path / "out_final_2")
    assert res2.cache_hits == 2

    # 5. Tweak Three.js bloom quality on act1 only -> act1 invalidates, act2 still hits cache (1/2)!
    manifest_mod = manifest.model_copy(deep=True)
    manifest_mod.acts[0].three_quality = ThreeQualitySpec(bloom=True, bloom_strength=0.65, shadow_map_size=512)
    manifest_path.write_text(manifest_mod.model_dump_json(indent=2), encoding="utf-8")
    res3 = engine.execute_bundle(bundle_dir, tmp_path / "out_final_3")
    assert res3.cache_hits == 1
