from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from maker.renderers.leverage_demo import scene_html


def test_leverage_scene_is_seekable_and_keeps_comparison_roles():
    with sync_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).exists():
            pytest.skip("Playwright Chromium is required for scene playback")
        with playwright.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_content(scene_html())

            page.evaluate("seekFrame(36, 12)")
            initial = page.locator("#world").get_attribute("transform")
            page.evaluate("seekFrame(180, 12)")
            detail = page.locator("#world").get_attribute("transform")
            assert detail != initial
            assert page.locator("#annotations").get_by_text("负债 80").is_visible()
            assert page.locator("#annotations").get_by_text("权益 10", exact=True).is_visible()

            # Seek back after comparison; resampling at 30 fps should give the same DOM.
            detail_svg = page.locator("svg").first.inner_html()
            page.evaluate("seekFrame(312, 12)")
            assert page.locator("#world").get_attribute("transform") == initial
            assert page.locator("#comparison").is_visible()
            assert page.locator("#comparison").get_by_text("权益跌幅 50%").is_visible()
            page.evaluate("seekFrame(450, 30)")
            assert page.locator("svg").first.inner_html() == detail_svg
            assert not errors

            assert page.evaluate("""() => {
              const camera = {x: 42, y: -7, zoom: 1.5};
              const point = {x: 12, y: 3};
              const result = camera2d.unproject(camera2d.project(point, camera, viewport),
                                                  camera, viewport);
              return Math.abs(result.x - point.x) < 1e-9 &&
                     Math.abs(result.y - point.y) < 1e-9 && close.zoom > wide.zoom;
            }""")
