"""Three.js offline runtime management, WebGL capability probing, quality tiering, and Layer 1 WebGL audit."""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Literal, Sequence

from PIL import Image

THREE_VENDOR_DIR = Path(__file__).parent / "vendor"
THREE_BUNDLE_FILENAME = "maker-three.bundle.js"
THREE_META_FILENAME = "maker-three.meta.json"
THREE_BUNDLE_PATH = THREE_VENDOR_DIR / THREE_BUNDLE_FILENAME
THREE_META_PATH = THREE_VENDOR_DIR / THREE_META_FILENAME
BUNDLE_VENDOR_REL = f"vendor/{THREE_BUNDLE_FILENAME}"

_THREE_HTML_PATTERN = re.compile(
    r"(maker-three\.bundle\.js|\bMakerThree\b|\bTHREE\.WebGLRenderer\b|\bnew\s+THREE\.|getContext\s*\(\s*['\"]webgl2?['\"])",
    re.IGNORECASE,
)

QUALITY_TIER_DEFAULTS: dict[str, dict[str, Any]] = {
    "audit": {
        "tier": "audit",
        "shadow_map_size": 512,
        "msaa_samples": 0,
        "bloom": False,
        "bloom_strength": 0.35,
        "bloom_radius": 0.45,
        "bloom_threshold": 0.82,
        "particle_scale": 0.4,
        "env_intensity": 0.9,
        "dpr": 1.0,
        "tone_mapping_exposure": 1.05,
    },
    "preview": {
        "tier": "preview",
        "shadow_map_size": 1024,
        "msaa_samples": 0,
        "bloom": False,
        "bloom_strength": 0.38,
        "bloom_radius": 0.50,
        "bloom_threshold": 0.80,
        "particle_scale": 0.6,
        "env_intensity": 1.0,
        "dpr": 1.0,
        "tone_mapping_exposure": 1.06,
    },
    "final": {
        "tier": "final",
        "shadow_map_size": 2048,
        "msaa_samples": 4,
        "bloom": True,
        "bloom_strength": 0.44,
        "bloom_radius": 0.55,
        "bloom_threshold": 0.78,
        "particle_scale": 1.0,
        "env_intensity": 1.15,
        "dpr": 1.0,
        "tone_mapping_exposure": 1.08,
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def get_three_runtime_info() -> dict[str, Any]:
    """Return metadata and integrity status of the bundled offline Three.js runtime."""
    exists = THREE_BUNDLE_PATH.is_file()
    meta: dict[str, Any] = {}
    if THREE_META_PATH.is_file():
        try:
            meta = json.loads(THREE_META_PATH.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    actual_sha = sha256_file(THREE_BUNDLE_PATH) if exists else None
    size_bytes = THREE_BUNDLE_PATH.stat().st_size if exists else 0
    return {
        "available": exists,
        "path": str(THREE_BUNDLE_PATH),
        "bundle_rel_path": BUNDLE_VENDOR_REL,
        "three_version": meta.get("three_version"),
        "sdk_version": meta.get("sdk_version"),
        "addons": meta.get("addons", []),
        "size_bytes": size_bytes,
        "sha256": actual_sha,
        "integrity_ok": bool(exists and (not meta.get("sha256") or meta.get("sha256") == actual_sha)),
    }


def ensure_three_vendor_in_bundle(bundle_dir: Path, *, overwrite: bool = False) -> Path:
    """Copy the offline MakerThree runtime into `<bundle_dir>/vendor/maker-three.bundle.js`."""
    if not THREE_BUNDLE_PATH.is_file():
        raise FileNotFoundError(
            f"Built-in Three.js runtime not found at {THREE_BUNDLE_PATH}. Run `node scripts/build_three_bundle.mjs`."
        )
    dest = Path(bundle_dir).resolve() / BUNDLE_VENDOR_REL
    dest.parent.mkdir(parents=True, exist_ok=True)
    if overwrite or not dest.is_file() or sha256_file(dest) != sha256_file(THREE_BUNDLE_PATH):
        shutil.copy2(THREE_BUNDLE_PATH, dest)
    return dest


def detect_three_html(html_source: Path | str) -> bool:
    """Detect whether an HTML scene uses MakerThree / Three.js / WebGL."""
    if isinstance(html_source, Path):
        if not html_source.is_file():
            return False
        text = html_source.read_text(encoding="utf-8", errors="ignore")
    else:
        text = html_source
    return bool(_THREE_HTML_PATTERN.search(text))


def build_quality_payload(
    tier: Literal["audit", "preview", "final"],
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the deterministic `__maker_quality` dictionary injected into Three.js scene props."""
    payload = dict(QUALITY_TIER_DEFAULTS.get(tier, QUALITY_TIER_DEFAULTS["final"]))
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                payload[k] = v
    return payload


def merge_three_props(
    base_props: dict[str, Any] | None,
    *,
    tier: Literal["audit", "preview", "final"],
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a copy of props with `__maker_quality` injected without mutating caller state."""
    merged = dict(base_props or {})
    merged["__maker_quality"] = build_quality_payload(tier, overrides)
    return merged


def _build_webgl_launch_args(webgl_backend: Literal["auto", "swiftshader", "hardware"] = "auto") -> list[str]:
    if webgl_backend == "swiftshader":
        return ["--enable-webgl", "--ignore-gpu-blocklist", "--enable-unsafe-swiftshader"]
    if webgl_backend == "hardware":
        return ["--enable-webgl", "--ignore-gpu-blocklist"]
    if sys.platform == "darwin":
        return ["--enable-webgl", "--ignore-gpu-blocklist"]
    return ["--enable-webgl", "--ignore-gpu-blocklist", "--enable-unsafe-swiftshader"]


def _is_software_renderer(renderer_str: str | None) -> bool:
    if not renderer_str:
        return True
    lower = renderer_str.lower()
    return any(tok in lower for tok in ("swiftshader", "llvmpipe", "software", "microsoft basic render"))


def probe_chromium_webgl(
    webgl_backend: Literal["auto", "swiftshader", "hardware"] = "auto",
    *,
    timeout_seconds: float = 20.0,
) -> dict[str, Any]:
    """Launch headless Chromium once to verify WebGL2 availability and whether hardware GPU is active."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        return {"ok": False, "error": f"playwright not installed: {exc}"}

    from libs.motion_kit.html_render import _launch_chromium

    launch_args = _build_webgl_launch_args(webgl_backend)
    try:
        with sync_playwright() as pw:
            browser = _launch_chromium(pw, launch_args=launch_args)
            try:
                context = browser.new_context(viewport={"width": 320, "height": 180}, device_scale_factor=1)
                page = context.new_page()
                page.set_default_timeout(int(timeout_seconds * 1000))
                info = page.evaluate(
                    """() => {
                        const c = document.createElement('canvas');
                        const gl = c.getContext('webgl2') || c.getContext('webgl');
                        if (!gl) return {ok: false, error: 'WebGL context creation returned null'};
                        const dbg = gl.getExtension('WEBGL_debug_renderer_info');
                        return {
                            ok: true,
                            is_webgl2: typeof WebGL2RenderingContext !== 'undefined' && gl instanceof WebGL2RenderingContext,
                            version: gl.getParameter(gl.VERSION),
                            vendor: dbg ? gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
                            renderer: dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
                            max_texture_size: gl.getParameter(gl.MAX_TEXTURE_SIZE),
                            max_samples: gl.MAX_SAMPLES ? gl.getParameter(gl.MAX_SAMPLES) : 0,
                        };
                    }"""
                )
                info["backend_requested"] = webgl_backend
                info["is_hardware_gpu"] = bool(info.get("ok") and not _is_software_renderer(info.get("renderer")))
                return info
            finally:
                browser.close()
    except Exception as exc:
        return {"ok": False, "backend_requested": webgl_backend, "error": str(exc)}


def _analyze_png_non_empty_ratio(png_bytes: bytes, *, transparent: bool) -> float:
    """Measure fraction of visible non-blank pixels in a rendered PNG frame."""
    with Image.open(io.BytesIO(png_bytes)) as im:
        rgba = im.convert("RGBA")
        # Downsample for sub-millisecond pixel inspection on Mac
        rgba.thumbnail((160, 90))
        getter = getattr(rgba, "get_flattened_data", rgba.getdata)
        pixels = list(getter())
        if not pixels:
            return 0.0
        if transparent:
            active = sum(1 for _r, _g, _b, a in pixels if a > 8)
            return round(active / len(pixels), 4)
        # For opaque frames, measure pixels deviating from uniform corner background color
        bg = pixels[0][:3]
        active = sum(
            1
            for r, g, b, _a in pixels
            if abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) > 18
        )
        return round(active / len(pixels), 4)


def audit_three_html_frames(
    html_file: Path,
    *,
    frames: Sequence[int],
    width: int = 1280,
    height: int = 720,
    fps: int = 30,
    props: dict[str, Any] | None = None,
    transparent: bool = False,
    safe_zone: dict[str, float] | None = None,
    block_external_requests: bool = True,
    allowed_local_roots: Sequence[Path | str] = (),
    webgl_backend: Literal["auto", "swiftshader", "hardware"] = "auto",
    still_out_path: Path | None = None,
    timeout_seconds: float = 60.0,
) -> dict[str, Any]:
    """Run Layer 1 WebGL + DOM hard-check + determinism check on Mac without full video rendering.

    Checks:
      1. WebGL context availability & Three.js status (`__MAKER_THREE_STATUS__`), 0 runtime/console/shader errors.
      2. DOM overflow, safe-zone boundaries, and loaded fonts across all sampled frames.
      3. Non-blank visual output on representative frame (`non_empty_ratio > 0`).
      4. Deterministic random-access seek check (jumping away and returning to representative frame produces
         identical pixel digest, guaranteeing multi-process sharding safety on Maker2).
    """
    from playwright.sync_api import sync_playwright
    from libs.motion_kit.html_render import (
        _install_sandbox_route,
        _launch_chromium,
        _load_page,
        _resolve_html_source,
        _seek_frame,
    )

    if not frames:
        raise ValueError("frames must be a non-empty sequence")

    html_path = Path(html_file).resolve()
    page_url, raw_html, implicit_roots = _resolve_html_source(html_path)
    props_payload = props or {}
    timeout_ms = int(timeout_seconds * 1000)
    sz = safe_zone or {"top": 0.06, "bottom": 0.06, "left": 0.05, "right": 0.05}
    launch_args = _build_webgl_launch_args(webgl_backend)

    console_errors: list[str] = []
    page_errors: list[str] = []
    frame_reports: list[dict[str, Any]] = []
    any_overflow = False
    any_safe_zone_violation = False
    failed_fonts: list[str] = []
    webgl_ok = False
    webgl_renderer: str | None = None
    three_status: dict[str, Any] | None = None
    non_empty_ratio = 0.0
    deterministic_ok = True
    rep_frame = int(frames[len(frames) // 2])

    with sync_playwright() as pw:
        browser = _launch_chromium(pw, launch_args=launch_args)
        try:
            context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
            page = context.new_page()
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            if block_external_requests:
                _install_sandbox_route(page, allowed_local_roots=[*implicit_roots, *allowed_local_roots])
            _load_page(page, page_url, raw_html, timeout_ms=timeout_ms)

            font_info = page.evaluate(
                """() => {
                    if (!document.fonts) return {loaded: [], failed: []};
                    const loaded = [];
                    const failed = [];
                    for (const f of document.fonts) {
                        if (f.status === 'loaded') loaded.push(f.family);
                        else if (f.status === 'error') failed.push(f.family);
                    }
                    return {loaded, failed};
                }"""
            )
            failed_fonts = sorted(set(font_info.get("failed") or []))

            rep_png_first: bytes | None = None
            for frame_idx in frames:
                fi = int(frame_idx)
                _seek_frame(page, fi, fps, props_payload)
                report = page.evaluate(
                    """([vw, vh, sz]) => {
                        const overflowNodes = [];
                        const safeViolations = [];
                        const minX = vw * (sz.left || 0);
                        const maxX = vw * (1 - (sz.right || 0));
                        const minY = vh * (sz.top || 0);
                        const maxY = vh * (1 - (sz.bottom || 0));

                        const root = document.documentElement;
                        if (root.scrollWidth > vw + 2 || root.scrollHeight > vh + 2) {
                            overflowNodes.push({
                                tag: 'html', id: '',
                                scrollW: root.scrollWidth, clientW: vw,
                                scrollH: root.scrollHeight, clientH: vh,
                            });
                        }
                        const checkEls = document.querySelectorAll('[data-overflow-check], .card, .text-block');
                        for (const el of checkEls) {
                            if (el.scrollHeight > el.clientHeight + 2 || el.scrollWidth > el.clientWidth + 2) {
                                overflowNodes.push({
                                    tag: el.tagName.toLowerCase(), id: el.id || '',
                                    scrollW: el.scrollWidth, clientW: el.clientWidth,
                                    scrollH: el.scrollHeight, clientH: el.clientHeight,
                                });
                            }
                        }
                        const safeEls = document.querySelectorAll('[data-safe-zone="true"], [data-safe-zone]');
                        for (const el of safeEls) {
                            const style = window.getComputedStyle(el);
                            if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') < 0.05) {
                                continue;
                            }
                            const r = el.getBoundingClientRect();
                            if (r.width === 0 || r.height === 0) continue;
                            if (r.left < minX - 1 || r.right > maxX + 1 || r.top < minY - 1 || r.bottom > maxY + 1) {
                                safeViolations.push({
                                    tag: el.tagName.toLowerCase(), id: el.id || '',
                                    rect: {
                                        left: Math.round(r.left), top: Math.round(r.top),
                                        right: Math.round(r.right), bottom: Math.round(r.bottom),
                                    },
                                });
                            }
                        }
                        return {overflowNodes, safeViolations};
                    }""",
                    [width, height, sz],
                )
                has_ov = bool(report["overflowNodes"])
                has_sz = bool(report["safeViolations"])
                any_overflow = any_overflow or has_ov
                any_safe_zone_violation = any_safe_zone_violation or has_sz
                frame_reports.append(
                    {
                        "frame": fi,
                        "dom_overflow": has_ov,
                        "overflow_nodes": report["overflowNodes"],
                        "safe_zone_violation": has_sz,
                        "safe_zone_violations": report["safeViolations"],
                    }
                )
                if fi == rep_frame:
                    rep_png_first = page.screenshot(type="png", omit_background=transparent, full_page=False)

            # Inspect WebGL & MakerThree status
            gl_diag = page.evaluate(
                """() => {
                    const st = window.__MAKER_THREE_STATUS__ || null;
                    const canvases = Array.from(document.querySelectorAll('canvas'));
                    let hasGlCanvas = false;
                    let rendererStr = st ? st.rendererInfo : null;
                    if (st && st.ready) {
                        hasGlCanvas = true;
                    } else {
                        for (const c of canvases) {
                            if (c.width > 0 && c.height > 0) {
                                hasGlCanvas = true;
                                break;
                            }
                        }
                    }
                    return {
                        status: st,
                        canvas_count: canvases.length,
                        has_gl_canvas: hasGlCanvas,
                        renderer: rendererStr,
                    };
                }"""
            )
            three_status = gl_diag.get("status")
            webgl_ok = bool(gl_diag.get("has_gl_canvas")) and not page_errors
            webgl_renderer = gl_diag.get("renderer")

            # Determinism check: jump back to representative frame after visiting later frames
            if rep_png_first is not None:
                non_empty_ratio = _analyze_png_non_empty_ratio(rep_png_first, transparent=transparent)
                if len(frames) > 1:
                    _seek_frame(page, rep_frame, fps, props_payload)
                    rep_png_second = page.screenshot(type="png", omit_background=transparent, full_page=False)
                    deterministic_ok = (
                        hashlib.sha256(rep_png_first).hexdigest() == hashlib.sha256(rep_png_second).hexdigest()
                    )
                if still_out_path is not None:
                    still_out_path.parent.mkdir(parents=True, exist_ok=True)
                    still_out_path.write_bytes(rep_png_first)
        finally:
            browser.close()

    all_errors = [*page_errors, *console_errors]
    ok = (
        webgl_ok
        and (not all_errors)
        and (not any_overflow)
        and (not any_safe_zone_violation)
        and (not failed_fonts)
        and (non_empty_ratio > 0.002)
        and deterministic_ok
    )
    return {
        "ok": ok,
        "renderer": "three",
        "webgl_ok": webgl_ok,
        "webgl_renderer": webgl_renderer,
        "three_status": three_status,
        "console_errors": all_errors,
        "dom_overflow": any_overflow,
        "safe_zone_violation": any_safe_zone_violation,
        "failed_fonts": failed_fonts,
        "non_empty_ratio": non_empty_ratio,
        "deterministic_ok": deterministic_ok,
        "frames": frame_reports,
    }
