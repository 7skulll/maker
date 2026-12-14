"""Visual theme packs (editorial_dark, clean_light) and semantic CSS token export for Maker.

Mathematical primitives (WCAG contrast, responsive type scale, CSS variable export) are
delegated directly to ``libs.motion_kit``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from libs.motion_kit import (
    check_contrast_ratio,
    export_theme_css_vars,
    resolve_type_scale,
)


@dataclass(frozen=True)
class MotionEnvelope:
    """Default motion pacing rhythm for a visual theme."""

    enter_frames: int = 18
    stagger_frames: int = 4
    hold_ratio: float = 0.65
    easing: str = "ease_out_cubic"


@dataclass(frozen=True)
class ThemePack:
    """Maker-level brand/visual style bundle (Radix-inspired semantic tokens)."""

    theme_id: str
    display_name: str
    description: str
    tokens: dict[str, str]
    motion: MotionEnvelope = field(default_factory=MotionEnvelope)
    grain_opacity: float = 0.035


THEME_PACKS: dict[str, ThemePack] = {
    "editorial_dark": ThemePack(
        theme_id="editorial_dark",
        display_name="Editorial Dark",
        description="B站财经/科普深色编辑风：深海炭底、暖金强调、青蓝数据线与高可读米白正文。",
        tokens={
            "bg": "#0B0F17",
            "bg-elevated": "#131A26",
            "surface": "#182232",
            "surface-subtle": "#1E2A3D",
            "border": "#2A3950",
            "text": "#F1F5F9",
            "text-muted": "#94A3B8",
            "accent": "#F59E0B",
            "accent-soft": "#FDE68A",
            "secondary": "#38BDF8",
            "positive": "#34D399",
            "danger": "#FB7185",
            "font-sans": "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', 'Helvetica Neue', sans-serif",
            "font-mono": "'JetBrains Mono', 'SF Mono', 'Menlo', monospace",
            "radius-md": "14px",
            "radius-lg": "22px",
        },
        motion=MotionEnvelope(enter_frames=18, stagger_frames=4, hold_ratio=0.65, easing="ease_out_cubic"),
        grain_opacity=0.04,
    ),
    "clean_light": ThemePack(
        theme_id="clean_light",
        display_name="Clean Light",
        description="浅色极简信息图风：暖纸白底、深墨正文、国际蓝主色与克制边框。",
        tokens={
            "bg": "#F8F7F4",
            "bg-elevated": "#FFFFFF",
            "surface": "#FFFFFF",
            "surface-subtle": "#EFECE6",
            "border": "#DCD6CB",
            "text": "#111827",
            "text-muted": "#4B5563",
            "accent": "#2563EB",
            "accent-soft": "#DBEAFE",
            "secondary": "#0D9488",
            "positive": "#059669",
            "danger": "#DC2626",
            "font-sans": "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', 'Helvetica Neue', sans-serif",
            "font-mono": "'JetBrains Mono', 'SF Mono', 'Menlo', monospace",
            "radius-md": "14px",
            "radius-lg": "22px",
        },
        motion=MotionEnvelope(enter_frames=16, stagger_frames=4, hold_ratio=0.65, easing="ease_out_cubic"),
        grain_opacity=0.02,
    ),
}


def list_themes() -> list[dict[str, Any]]:
    """Return metadata and WCAG primary text contrast checks for all built-in themes."""
    result: list[dict[str, Any]] = []
    for pack in THEME_PACKS.values():
        contrast = check_contrast_ratio(pack.tokens["text"], pack.tokens["bg"])
        result.append(
            {
                "theme_id": pack.theme_id,
                "display_name": pack.display_name,
                "description": pack.description,
                "primary_contrast": contrast,
                "grain_opacity": pack.grain_opacity,
            }
        )
    return result


def get_theme(theme_id: str) -> ThemePack:
    """Resolve a theme pack by ID, raising KeyError if unknown."""
    if theme_id not in THEME_PACKS:
        available = ", ".join(sorted(THEME_PACKS))
        raise KeyError(f"Unknown theme_id {theme_id!r}; available: {available}")
    return THEME_PACKS[theme_id]


def export_theme_css(
    theme_id: str,
    *,
    width: int = 1280,
    height: int = 720,
    prefix: str = "theme",
) -> str:
    """Serialize a theme pack + responsive type scale into a ``:root`` CSS variable block."""
    pack = get_theme(theme_id)
    scale = resolve_type_scale(width, height)
    merged_tokens: dict[str, Any] = dict(pack.tokens)
    merged_tokens["fs"] = {role: f"{px}px" for role, px in scale.items()}
    merged_tokens["grain-opacity"] = pack.grain_opacity
    return export_theme_css_vars(merged_tokens, prefix=prefix)


__all__ = [
    "THEME_PACKS",
    "MotionEnvelope",
    "ThemePack",
    "check_contrast_ratio",
    "export_theme_css",
    "get_theme",
    "list_themes",
    "resolve_type_scale",
]
