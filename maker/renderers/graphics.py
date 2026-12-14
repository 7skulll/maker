"""Graphic carousel and article renderer using Jinja2, markdown-it-py, Playwright Chromium (sandboxed), and libs."""

from __future__ import annotations

import base64
import mimetypes
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markdown_it import MarkdownIt
from PIL import Image, ImageDraw, ImageFont

from libs.core import ContentCache, cache_key, write_text
from libs.image_kit import fit_text_in_box, plan_image_fit

from maker.config import Settings
from maker.contracts.plans import ArticleOutputPlan, CarouselOutputPlan, CarouselPagePlan
from maker.renderers._browser import install_strict_sandbox, launch_chromium

TEMPLATES_DIR = Path(__file__).parent / "templates"


def _to_data_uri(path: Path, mime: str | None = None) -> str:
    guessed = mime or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{guessed};base64,{b64}"


def _find_fallback_font() -> str | None:
    for candidate in (
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(candidate).exists():
            return candidate
    return None


@dataclass
class RenderedPageArtifact:
    page_id: str
    order: int
    png_path: Path
    width_px: int
    height_px: int
    dom_overflow: bool
    font_fallback_used: bool
    missing_asset: bool
    cache_hit: bool
    source_asset_ids: list[str] = field(default_factory=list)


@dataclass
class CarouselRenderResult:
    pages: list[RenderedPageArtifact]
    markdown_path: Path
    preview_html_path: Path
    source_asset_ids: list[str] = field(default_factory=list)


@dataclass
class ArticleRenderResult:
    markdown_path: Path
    html_path: Path
    source_asset_ids: list[str] = field(default_factory=list)
    missing_assets: list[str] = field(default_factory=list)


class GraphicsRenderer:
    """Renders carousel cards (PNG + MD + HTML preview) and articles (MD + HTML) with strict browser sandboxing."""

    TOOL_VERSION = "maker-graphics-renderer/1.0"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.env = Environment(
            loader=FileSystemLoader(str(TEMPLATES_DIR)),
            autoescape=select_autoescape(["html", "xml"]),
        )
        self.md = MarkdownIt("commonmark")
        self.page_cache = ContentCache(settings.cache_dir / "carousel_pages", max_total_bytes=512 * 1024 * 1024)

    def render_carousel(
        self,
        *,
        plan: CarouselOutputPlan,
        asset_paths: dict[str, Path],
        asset_hashes: dict[str, str],
        attempt_dir: Path,
        stage: str,  # "preview" | "final"
        language: str = "zh-CN",
    ) -> CarouselRenderResult:
        attempt_dir.mkdir(parents=True, exist_ok=True)
        scale = self.settings.preview_scale_factor if stage == "preview" else 1.0
        target_w = max(200, int(round(plan.width_px * scale)))
        target_h = max(200, int(round(plan.height_px * scale)))

        font_path = asset_paths.get(plan.font_asset_id) if plan.font_asset_id else None
        font_fallback_used = bool(plan.font_asset_id and (font_path is None or not font_path.exists()))
        font_data_uri = _to_data_uri(font_path, "font/ttf") if (font_path and font_path.exists()) else None
        font_hash = asset_hashes.get(plan.font_asset_id, "") if plan.font_asset_id else ""

        rendered_pages: list[RenderedPageArtifact] = []
        used_assets: list[str] = []
        if plan.font_asset_id and font_path and font_path.exists():
            used_assets.append(plan.font_asset_id)

        # Determine which pages need rendering vs cache hit
        to_render: list[tuple[CarouselPagePlan, str, Path, str | None, bool]] = []
        page_results_by_id: dict[str, RenderedPageArtifact] = {}

        for page in sorted(plan.pages, key=lambda p: p.order):
            img_path = asset_paths.get(page.asset_id) if page.asset_id else None
            missing_asset = bool(page.asset_id and (img_path is None or not img_path.exists()))
            img_hash = asset_hashes.get(page.asset_id, "") if page.asset_id else ""
            if page.asset_id and img_path and img_path.exists() and page.asset_id not in used_assets:
                used_assets.append(page.asset_id)

            ckey = cache_key(
                "carousel_page_v1",
                {
                    "page": page.model_dump(mode="json"),
                    "w": target_w,
                    "h": target_h,
                    "img_hash": img_hash,
                    "font_hash": font_hash,
                    "renderer": "playwright" if self.settings.use_playwright_renderer else "pillow",
                },
            )
            out_png = attempt_dir / f"{plan.output_id}_{stage}_{page.order:02d}_{page.page_id}.png"
            cached = self.page_cache.get(ckey)
            if cached is not None and Path(cached["path"]).exists() and not missing_asset:
                shutil.copy2(cached["path"], out_png)
                meta = cached.get("metadata") or {}
                page_results_by_id[page.page_id] = RenderedPageArtifact(
                    page_id=page.page_id,
                    order=page.order,
                    png_path=out_png,
                    width_px=target_w,
                    height_px=target_h,
                    dom_overflow=bool(meta.get("dom_overflow", False)),
                    font_fallback_used=font_fallback_used,
                    missing_asset=missing_asset,
                    cache_hit=True,
                    source_asset_ids=[page.asset_id] if page.asset_id else [],
                )
            else:
                img_uri = _to_data_uri(img_path) if (img_path and img_path.exists()) else None
                to_render.append((page, ckey, out_png, img_uri, missing_asset))

        if to_render:
            if self.settings.use_playwright_renderer:
                self._render_pages_playwright(
                    plan=plan,
                    items=to_render,
                    target_w=target_w,
                    target_h=target_h,
                    font_data_uri=font_data_uri,
                    font_fallback_used=font_fallback_used,
                    language=language,
                    results_out=page_results_by_id,
                )
            else:
                self._render_pages_pillow(
                    plan=plan,
                    items=to_render,
                    asset_paths=asset_paths,
                    target_w=target_w,
                    target_h=target_h,
                    font_path=font_path,
                    font_fallback_used=font_fallback_used,
                    results_out=page_results_by_id,
                )

        for page in sorted(plan.pages, key=lambda p: p.order):
            rendered_pages.append(page_results_by_id[page.page_id])

        # Write Markdown copy
        md_lines = [f"# {plan.output_id}\n"]
        for page in sorted(plan.pages, key=lambda p: p.order):
            md_lines.append(f"## {page.order}. {page.headline}\n")
            if page.body:
                md_lines.append(f"{page.body}\n")
            if page.footer:
                md_lines.append(f"*{page.footer}*\n")
        markdown_path = attempt_dir / f"{plan.output_id}_{stage}.md"
        write_text(markdown_path, "\n".join(md_lines))

        # Write HTML gallery preview embedding rendered PNGs as data URIs (self-contained)
        gallery_items = []
        for rp in rendered_pages:
            gallery_items.append(
                f'<div class="slide"><h3>{rp.order}. {rp.page_id}</h3>'
                f'<img src="{_to_data_uri(rp.png_path, "image/png")}" alt="{rp.page_id}" /></div>'
            )
        preview_html = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Carousel Preview</title>"
            "<style>body{font-family:sans-serif;background:#111;color:#eee;padding:24px;}"
            ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:20px;}"
            ".slide img{width:100%;border-radius:12px;display:block;}</style></head>"
            f"<body><h1>{plan.output_id} ({stage})</h1><div class='grid'>{''.join(gallery_items)}</div></body></html>"
        )
        preview_html_path = attempt_dir / f"{plan.output_id}_{stage}_preview.html"
        write_text(preview_html_path, preview_html)

        return CarouselRenderResult(
            pages=rendered_pages,
            markdown_path=markdown_path,
            preview_html_path=preview_html_path,
            source_asset_ids=used_assets,
        )

    def _render_pages_playwright(
        self,
        *,
        plan: CarouselOutputPlan,
        items: list[tuple[CarouselPagePlan, str, Path, str | None, bool]],
        target_w: int,
        target_h: int,
        font_data_uri: str | None,
        font_fallback_used: bool,
        language: str,
        results_out: dict[str, RenderedPageArtifact],
    ) -> None:
        from playwright.sync_api import sync_playwright

        default_template = self.env.get_template("card.html")
        pad_px = max(24, int(target_w * 0.06))
        gap_px = max(14, int(target_h * 0.022))
        media_h_px = int(target_h * 0.42)
        headline_px = max(20, int(target_w * 0.056))
        body_px = max(14, int(target_w * 0.032))
        meta_px = max(11, int(target_w * 0.022))

        with sync_playwright() as pw:
            browser = launch_chromium(pw, headless=True)
            try:
                context = browser.new_context(
                    viewport={"width": target_w, "height": target_h},
                    device_scale_factor=1,
                )
                page_obj = context.new_page()

                # Strict sandbox: block ALL external network and local file:// requests!
                install_strict_sandbox(page_obj)

                for page_plan, ckey, out_png, img_uri, missing_asset in items:
                    custom_tpl = TEMPLATES_DIR / f"{page_plan.template}.html"
                    template = self.env.get_template(custom_tpl.name) if custom_tpl.exists() else default_template
                    html = template.render(
                        language=language,
                        width_px=target_w,
                        height_px=target_h,
                        pad_px=pad_px,
                        gap_px=gap_px,
                        media_h_px=media_h_px,
                        headline_px=headline_px,
                        body_px=body_px,
                        meta_px=meta_px,
                        font_data_uri=font_data_uri,
                        image_data_uri=img_uri,
                        page=page_plan,
                        total_pages=len(plan.pages),
                    )
                    page_obj.set_content(html, wait_until="load")
                    dom_overflow = bool(
                        page_obj.evaluate(
                            """() => {
                                const tb = document.getElementById('text-block');
                                const bd = document.getElementById('body');
                                const root = document.getElementById('card-root');
                                const check = (el) => el && (el.scrollHeight > el.clientHeight + 2 || el.scrollWidth > el.clientWidth + 2);
                                return Boolean(check(tb) || check(bd) || check(root));
                            }"""
                        )
                    )
                    page_obj.screenshot(path=str(out_png), type="png", full_page=False)
                    if not missing_asset:
                        self.page_cache.put(ckey, out_png, metadata={"dom_overflow": dom_overflow})
                    results_out[page_plan.page_id] = RenderedPageArtifact(
                        page_id=page_plan.page_id,
                        order=page_plan.order,
                        png_path=out_png,
                        width_px=target_w,
                        height_px=target_h,
                        dom_overflow=dom_overflow,
                        font_fallback_used=font_fallback_used,
                        missing_asset=missing_asset,
                        cache_hit=False,
                        source_asset_ids=[page_plan.asset_id] if page_plan.asset_id else [],
                    )
            finally:
                browser.close()

    def _render_pages_pillow(
        self,
        *,
        plan: CarouselOutputPlan,
        items: list[tuple[CarouselPagePlan, str, Path, str | None, bool]],
        asset_paths: dict[str, Path],
        target_w: int,
        target_h: int,
        font_path: Path | None,
        font_fallback_used: bool,
        results_out: dict[str, RenderedPageArtifact],
    ) -> None:
        resolved_font = str(font_path) if (font_path and font_path.exists()) else _find_fallback_font()
        for page_plan, ckey, out_png, _img_uri, missing_asset in items:
            canvas = Image.new("RGB", (target_w, target_h), (248, 246, 241))
            draw = ImageDraw.Draw(canvas)
            pad = max(24, int(target_w * 0.06))
            y = pad

            img_path = asset_paths.get(page_plan.asset_id) if page_plan.asset_id else None
            if img_path and img_path.exists():
                box_w = target_w - 2 * pad
                box_h = int(target_h * 0.42)
                with Image.open(img_path) as im:
                    rgb = im.convert("RGB")
                    fit = plan_image_fit(rgb.size, (box_w, box_h), mode="cover")
                    cropped = rgb.crop(fit["source_box"]).resize(fit["resized_size"], Image.Resampling.LANCZOS)
                    canvas.paste(cropped, (pad + fit["offset"][0], y + fit["offset"][1]))
                y += box_h + 24

            dom_overflow = False
            if resolved_font:
                hfit = fit_text_in_box(
                    page_plan.headline,
                    resolved_font,
                    (target_w - 2 * pad, int(target_h * 0.16)),
                    min_size=14,
                    max_size=max(20, int(target_w * 0.055)),
                )
                dom_overflow = dom_overflow or (not hfit["fits"])
                hfont = ImageFont.truetype(resolved_font, hfit["font_size"])
                draw.text((pad, y), page_plan.headline, fill=(20, 33, 61), font=hfont)
                y += (hfit["ink_box"][3] - hfit["ink_box"][1]) + 24

                if page_plan.body:
                    bfit = fit_text_in_box(
                        page_plan.body,
                        resolved_font,
                        (target_w - 2 * pad, max(40, target_h - y - pad - 30)),
                        min_size=12,
                        max_size=max(16, int(target_w * 0.032)),
                    )
                    dom_overflow = dom_overflow or (not bfit["fits"])
                    bfont = ImageFont.truetype(resolved_font, bfit["font_size"])
                    draw.text((pad, y), page_plan.body, fill=(52, 58, 64), font=bfont)
            else:
                draw.text((pad, y), page_plan.headline, fill=(20, 33, 61))
                draw.text((pad, y + 30), page_plan.body, fill=(52, 58, 64))

            canvas.save(out_png, format="PNG")
            if not missing_asset:
                self.page_cache.put(ckey, out_png, metadata={"dom_overflow": dom_overflow})
            results_out[page_plan.page_id] = RenderedPageArtifact(
                page_id=page_plan.page_id,
                order=page_plan.order,
                png_path=out_png,
                width_px=target_w,
                height_px=target_h,
                dom_overflow=dom_overflow,
                font_fallback_used=font_fallback_used,
                missing_asset=missing_asset,
                cache_hit=False,
                source_asset_ids=[page_plan.asset_id] if page_plan.asset_id else [],
            )

    def render_article(
        self,
        *,
        plan: ArticleOutputPlan,
        asset_paths: dict[str, Path],
        attempt_dir: Path,
        stage: str,
        language: str = "zh-CN",
    ) -> ArticleRenderResult:
        attempt_dir.mkdir(parents=True, exist_ok=True)
        template = self.env.get_template("article.html")

        md_parts = [f"# {plan.title}\n"]
        if plan.subtitle:
            md_parts.append(f"> {plan.subtitle}\n")

        used_assets: list[str] = []
        missing_assets: list[str] = []
        template_sections: list[dict[str, Any]] = []

        for sec in sorted(plan.sections, key=lambda s: s.order):
            md_parts.append(f"## {sec.heading}\n")
            img_uri: str | None = None
            if sec.asset_id:
                p = asset_paths.get(sec.asset_id)
                if p and p.exists():
                    img_uri = _to_data_uri(p)
                    if sec.asset_id not in used_assets:
                        used_assets.append(sec.asset_id)
                    md_parts.append(f"![{sec.alt_text}](assets/{p.name})\n")
                else:
                    missing_assets.append(sec.asset_id)
            if sec.body_markdown:
                md_parts.append(f"{sec.body_markdown}\n")

            template_sections.append(
                {
                    "section_id": sec.section_id,
                    "heading": sec.heading,
                    "image_data_uri": img_uri,
                    "alt_text": sec.alt_text,
                    "body_html": self.md.render(sec.body_markdown or ""),
                }
            )

        markdown_path = attempt_dir / f"{plan.output_id}_{stage}.md"
        write_text(markdown_path, "\n".join(md_parts))

        html_text = template.render(
            language=language,
            title=plan.title,
            subtitle=plan.subtitle,
            max_width_px=plan.max_width_px,
            sections=template_sections,
        )
        html_path = attempt_dir / f"{plan.output_id}_{stage}.html"
        write_text(html_path, html_text)

        return ArticleRenderResult(
            markdown_path=markdown_path,
            html_path=html_path,
            source_asset_ids=used_assets,
            missing_assets=missing_assets,
        )
