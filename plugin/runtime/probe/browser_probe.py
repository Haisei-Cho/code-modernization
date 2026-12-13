"""Browser probe: runs one scenario in a real browser and prints what the pages showed, as JSON.

Input (stdin): {"base", "steps": [{"id", "path", "actions", "capture", "wait"}], "shots", "headless", "headers"}.
It needs Playwright in the Python that runs it (``pip install playwright`` and ``playwright install chromium``).
Nothing here judges anything: the runtime compares the old and new recordings.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import urllib.parse


def main() -> int:
    spec = json.load(sys.stdin)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright がインストールされていません。`pip install playwright` と `playwright install chromium` を実行してください。", file=sys.stderr)
        return 1
    out: dict[str, dict] = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=spec.get("headless", True))
        # the scenario's headers (e.g. Accept-Language) go with every request the page makes
        context = browser.new_context(accept_downloads=True, locale="ja-JP", extra_http_headers=spec.get("headers") or None)
        page = context.new_page()
        dialogs: list[str] = []
        errors: list[str] = []
        downloads: list[dict] = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        def on_download(d):
            path = d.path()
            sha = hashlib.sha256(open(path, "rb").read()).hexdigest() if path else ""
            downloads.append({"name": d.suggested_filename, "sha": sha})

        page.on("download", on_download)
        for step in spec["steps"]:
            dialogs.clear(), errors.clear(), downloads.clear()
            response = page.goto(spec["base"].rstrip("/") + step["path"], wait_until="load")
            status = response.status if response else None
            for act in step.get("actions", []):
                if "fill" in act:
                    page.fill(act["fill"], str(act.get("value", "")))
                elif "select" in act:
                    page.select_option(act["select"], str(act.get("value", "")))
                elif "check" in act:
                    page.check(act["check"])
                elif "wait" in act:
                    page.wait_for_selector(act["wait"])
                elif "click" in act:
                    page.click(act["click"])
                    page.wait_for_load_state("load")
            page.wait_for_timeout(int(step.get("wait") or 200))
            items = {sel: [t.strip() for t in page.locator(sel).all_inner_texts()] for sel in step.get("capture", [])}
            u = urllib.parse.urlsplit(page.url)
            path = u.path + (("?" + u.query) if u.query else "")
            safe = re.sub(r"[^A-Za-z0-9._-]", "_", step["id"])
            try:
                page.screenshot(path=f"{spec['shots']}/{safe}.png", full_page=True)
            except Exception:  # a screenshot is a convenience, never a reason to fail
                pass
            out[step["id"]] = {"status": status, "path": path, "title": page.title(), "items": items, "downloads": list(downloads),
                               "dialogs": list(dialogs), "consoleErrors": list(errors)}
        browser.close()
    json.dump({"steps": out}, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
