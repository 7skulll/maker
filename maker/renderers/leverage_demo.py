"""Phase-one Maker scene and its local still/video entry points."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from jinja2 import Environment, FileSystemLoader, select_autoescape
from libs.motion_kit import render_html_frames

DURATION_SECONDS = 30
KEY_STILLS = {"overview": 3, "detail": 15, "comparison": 26}
TEMPLATES_DIR = Path(__file__).with_name("templates")


def scene_html() -> str:
    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=select_autoescape(),
    )
    return env.get_template("leverage.html").render()


def render_stills(html: str, output_dir: Path, width: int, height: int, fps: int) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.set_content(html)
            page.evaluate("document.fonts.ready.then(() => true)")
            for name, second in KEY_STILLS.items():
                page.evaluate("([frame, fps]) => seekFrame(frame, fps)", [second * fps, fps])
                page.screenshot(path=output_dir / f"{name}.png")
        finally:
            browser.close()


def render_demo(output_dir: Path, *, fps: int, narration: Path | None = None) -> Path:
    width, height = 1280, 720
    output_dir.mkdir(parents=True, exist_ok=True)
    html = scene_html()
    (output_dir / "scene.html").write_text(html, encoding="utf-8")
    render_stills(html, output_dir, width, height, fps)
    output = output_dir / "leverage.mp4"
    with TemporaryDirectory(prefix="maker-leverage-", dir=output_dir) as tmp:
        silent = Path(tmp) / "silent.mp4"
        render_html_frames(
            html, silent, width=width, height=height, fps=fps,
            duration_frames=DURATION_SECONDS * fps,
        )
        if narration is None:
            silent.replace(output)
        else:
            voiced = Path(tmp) / "voiced.mp4"
            subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-i", str(silent),
                 "-i", str(narration), "-map", "0:v:0", "-map", "1:a:0",
                 "-c:v", "copy", "-c:a", "aac", "-af", "apad", "-shortest",
                 "-movflags", "+faststart", str(voiced)],
                check=True,
            )
            voiced.replace(output)
    return output
