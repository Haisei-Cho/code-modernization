"""Observations: run a scenario against one system and record what comes back; compare two observations.

The recording is deliberately readable. Bodies are normalised (volatile values masked by the packs' declarative
rules) and stored as text, so a difference can show the lines that changed instead of two hashes.
"""

from __future__ import annotations

import difflib
import http.cookiejar
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import project
from .core import Problem, digest, identifier, inside, require, save, write_text
from .packs import valid_rule

METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")
ENV_NAMES = {"SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR", "PATH", "TMP", "TEMP", "TMPDIR", "USERPROFILE", "HOME", "LANG",
             "LC_ALL", "JAVA_HOME", "TZ", "SYSTEMDRIVE"}
MAX_HOPS = 10


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hand 3xx responses back to us: a redirect is something to record and compare, not something to hide."""

    def redirect_request(self, *args, **kwargs):  # noqa: D102
        return None


def validate_scenarios(cfg: dict, feature: dict, doc: dict) -> list[dict]:
    """Shape and safety of ``scenarios.json``. Every entry of the feature must be exercised."""
    project.no_secrets(doc, "scenarios")
    items = doc.get("scenarios") if isinstance(doc, dict) else None
    require(isinstance(items, list) and items, "scenarios.json に scenarios が必要です。")
    ids: set[str] = set()
    covered: set[str] = set()
    for s in items:
        key = identifier(s.get("id")).casefold()
        require(key not in ids, f"シナリオ ID が重複しています: {s['id']}")
        ids.add(key)
        require(isinstance(s.get("entries"), list) and s["entries"] and set(s["entries"]) <= set(feature["entries"]),
                f"{s['id']}: entries は機能の入口の部分集合にしてください。")
        covered |= set(s["entries"])
        require(isinstance(s.get("writes"), bool), f"{s['id']}: writes（更新の有無）を true/false で明記してください。")
        for side in ("legacy", "target"):
            comp = project.component(cfg, s.get(side) or project.sole(cfg, side)["id"], side)
            require(comp.get("url"), f"{comp['id']}: URL が config にありません。")
            if s["writes"]:
                require(comp.get("testOnly") is True and "reset" in (comp.get("commands") or {}),
                        f"{comp['id']}: 更新を伴うシナリオには testOnly と reset コマンドが必要です。")
        steps = s.get("steps")
        require(isinstance(steps, list) and steps, f"{s['id']}: steps が必要です。")
        sids = set()
        for step in steps:
            sid = identifier(step.get("id")).casefold()
            require(sid not in sids, f"{s['id']}: 操作 ID が重複しています: {step['id']}")
            sids.add(sid)
            method = step.get("method", "GET").upper()
            require(method in METHODS and isinstance(step.get("path"), str) and step["path"].startswith("/"),
                    f"{s['id']}/{step['id']}: method と、/ で始まる path が必要です。")
            require(method in ("GET", "HEAD") or s["writes"], f"{s['id']}/{step['id']}: 更新の可能性がある操作は writes: true のシナリオに置いてください。")
        for rule in s.get("normalize", []):
            require(valid_rule(rule), f"{s['id']}: normalize の規則が不正です。")
    require(covered == set(feature["entries"]), f"すべての入口にシナリオが必要です。足りない入口: {sorted(set(feature['entries']) - covered)}")
    return items


def argument(value):
    """Resolve ``{"env": NAME}`` to the environment value; secrets never live in the files."""
    if isinstance(value, dict) and set(value) == {"env"}:
        require(isinstance(value["env"], str) and re.fullmatch(r"[A-Za-z_]\w*", value["env"]) and os.environ.get(value["env"]),
                f"環境変数 {value.get('env')} を設定してください。")
        return os.environ[value["env"]]
    if isinstance(value, dict):
        return {k: argument(v) for k, v in value.items()}
    if isinstance(value, list):
        return [argument(v) for v in value]
    return value


def rules_for(packs: list[dict], scenario: dict, side: str) -> list[dict]:
    rules = [r for p in packs for r in p.get("normalize", [])] + list(scenario.get("normalize", []))
    return [r for r in rules if r.get("side") in (None, side)]


def apply_rules(text: str, rules: list[dict], where: str) -> str:
    for r in rules:
        if where in r["applies"]:
            text = re.sub(r["pattern"], r["replace"], text)
    return text


def run_command(home: Path, comp: dict, name: str, *, capture: bool = False) -> str:
    """Run a registered command (no shell, filtered environment). Used for reset and data observation."""
    argv = (comp.get("commands") or {}).get(name)
    require(argv, f"{comp['id']}: コマンド {name} が登録されていません。")
    env = {k: v for k, v in os.environ.items() if k.upper() in ENV_NAMES}
    try:
        proc = subprocess.run(argv, cwd=inside(home, comp["path"]), env=env, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=600, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem(f"{comp['id']}: {name} を実行できません（{exc}）") from exc
    require(proc.returncode == 0, f"{comp['id']}: {name} が失敗しました（終了値 {proc.returncode}）: {proc.stderr.strip()[-200:]}")
    return proc.stdout if capture else ""


def normal_body(raw: bytes, mime: str, charset: str | None, step: dict, rules: list[dict]) -> str:
    text = raw.decode(charset or step.get("encoding", "utf-8"), errors="replace").replace("\r\n", "\n")
    kind = step.get("as") or ("json" if "json" in mime else "html" if "html" in mime else "text")
    if kind == "json":
        try:
            text = json.dumps(json.loads(text), ensure_ascii=False, indent=1, sort_keys=True)
        except ValueError:
            pass
    elif kind == "html":
        text = re.sub(r">\s*<", ">\n<", re.sub(r"[ \t\r\f\v]+", " ", text)).strip()
        text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return apply_rules(text, rules, "body")


def cookies(headers) -> list[dict]:
    """Cookie names and attributes (never values): a lost HttpOnly or Path is a regression, a session value is noise."""
    result = []
    for raw in headers.get_all("Set-Cookie") or []:
        parts = [p.strip() for p in raw.split(";")]
        name = parts[0].split("=", 1)[0]
        attrs = sorted(p.split("=", 1)[0].lower() + ("=" + p.split("=", 1)[1] if p.lower().startswith(("path=", "samesite=")) else "")
                       for p in parts[1:] if p)
        result.append({"name": name, "attrs": [a for a in attrs if not a.startswith(("expires", "max-age", "domain"))]})
    return sorted(result, key=lambda c: c["name"])


def http_step(base: str, step: dict, side: str, rules: list[dict], folder: Path, tag: str) -> dict:
    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPCookieProcessor(step["_jar"]))
    method = step.get("method", "GET").upper()
    path = step.get("targetPath", step["path"]) if side == "target" else step["path"]
    url = base.rstrip("/") + path
    data = headers = None
    if "json" in step:
        data, headers = json.dumps(argument(step["json"]), ensure_ascii=False).encode(), {"Content-Type": "application/json"}
    elif "form" in step:
        data = urllib.parse.urlencode(argument(step["form"]), doseq=True).encode()
    hops = []
    origin = urllib.parse.urlsplit(base)
    for n in range(MAX_HOPS):
        req = urllib.request.Request(url, method=method, data=data, headers=headers or {})
        try:
            try:
                resp = opener.open(req, timeout=30)
            except urllib.error.HTTPError as exc:
                resp = exc
            with resp:
                status, raw, head = resp.getcode(), resp.read(), resp.headers
        except OSError as exc:
            raise Problem(f"{step['id']}: {url} に接続できません（{getattr(exc, 'reason', exc)}）") from None
        location = head.get("Location")
        shown = None
        if location:
            absolute = urllib.parse.urlsplit(urllib.parse.urljoin(url, location))
            shown = apply_rules(absolute.path + (("?" + absolute.query) if absolute.query else ""), rules, "location")
        mime = head.get_content_type()
        body = normal_body(raw, mime, head.get_content_charset(), step, rules)
        name = f"{step['_scenario']}/{step['id']}-{n}.txt"
        write_text(folder / tag / name, body)
        hops.append({"status": status, "location": shown, "cookies": cookies(head), "type": mime,
                     "body": {"file": f"{tag}/{name}", "sha": digest(body.encode()), "lines": body.count("\n") + 1}})
        if not (step.get("follow") and 300 <= status < 400 and location):
            break
        nxt = urllib.parse.urlsplit(urllib.parse.urljoin(url, location))
        require((nxt.scheme, nxt.netloc) == (origin.scheme, origin.netloc), f"{step['id']}: 別ホストへのリダイレクトです。")
        url, method, data, headers = urllib.parse.urlunsplit(nxt), "GET", None, None
    return {"hops": hops}


def capture(home: Path, cfg: dict, scenarios: list[dict], packs: list[dict], side: str, folder: Path, tag: str,
            expect_strict: bool) -> dict:
    """Run every scenario against ``side``. With ``expect_strict`` (the legacy side) a wrong status is an error:
    a baseline must be a behaviour we understand. On the new side it is simply recorded and compared."""
    observed: dict[str, dict] = {}
    for s in scenarios:
        comp = project.component(cfg, s.get(side) or project.sole(cfg, side)["id"], side)
        rules = rules_for(packs, s, side)
        if s["writes"]:
            run_command(home, comp, "reset")
        before = json.loads(run_command(home, comp, "observe", capture=True) or "{}") if "observe" in (comp.get("commands") or {}) and s["writes"] else None
        jar = http.cookiejar.CookieJar()
        steps = {}
        for step in s["steps"]:
            result = http_step(comp["url"], {**step, "_jar": jar, "_scenario": s["id"]}, side, rules, folder, tag)
            if expect_strict and "expect" in step:
                got = result["hops"][-1 if step.get("follow") else 0]["status"]
                require(got == step["expect"], f"{s['id']}/{step['id']}: 旧システムのステータスが想定と違います（想定 {step['expect']}、実際 {got}）。")
            steps[step["id"]] = result
        entry: dict = {"steps": steps}
        if before is not None:
            entry["data"] = {"before": before, "after": json.loads(run_command(home, comp, "observe", capture=True) or "{}")}
        observed[s["id"]] = entry
    return observed


def _body(folder: Path, ref: dict) -> list[str]:
    path = inside(folder, ref["file"])
    require(path.is_file() and digest(path.read_bytes()) == ref["sha"], f"記録された本文が変更されています: {ref['file']}")
    return path.read_text(encoding="utf-8").splitlines()


def differences(old: dict, new: dict, old_folder: Path, new_folder: Path, path: tuple = ()) -> list[dict]:
    """Field-level differences between two observations, with the changed body lines for a body."""
    rows: list[dict] = []
    for sid in sorted(set(old) | set(new)):
        here = path + (sid,)
        if sid not in old or sid not in new:
            rows.append({"path": "/".join(here), "kind": "missing" if sid in old else "extra"})
            continue
        for step in sorted(set(old[sid].get("steps", {})) | set(new[sid].get("steps", {}))):
            a, b = old[sid]["steps"].get(step), new[sid]["steps"].get(step)
            where = "/".join(here + (step,))
            if a is None or b is None:
                rows.append({"path": where, "kind": "missing" if b is None else "extra"})
                continue
            if len(a["hops"]) != len(b["hops"]):
                rows.append({"path": where + "/hops", "kind": "changed", "old": len(a["hops"]), "new": len(b["hops"])})
            for n, (x, y) in enumerate(zip(a["hops"], b["hops"])):
                hop = f"{where}/{n}"
                for field in ("status", "location", "cookies", "type"):
                    if x[field] != y[field]:
                        rows.append({"path": f"{hop}/{field}", "kind": "changed", "old": x[field], "new": y[field]})
                if x["body"]["sha"] != y["body"]["sha"]:
                    left, right = _body(old_folder, x["body"]), _body(new_folder, y["body"])
                    excerpt = [line for line in difflib.unified_diff(left, right, "旧", "新", n=1, lineterm="")][2:14]
                    rows.append({"path": f"{hop}/body", "kind": "changed", "old": f"{x['body']['lines']} 行",
                                 "new": f"{y['body']['lines']} 行", "excerpt": excerpt})
        if old[sid].get("data") != new[sid].get("data"):
            rows.append({"path": "/".join(here + ("data",)), "kind": "changed", "old": old[sid].get("data"), "new": new[sid].get("data")})
    return rows
