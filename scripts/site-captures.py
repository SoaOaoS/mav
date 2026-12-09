#!/usr/bin/env python3
"""The website's screens (docs/assets/screens): real captures of Mav's demo.

Serves docs/ locally, opens the demo (docs/demo, built by
scripts/build-demo.sh) in Chromium, light and dark, and saves each screen
as WebP (2048 × 1280; the phone at 780 × 1688). Run it again when the
interface changes, then look at the notes of each screen in docs/site.js
(SCREENS): they point at places in these images.

    python3 scripts/site-captures.py            # needs playwright and Pillow
"""

from __future__ import annotations

import functools
import http.server
import io
import os
import socketserver
import sys
import threading
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets" / "screens"
SCREENS = [  # (name, the app's address, a text to scroll to)
    ("today", "#chat", ""),
    ("chat", "#chat/demo-lyon", ""),
    ("routines", "#routines", ""),
    ("watch", "#routines/watch", ""),
    ("memory", "#memory", ""),
    ("connections", "#settings/connections", "Add a connection"),
    ("model", "#settings/model", ""),
]


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def chromium(pw):
    for path in (os.environ.get("MAV_E2E_CHROMIUM"), "/opt/pw-browsers/chromium"):
        if path and Path(path).exists():
            return pw.chromium.launch(executable_path=path)
    return pw.chromium.launch()


def save(png: bytes, name: str, size: tuple[int, int]) -> None:
    im = Image.open(io.BytesIO(png)).convert("RGB").resize(size, Image.LANCZOS)
    im.save(OUT / f"{name}.webp", "WEBP", quality=76, method=6)
    print(f"{name}.webp  {(OUT / f'{name}.webp').stat().st_size // 1024} KB")


def main() -> int:
    if not (ROOT / "docs" / "demo" / "index.html").exists():
        print("site-captures: build the demo first (scripts/build-demo.sh)", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "docs")))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/demo/index.html"
    with sync_playwright() as pw:
        browser = chromium(pw)
        for theme in ("light", "dark"):
            ctx = browser.new_context(viewport={"width": 1360, "height": 850}, device_scale_factor=2,
                                      color_scheme=theme, locale="fr-FR", reduced_motion="reduce")
            page = ctx.new_page()
            for name, where, scroll in SCREENS:
                page.goto(base + where)
                page.wait_for_function("document.body.dataset.mode === 'mock'", timeout=15000)
                time.sleep(1.2)
                if scroll:
                    page.get_by_text(scroll, exact=True).first.scroll_into_view_if_needed()
                    page.get_by_text(scroll, exact=True).first.evaluate("e => e.scrollIntoView({block: 'start'})")
                    page.mouse.wheel(0, -60)
                    time.sleep(0.6)
                save(page.screenshot(), f"{name}-{theme}", (2048, 1280))
            ctx.close()
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=3,
                                      color_scheme=theme, locale="fr-FR", reduced_motion="reduce")
            page = ctx.new_page()
            page.goto(base + "#chat")
            page.wait_for_function("document.body.dataset.mode === 'mock'", timeout=15000)
            time.sleep(1.2)
            save(page.screenshot(), f"phone-{theme}", (780, 1688))
            ctx.close()
        browser.close()
    httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
