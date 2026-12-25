"""Observations: run a scenario against one system and record what comes back; compare two observations.

The recording is deliberately readable. Bodies are normalised (volatile values masked by the packs' declarative
rules) and stored as text, so a difference can show the lines that changed instead of two hashes.
"""

from __future__ import annotations

import codecs
import contextlib
import difflib
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import env as envfile
from . import progress, project
from .core import Problem, digest, identifier, inside, require, save, write_text
from .packs import valid_rule

METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")
ENV_NAMES = {"SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR", "PATH", "TMP", "TEMP", "TMPDIR", "USERPROFILE", "HOME", "LANG",
             "LC_ALL", "JAVA_HOME", "TZ", "SYSTEMDRIVE"}
MAX_HOPS = 10
KINDS = ("http", "batch", "browser")
ACTIONS = {"fill", "click", "select", "check", "wait"}
PROBE = Path(__file__).resolve().parents[1] / "probe" / "browser_probe.py"
HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
NOT_SETTABLE = {"host", "content-length"}  # the client owns these; setting them would only make the recording lie
URL_SAFE = "".join(chr(c) for c in range(33, 127))  # leave printable ASCII alone; percent-encode the rest


def codec(name) -> str | None:
    """Python's name for a charset (``Windows-31J`` → ``cp932``), or None when Python does not know it."""
    try:
        return codecs.lookup(name).name if isinstance(name, str) and name.strip() else None
    except LookupError:
        return None


def valid_headers(headers) -> bool:
    """Header names and values (a value may be ``{"env": NAME}``, so a token never lives in the file)."""
    return isinstance(headers, dict) and all(
        isinstance(k, str) and HEADER_NAME.fullmatch(k) and k.lower() not in NOT_SETTABLE
        and (isinstance(v, str) or (isinstance(v, dict) and set(v) == {"env"})) for k, v in headers.items())


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hand 3xx responses back to us: a redirect is something to record and compare, not something to hide."""

    def redirect_request(self, *args, **kwargs):  # noqa: D102
        return None


def validate_scenarios(cfg: dict, feature: dict, doc: dict, require_all: bool = True) -> list[dict]:
    """Shape and safety of ``scenarios.json``. Every entry of the feature must be exercised."""
    project.no_secrets(doc, "scenarios")
    items = doc.get("scenarios") if isinstance(doc, dict) else None
    require(isinstance(items, list) and items, "scenarios.json に scenarios（1 件以上）が必要です。")
    ids: set[str] = set()
    covered: set[str] = set()
    for s in items:
        key = identifier(s.get("id")).casefold()
        require(key not in ids, f"シナリオ ID が重複しています: {s['id']}")
        ids.add(key)
        require(isinstance(s.get("entries"), list) and s["entries"] and set(s["entries"]) <= set(feature["entries"]),
                f"{s['id']}: entries には、この機能の入口だけを指定してください。")
        covered |= set(s["entries"])
        require(isinstance(s.get("writes"), bool), f"{s['id']}: writes（更新を伴うかどうか）を true か false で指定してください。")
        kind = s.get("kind", "http")
        require(kind in KINDS, f"{s['id']}: kind は {'/'.join(KINDS)} のいずれかにしてください。")
        require("encoding" not in s or codec(s["encoding"]), f"{s['id']}: encoding「{s.get('encoding')}」は使える文字コードではありません（例: UTF-8、Shift_JIS、Windows-31J）。")
        require(valid_headers(s.get("headers", {})), f"{s['id']}: headers は「ヘッダー名: 値」のオブジェクトで指定してください（値は文字列か {{\"env\": \"環境変数名\"}}。Host と Content-Length は指定できません）。")
        for side in ("legacy", "target"):
            comp = project.component(cfg, s.get(side) or project.sole(cfg, side)["id"], side)
            if kind == "batch":
                require("batch" in (comp.get("commands") or {}), f"{comp['id']}: batch コマンドが登録されていません。")
            else:
                require(comp.get("url"), f"{comp['id']}: URL が config にありません。")
            if s["writes"]:
                require(comp.get("testOnly") is True and "reset" in (comp.get("commands") or {}),
                        f"{comp['id']}: 更新を伴うシナリオには testOnly と reset コマンドが必要です。")
        steps = s.get("steps")
        require(isinstance(steps, list) and steps, f"{s['id']}: steps が必要です。")
        sids = set()
        for step in steps:
            sid = identifier(step.get("id")).casefold()
            require(sid not in sids, f"{s['id']}: ステップ ID が重複しています: {step['id']}")
            sids.add(sid)
            if kind == "batch":
                require(isinstance(step.get("args", []), list) and isinstance(step.get("outputs", []), list)
                        and all(isinstance(x, str) for x in step.get("outputs", [])),
                        f"{s['id']}/{step['id']}: args と outputs（component からの相対パス）は配列で指定してください。")
                require(s["writes"], f"{s['id']}/{step['id']}: バッチはデータを更新する可能性があるため、writes: true にしてください。")
                continue
            method = step.get("method", "GET").upper()
            require(method in METHODS and isinstance(step.get("path"), str) and step["path"].startswith("/"),
                    f"{s['id']}/{step['id']}: method と、/ で始まる path が必要です。")
            require(method in ("GET", "HEAD") or s["writes"], f"{s['id']}/{step['id']}: 更新を伴う可能性のある操作は、writes: true のシナリオに含めてください。")
            require("encoding" not in step or codec(step["encoding"]), f"{s['id']}/{step['id']}: encoding「{step.get('encoding')}」は使える文字コードではありません（例: UTF-8、Shift_JIS、Windows-31J）。")
            require(valid_headers(step.get("headers", {})), f"{s['id']}/{step['id']}: headers は「ヘッダー名: 値」のオブジェクトで指定してください（値は文字列か {{\"env\": \"環境変数名\"}}。Host と Content-Length は指定できません）。")
            require(kind != "browser" or "headers" not in step, f"{s['id']}/{step['id']}: ブラウザのシナリオでは、headers はシナリオ単位で指定してください。")
            if kind == "browser":
                actions = step.get("actions", [])
                require(isinstance(actions, list) and all(isinstance(a, dict) and set(a) & ACTIONS for a in actions)
                        and isinstance(step.get("capture", []), list), f"{s['id']}/{step['id']}: actions / capture の形式が不正です。")
                require(not actions or s["writes"], f"{s['id']}/{step['id']}: ブラウザ操作はデータを更新する可能性があるため、writes: true にしてください。")
        for rule in s.get("normalize", []):
            require(valid_rule(rule), f"{s['id']}: normalize に不正な正規化ルールがあります。")
        require(isinstance(s.get("rules", []), list) and all(isinstance(r, str) for r in s.get("rules", [])), f"{s['id']}: rules は業務ルール ID の配列で指定してください。")
    require(not require_all or covered == set(feature["entries"]), f"すべての入口にシナリオが必要です。シナリオのない入口: {sorted(set(feature['entries']) - covered)}")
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


def _env() -> dict:
    """The system's own variables, plus the names in the Home's .env and the names the configuration uses."""
    keep = {k: v for k, v in os.environ.items() if k.upper() in ENV_NAMES}
    keep.update({k: os.environ[k] for k in envfile.passed if os.environ.get(k)})
    return keep


def run_process(home: Path, comp: dict, argv: list[str], what: str, timeout: int = 600) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, cwd=inside(home, comp["path"]), env=_env(), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem(f"{comp['id']}: {what} を実行できません（{exc}）") from exc


def run_command(home: Path, comp: dict, name: str, *, capture: bool = False) -> str:
    """Run a registered command (no shell, filtered environment). Used for reset and data observation."""
    argv = (comp.get("commands") or {}).get(name)
    require(argv, f"{comp['id']}: コマンド {name} が登録されていません。")
    proc = run_process(home, comp, argv, name)
    require(proc.returncode == 0, f"{comp['id']}: {name} が失敗しました（終了コード {proc.returncode}）: {proc.stderr.strip()[-200:]}")
    return proc.stdout if capture else ""


def is_up(url: str) -> bool:
    """Any HTTP answer (even 404 or 500) means the server is listening."""
    try:
        urllib.request.build_opener(NoRedirect).open(url, timeout=3).close()
    except urllib.error.HTTPError as answer:
        answer.close()
        return True
    except OSError:
        return False
    return True


@contextlib.contextmanager
def running(home: Path, cfg: dict, side: str):
    """Make sure every system of ``side`` that has a URL answers. A system that is down is started with its registered
    ``start`` command and stopped again afterwards; one that is already up is left alone."""
    procs: list[tuple[subprocess.Popen, dict]] = []
    try:
        for comp in (c for c in cfg["components"] if c["side"] == side and c.get("url")):
            if is_up(comp["url"]) or "start" not in (comp.get("commands") or {}):
                continue
            progress.step("start", f"{comp['id']} を起動")
            log = inside(home, f".modernize/state/logs/{comp['id']}.log")
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "wb") as out:
                try:
                    proc = subprocess.Popen(comp["commands"]["start"], cwd=inside(home, comp["path"]), env=_env(), stdin=subprocess.DEVNULL,
                                            stdout=out, stderr=subprocess.STDOUT)
                except OSError as exc:
                    raise Problem(f"{comp['id']}: start を実行できません（{exc}）") from exc
            procs.append((proc, comp))
            deadline = time.monotonic() + comp.get("startTimeout", 120)
            while not is_up(comp["url"]):
                require(proc.poll() is None, f"{comp['id']}: 応答する前に start が終了しました（終了コード {proc.returncode}）。ログ: {log.relative_to(home).as_posix()}")
                require(time.monotonic() < deadline, f"{comp['id']}: start から {comp.get('startTimeout', 120)} 秒待っても {comp['url']} が応答しません。ログ: {log.relative_to(home).as_posix()}")
                time.sleep(0.5)
        yield
    finally:
        for proc, _ in reversed(procs):
            stop(proc)


def stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":  # take the whole tree down: start commands often spawn a child
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()


def normal_body(raw: bytes, mime: str, charset: str | None, step: dict, rules: list[dict]) -> str:
    # the charset the server declares wins; one Python does not know falls back to the step's, then UTF-8
    name = codec(charset) or codec(step.get("encoding")) or "utf-8"
    text = raw.decode(name, errors="replace").replace("\r\n", "\n")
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
    # A legacy screen in Shift_JIS expects its form values and query in Shift_JIS too, as a browser would send them
    enc = codec(step.get("encoding")) or "utf-8"
    extra = {k: str(argument(v)) for k, v in (step.get("headers") or {}).items()}
    try:
        url = base.rstrip("/") + urllib.parse.quote(path, safe=URL_SAFE, encoding=enc)
        data, headers = None, dict(extra)
        if "json" in step:  # JSON is UTF-8 by definition, whatever the screens use
            data = json.dumps(argument(step["json"]), ensure_ascii=False).encode()
            headers.setdefault("Content-Type", "application/json")
        elif "form" in step:
            data = urllib.parse.urlencode(argument(step["form"]), doseq=True, encoding=enc).encode("ascii")
    except UnicodeEncodeError as exc:
        raise Problem(f"{step['id']}: 「{exc.object[exc.start:exc.end]}」は {step.get('encoding') or 'UTF-8'} で表せない文字です。"
                      "旧システムの画面でも入力できない文字なら、シナリオから外してください。") from None
    hops = []
    origin = urllib.parse.urlsplit(base)
    for n in range(MAX_HOPS):
        req = urllib.request.Request(url, method=method, data=data, headers=headers)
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
        require((nxt.scheme, nxt.netloc) == (origin.scheme, origin.netloc), f"{step['id']}: 別ホストへのリダイレクトは追跡しません。")
        url, method, data, headers = urllib.parse.urlunsplit(nxt), "GET", None, dict(extra)  # the scenario's headers (language, ...) still apply
    return {"hops": hops}


def store(folder: Path, tag: str, name: str, text: str) -> dict:
    write_text(folder / tag / name, text)
    return {"file": f"{tag}/{name}", "sha": digest(text.encode()), "lines": text.count("\n") + 1}


def text_of(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace").replace("\r\n", "\n")


def batch_step(home: Path, comp: dict, step: dict, rules: list[dict], folder: Path, tag: str, scenario: str) -> dict:
    """Run the registered batch command (plus this step's arguments); record exit value, output and the named output files."""
    argv = list(comp["commands"]["batch"]) + [str(argument(a)) for a in step.get("args", [])]
    proc = run_process(home, comp, argv, "batch", timeout=step.get("timeout", 600))
    result = {"kind": "batch", "exit": proc.returncode,
              "stdout": store(folder, tag, f"{scenario}/{step['id']}-stdout.txt", apply_rules(proc.stdout.replace("\r\n", "\n"), rules, "body")),
              "files": {}}
    for rel in step.get("outputs", []):
        path = inside(home, comp["path"] + "/" + rel)
        if path.is_file():
            body = apply_rules(text_of(path.read_bytes()), rules, "body")
            result["files"][rel] = store(folder, tag, f"{scenario}/{step['id']}-{digest(rel)[:8]}.txt", body)
        else:
            result["files"][rel] = None
    return result


def browser_probe(spec: dict) -> dict:
    """Drive a real browser (Playwright, in the person's own Python) and return what the page showed."""
    try:
        proc = subprocess.run([sys.executable, "-X", "utf8", str(PROBE)], input=json.dumps(spec), capture_output=True, text=True,
                              encoding="utf-8", timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem(f"ブラウザの観測を実行できません（{exc}）") from exc
    require(proc.returncode == 0, f"ブラウザの観測に失敗しました: {(proc.stderr.strip() or proc.stdout.strip())[-400:]}")
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        raise Problem("ブラウザ観測の出力が JSON ではありません。") from exc


def browser_scenario(comp: dict, scenario: dict, side: str, rules: list[dict], folder: Path, tag: str) -> dict:
    steps = []
    for st in scenario["steps"]:
        path = st.get("targetPath", st["path"]) if side == "target" else st["path"]
        steps.append({"id": st["id"], "path": path, "actions": argument(st.get("actions", [])), "capture": st.get("capture", []),
                      "wait": st.get("wait")})
    shots = folder / tag / scenario["id"]
    shots.mkdir(parents=True, exist_ok=True)
    headers = {k: str(argument(v)) for k, v in scenario.get("headers", {}).items()}
    got = browser_probe({"base": comp["url"], "steps": steps, "shots": str(shots), "headless": True, "headers": headers})
    result = {}
    for st in scenario["steps"]:
        r = got["steps"].get(st["id"])
        require(isinstance(r, dict), f"{scenario['id']}/{st['id']}: ブラウザの観測結果がありません。")
        clean = lambda t: apply_rules(t, rules, "body")  # noqa: E731
        result[st["id"]] = {"kind": "browser", "status": r.get("status"), "path": apply_rules(str(r.get("path", "")), rules, "location"),
                            "title": clean(str(r.get("title", ""))),
                            "items": {k: [clean(str(x)) for x in v] for k, v in sorted((r.get("items") or {}).items())},
                            "downloads": sorted(({"name": d["name"], "sha": d["sha"]} for d in r.get("downloads", [])), key=lambda d: d["name"]),
                            "dialogs": [clean(str(x)) for x in r.get("dialogs", [])],
                            "consoleErrors": [clean(str(x)) for x in r.get("consoleErrors", [])]}
    return result


def with_scenario_defaults(scenario: dict, step: dict) -> dict:
    """A scenario's ``encoding`` and ``headers`` hold for every step; a step can override them one by one."""
    merged = {**step, "headers": {**scenario.get("headers", {}), **step.get("headers", {})}}
    if "encoding" not in step and "encoding" in scenario:
        merged["encoding"] = scenario["encoding"]
    return merged


def capture(home: Path, cfg: dict, scenarios: list[dict], packs: list[dict], side: str, folder: Path, tag: str,
            expect_strict: bool, label: str = "") -> dict:
    """Run every scenario against ``side``. With ``expect_strict`` (the legacy side) a wrong status is an error:
    a baseline must be a behaviour we understand. On the new side it is simply recorded and compared."""
    observed: dict[str, dict] = {}
    for n, s in enumerate(scenarios, 1):
        progress.step("scenario", f"シナリオ（{label or side}）{s['id']}", n, len(scenarios))
        comp = project.component(cfg, s.get(side) or project.sole(cfg, side)["id"], side)
        rules = rules_for(packs, s, side)
        if s["writes"]:
            run_command(home, comp, "reset")
        before = json.loads(run_command(home, comp, "observe", capture=True) or "{}") if "observe" in (comp.get("commands") or {}) and s["writes"] else None
        kind = s.get("kind", "http")
        jar = http.cookiejar.CookieJar()
        steps = {}
        if kind == "browser":
            steps = browser_scenario(comp, s, side, rules, folder, tag)
        for step in s["steps"]:
            if kind == "browser":
                if expect_strict and "expect" in step:
                    got = steps[step["id"]]["status"]
                    require(got == step["expect"], f"{s['id']}/{step['id']}: 旧システムのステータスが想定と異なります（想定 {step['expect']}、実際 {got}）。")
                continue
            if kind == "batch":
                result = batch_step(home, comp, step, rules, folder, tag, s["id"])
                if expect_strict and "expect" in step:
                    require(result["exit"] == step["expect"], f"{s['id']}/{step['id']}: 旧システムの終了コードが想定と異なります（想定 {step['expect']}、実際 {result['exit']}）。")
                steps[step["id"]] = result
                continue
            result = http_step(comp["url"], with_scenario_defaults(s, step) | {"_jar": jar, "_scenario": s["id"]}, side, rules, folder, tag)
            if expect_strict and "expect" in step:
                got = result["hops"][-1 if step.get("follow") else 0]["status"]
                require(got == step["expect"], f"{s['id']}/{step['id']}: 旧システムのステータスが想定と異なります（想定 {step['expect']}、実際 {got}）。")
            steps[step["id"]] = result
        entry: dict = {"steps": steps}
        if before is not None:
            entry["data"] = {"before": before, "after": json.loads(run_command(home, comp, "observe", capture=True) or "{}")}
        observed[s["id"]] = entry
    return observed


def _body(folder: Path, ref: dict) -> list[str]:
    path = inside(folder, ref["file"])
    require(path.is_file() and digest(path.read_bytes()) == ref["sha"], f"記録済みのレスポンス本文が変更されています: {ref['file']}")
    return path.read_text(encoding="utf-8").splitlines()


def _excerpt(old_folder: Path, new_folder: Path, x: dict, y: dict) -> list[str]:
    return [line for line in difflib.unified_diff(_body(old_folder, x), _body(new_folder, y), "旧", "新", n=1, lineterm="")][2:14]


def _batch_rows(where: str, a: dict, b: dict, old_folder: Path, new_folder: Path) -> list[dict]:
    rows = []
    if a["exit"] != b["exit"]:
        rows.append({"path": f"{where}/exit", "kind": "changed", "old": a["exit"], "new": b["exit"]})
    if a["stdout"]["sha"] != b["stdout"]["sha"]:
        rows.append({"path": f"{where}/stdout", "kind": "changed", "old": f"{a['stdout']['lines']} 行", "new": f"{b['stdout']['lines']} 行",
                     "excerpt": _excerpt(old_folder, new_folder, a["stdout"], b["stdout"])})
    for rel in sorted(set(a["files"]) | set(b["files"])):
        x, y = a["files"].get(rel), b["files"].get(rel)
        if (x is None) != (y is None):
            rows.append({"path": f"{where}/file:{rel}", "kind": "changed", "old": "なし" if x is None else "あり", "new": "なし" if y is None else "あり"})
        elif x and x["sha"] != y["sha"]:
            rows.append({"path": f"{where}/file:{rel}", "kind": "changed", "old": f"{x['lines']} 行", "new": f"{y['lines']} 行",
                         "excerpt": _excerpt(old_folder, new_folder, x, y)})
    return rows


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
            if a.get("kind") != b.get("kind"):
                rows.append({"path": where + "/kind", "kind": "changed", "old": a.get("kind", "http"), "new": b.get("kind", "http")})
                continue
            if a.get("kind") == "batch":
                rows += _batch_rows(where, a, b, old_folder, new_folder)
                continue
            if a.get("kind") == "browser":
                rows += [{"path": f"{where}/{f}", "kind": "changed", "old": a[f], "new": b[f]}
                         for f in ("status", "path", "title", "items", "downloads", "dialogs", "consoleErrors") if a[f] != b[f]]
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
