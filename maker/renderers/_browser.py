"""Shared Playwright Chromium discovery & sandboxing helper for Maker renderers.

HTML still rendering, DOM auditing, and sandboxed frame rendering are delegated directly
to ``libs.motion_kit``.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from libs.motion_kit import (
    audit_html_frames,
    render_html_frames,
    render_html_still,
)


def discover_chromium_executable() -> Path | None:
    """Auto-discover an installed Playwright headless Chromium binary on macOS/Linux."""
    search_roots = (
        Path.home() / "Library" / "Caches" / "ms-playwright",
        Path.home() / ".cache" / "ms-playwright",
    )
    patterns = (
        "chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-linux/chrome",
    )
    for root in search_roots:
        if not root.exists():
            continue
        for pat in patterns:
            for candidate in sorted(root.glob(pat), reverse=True):
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return candidate
    return None


def launch_chromium(
    pw: Any,
    *,
    headless: bool = True,
    extra_args: Sequence[str] = (),
    executable_path: str | Path | None = None,
) -> Any:
    """Launch Playwright Chromium with automatic fallback to locally cached binaries."""
    kwargs: dict[str, Any] = {"headless": headless}
    if extra_args:
        kwargs["args"] = list(extra_args)
    if executable_path is not None:
        kwargs["executable_path"] = str(executable_path)
        return pw.chromium.launch(**kwargs)

    try:
        return pw.chromium.launch(**kwargs)
    except Exception:
        discovered = discover_chromium_executable()
        if discovered is None:
            raise
        kwargs["executable_path"] = str(discovered)
        return pw.chromium.launch(**kwargs)


def install_strict_sandbox(
    page: Any,
    *,
    allowed_local_roots: Sequence[str | Path] = (),
) -> None:
    """Block all external network requests and unauthorized local file:// accesses."""
    resolved_roots = [Path(r).resolve() for r in allowed_local_roots]

    def _route_handler(route: Any) -> None:
        url: str = route.request.url
        if url.startswith("data:") or url == "about:blank":
            route.continue_()
            return
        if url.startswith("file://") and resolved_roots:
            parsed = urlparse(url)
            target = Path(unquote(parsed.path)).resolve()
            for root in resolved_roots:
                try:
                    target.relative_to(root)
                    route.continue_()
                    return
                except ValueError:
                    continue
        route.abort("blockedbyclient")

    page.route("**/*", _route_handler)


render_html_frames_sandboxed = render_html_frames

__all__ = [
    "audit_html_frames",
    "discover_chromium_executable",
    "install_strict_sandbox",
    "launch_chromium",
    "render_html_frames",
    "render_html_frames_sandboxed",
    "render_html_still",
]
