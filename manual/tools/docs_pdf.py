"""Print the built site to one PDF: site/kitherm-docs.pdf.

    mkdocs build && python manual/tools/docs_pdf.py [site_dir] [out.pdf]

Serves the built site locally and prints its single-page version
(/print_page/, from mkdocs-print-site-plugin) with Playwright's Chromium.
In a Claude Code cloud container use the preinstalled browser:
CHROMIUM_PATH=/opt/pw-browsers/chromium (never `playwright install` there).
"""
from __future__ import annotations

import functools
import http.server
import os
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    site = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else site / "kitherm-docs.pdf"
    if not (site / "print_page" / "index.html").exists():
        sys.exit(f"{site}/print_page/ not found: run `mkdocs build` first")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    handler = functools.partial(Quiet, directory=str(site))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/print_page/"

    launch = {}
    if os.environ.get("CHROMIUM_PATH"):
        launch["executable_path"] = os.environ["CHROMIUM_PATH"]
    with sync_playwright() as p:
        browser = p.chromium.launch(**launch)
        page = browser.new_page()
        page.emulate_media(color_scheme="light")
        page.goto(url, wait_until="networkidle", timeout=180_000)
        page.wait_for_timeout(1000)             # let the print-site script lay out the TOC
        page.pdf(path=str(out), format="A4", print_background=True,
                 margin={"top": "15mm", "bottom": "15mm", "left": "12mm", "right": "12mm"})
        browser.close()
    server.shutdown()
    print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
