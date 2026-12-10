"""Sending the same inputs to the legacy and the new side, and saving what each returned.

The model writes the inputs; the runtime makes the requests and keeps the outputs, so a comparison always runs on
outputs of this run (never on files left from before a fix) and the requests can only reach the loopback URLs that
``verify serve`` started. ``inputs.json``:

    {"cases": [{"id": "F01", "title": "…", "mask": [...],
                "steps": [{"method": "POST", "path": "/Logon.do", "newPath": "/Logon",
                           "headers": {"Accept-Language": "ja-JP"}, "form": {"username": "…"}}]}]}

Each case is one request sequence with its own cookies per side; redirects are followed. The last response of each
side is saved as ``<kind>/<side>/<id>/page.html`` and its status as ``status.txt``. Both become cases of
``fresh-cases.json`` (``cases.json`` for development cases): the page compared as HTML, the status byte for byte.
"""

from __future__ import annotations

import http.cookiejar
import json
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from modernize import serve

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
METHODS = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"}
MAX_BODY = 16 * 1024 * 1024


class RecordError(Exception):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key = key
        self.values = values


def _loopback(url: object) -> str:
    if not isinstance(url, str):
        raise RecordError("record.not_served")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost"):
        raise RecordError("record.not_loopback", url=url)
    return url


def base_urls(root: Path) -> dict[str, str]:
    state = serve.load(root)
    urls = {}
    for side in serve.SIDES:
        entry = state.get(side)
        if not isinstance(entry, dict):
            raise RecordError("record.not_served")
        urls[side] = _loopback(entry.get("url"))
    return urls


def load_inputs(path: Path) -> list[dict]:
    try:
        spec = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise RecordError("record.read", path=str(path)) from error
    cases = spec.get("cases") if isinstance(spec, dict) else None
    if not isinstance(cases, list) or not cases:
        raise RecordError("record.shape", detail="cases")
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("id"), str) or not ID.fullmatch(case["id"]):
            raise RecordError("record.shape", detail=f"id {case.get('id') if isinstance(case, dict) else case!r}")
        if case["id"] in seen:
            raise RecordError("record.shape", detail=f"duplicate id {case['id']}")
        seen.add(case["id"])
        steps = case.get("steps")
        if not isinstance(steps, list) or not steps:
            raise RecordError("record.shape", detail=f"{case['id']}: steps")
        for step in steps:
            if not isinstance(step, dict):
                raise RecordError("record.shape", detail=f"{case['id']}: step")
            for key in ("path", "newPath"):
                value = step.get(key)
                if value is not None and (not isinstance(value, str) or not value.startswith("/")
                                          or value.startswith("//")):
                    raise RecordError("record.shape", detail=f"{case['id']}: {key} must start with one /")
            if not isinstance(step.get("path"), str):
                raise RecordError("record.shape", detail=f"{case['id']}: path")
            if str(step.get("method", "GET")).upper() not in METHODS:
                raise RecordError("record.shape", detail=f"{case['id']}: method")
    return cases


def _request(opener: urllib.request.OpenerDirector, base: str, step: dict, side: str) -> tuple[int, bytes]:
    path = step.get("newPath") if side == "new" and step.get("newPath") else step["path"]
    url = urllib.parse.urljoin(base, path)
    method = str(step.get("method", "GET")).upper()
    data = None
    headers = {str(k): str(v) for k, v in (step.get("headers") or {}).items()}
    if isinstance(step.get("form"), dict):
        data = urllib.parse.urlencode({str(k): str(v) for k, v in step["form"].items()}).encode()
        headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif isinstance(step.get("body"), str):
        data = step["body"].encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(request, timeout=60) as response:
            return response.status, response.read(MAX_BODY)
    except urllib.error.HTTPError as error:
        return error.code, error.read(MAX_BODY)
    except (urllib.error.URLError, OSError) as error:
        raise RecordError("record.unreachable", side=side, url=url, detail=str(error)) from error


def _opener() -> urllib.request.OpenerDirector:
    # No proxy: loopback only, and a corporate proxy must never see these requests.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                       urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def run(root: Path, folder: Path, cases: list[dict], kind: str) -> Path:
    """Run every case on both sides; returns the cases file written for ``verify compare``."""
    urls = base_urls(root)
    out = folder / kind
    if out.exists():
        shutil.rmtree(out)
    entries = []
    for case in cases:
        for side in serve.SIDES:
            opener = _opener()
            status, body = 0, b""
            for step in case["steps"]:
                status, body = _request(opener, urls[side], step, side)
            target = out / side / case["id"]
            target.mkdir(parents=True, exist_ok=True)
            (target / "page.html").write_bytes(body)
            (target / "status.txt").write_text(f"{status}\n", encoding="utf-8", newline="\n")
        title = str(case.get("title") or case["id"])
        common = {"input": case["id"], "title": title}
        entries.append({"id": f"{case['id']}-page", **common, "legacy": f"{kind}/legacy/{case['id']}/page.html",
                        "new": f"{kind}/new/{case['id']}/page.html", "mask": case.get("mask") or []})
        entries.append({"id": f"{case['id']}-status", **common, "compare": "bytes",
                        "legacy": f"{kind}/legacy/{case['id']}/status.txt",
                        "new": f"{kind}/new/{case['id']}/status.txt"})
    # Rewritten whole: an approval a person gave for earlier outputs never carries over to new ones.
    cases_file = folder / ("fresh-cases.json" if kind == "fresh" else "cases.json")
    cases_file.write_text(json.dumps({"compare": "html", "cases": entries}, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8", newline="\n")
    return cases_file
