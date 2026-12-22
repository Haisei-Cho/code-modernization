"""Progress of the long commands (verify, baseline, probe, detect): which step a run is at, for the live page, for
``cm wait`` and for the person watching the terminal.

A run is one execution of such a command. It is recorded in ``.modernize/state/runs/<run>.json`` (command, feature,
process, last heartbeat, how it ended). Every step, and a heartbeat every few seconds, goes to
``.modernize/state/progress.jsonl``; a step also goes to stderr as one line (a step that repeats quickly is said at most
every few seconds: each line costs the agent that reads it). The event log (``events.jsonl``) keeps one line per
command, as before, so the activity list and the live page's fingerprint do not move with every heartbeat.

``--background`` starts the same command in a process of its own and returns at once. ``cm wait`` follows that
process's stderr, and when it ends prints what the command printed and exits with its exit code: the agent makes one
call and gets the result, instead of reading a silent shell again and again.

Whether a process still runs is asked without touching it: OpenProcess on Windows (``os.kill`` would end the process
there), signal 0 elsewhere; and a run whose heartbeat stopped is over whatever its process id says. Nothing here fails a
command because the log could not be written.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from .core import STATE, Problem, inside, now, read, require, save

RUNS = STATE / "runs"
LOG = STATE / "progress.jsonl"
HEARTBEAT = 5.0  # seconds between heartbeats while a run is busy
SAY_EVERY = 10.0  # the same kind of step goes to stderr at most this often
SAY_BEAT = 60.0  # a "still running" line on stderr when nothing was said for this long
STALE = 60.0  # no heartbeat for this long: the run is over, whatever its process id says
POLL = 0.5
KEEP = 30  # run records kept
MAX_LOG = 1_000_000
BACKGROUND = ("verify", "baseline", "probe")
TRACKED = {*BACKGROUND, "detect"}
EXCLUSIVE = {*BACKGROUND, "migrate", "harden"}  # start systems, run the tests, change or read the new code
EXIT_TIMEOUT, EXIT_INTERRUPTED = 4, 5
RUN_PY = Path(__file__).resolve().parents[1] / "run.py"


def new_id() -> str:
    return "r-" + uuid.uuid4().hex[:8]


def clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


_append_lock = threading.Lock()


def _append(home: Path, record: dict) -> None:
    try:
        path = home / LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        with _append_lock:
            if path.exists() and path.stat().st_size > MAX_LOG:
                try:
                    os.replace(path, path.with_name("progress.1.jsonl"))  # a reader that follows it starts again at 0
                except OSError:
                    pass
            with open(path, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps({"time": now(), **record}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _load(path: Path) -> dict | None:
    """A run's record. On Windows a read fails for a moment while the run replaces the file with its next heartbeat:
    tried again, or a run that goes on would be taken for one that stopped."""
    for attempt in range(20):
        if attempt:
            time.sleep(0.01)
        try:
            data = read(path)
        except Problem:
            continue
        if data is not None or attempt:  # not there: asked once more
            return data if isinstance(data, dict) else None
    return None


def _store(path: Path, data: dict) -> None:
    try:
        save(path, data)
    except OSError:
        pass


def run_file(home: Path, run_id: str) -> Path:
    require(isinstance(run_id, str) and len(run_id) == 10 and run_id.startswith("r-") and run_id[2:].isalnum(),
            f"run の ID が不正です: {run_id!r}")
    return inside(home, RUNS / f"{run_id}.json")


class Run:
    def __init__(self, home: Path, cmd: str, feature: str | None, run_id: str | None) -> None:
        self.home, self.cmd, self.feature = home, cmd, feature
        self.id = run_id or new_id()
        self.pid = os.getpid()
        self.t0 = time.monotonic()
        self.state: dict = {"step": "start", "note": "開始"}
        self.summary: str | None = None
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.said: tuple[str | None, float] = (None, self.t0)
        self.thread: threading.Thread | None = None

    def elapsed(self) -> float:
        return time.monotonic() - self.t0

    def record(self, phase: str, **extra) -> None:
        _append(self.home, {"run": self.id, "pid": self.pid, "cmd": self.cmd, "feature": self.feature, "phase": phase, **extra})

    def say(self, text: str, key: str, force: bool = False) -> None:
        with self.lock:
            last, at = self.said
            t = time.monotonic()
            if not (force or key != last or t - at >= SAY_EVERY):
                return
            self.said = (key, t)
        head = f"[{self.cmd}{' ' + self.feature if self.feature else ''}]"
        try:
            print(f"{head} {text}（経過 {clock(self.elapsed())}）", file=sys.stderr, flush=True)
        except (OSError, ValueError):
            pass


_current: Run | None = None


def current() -> Run | None:
    return _current


def begin(home: Path, cmd: str, feature: str | None = None, run_id: str | None = None) -> Run:
    """Start recording a run. ``run_id`` is given when ``--background`` started this process; its record exists then."""
    global _current
    run = Run(home, cmd, feature, run_id)
    path = run_file(home, run.id)
    rec = _load(path) or {"run": run.id, "cmd": cmd, "feature": feature, "started": now(), "t": time.time(), "background": False}
    rec.update(pid=run.pid, beat=time.time(), state=run.state)
    _store(path, rec)
    run.record("start", step="start", note="開始")
    run.thread = threading.Thread(target=_heartbeat, args=(run,), name="cm-heartbeat", daemon=True)
    run.thread.start()
    _current = run
    prune(home, keep=run.id)
    return run


def step(key: str, note: str, i: int | None = None, n: int | None = None) -> None:
    """The run moves on to the next step (nothing when no run is being recorded: tests, the live page)."""
    run = _current
    if run is None:
        return
    count = {"i": i, "n": n} if n else {}
    with run.lock:
        run.state = {"step": key, "note": note, **count}
    run.record("step", step=key, note=note, **count)
    run.say(f"{note} {i}/{n}" if n else note, key)


def summary(text: str) -> None:
    """How the run ended, in a few words (PASS, DIFFERENCES 3, ...): the last line of ``cm wait``."""
    if _current is not None:
        _current.summary = text


def finish(code: int, error: str | None = None) -> None:
    global _current
    run, _current = _current, None
    if run is None:
        return
    run.done.set()
    if run.thread is not None:
        run.thread.join(timeout=5)
    ms = int(run.elapsed() * 1000)
    word = run.summary or ("エラー" if error else f"終了コード {code}")
    run.say(f"終了: {word}", "end", force=True)
    run.record("end", code=code, ms=ms, note=run.summary or error)
    for stream in (sys.stdout, sys.stderr):  # what the command printed is complete before the run says it ended
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
    path = run_file(run.home, run.id)
    rec = _load(path) or {"run": run.id, "cmd": run.cmd, "feature": run.feature, "pid": run.pid}
    rec["end"] = {"code": code, "time": now(), "ms": ms, **({"summary": run.summary} if run.summary else {}),
                  **({"error": error} if error else {})}
    _store(path, rec)


def _heartbeat(run: Run) -> None:
    path = run_file(run.home, run.id)
    while not run.done.wait(HEARTBEAT):
        with run.lock:
            state = dict(run.state)
        run.record("heartbeat", elapsed=int(run.elapsed()), **state)
        rec = _load(path)
        if rec is not None and "end" not in rec:
            rec.update(beat=time.time(), state=state)
            _store(path, rec)
        if time.monotonic() - run.said[1] >= SAY_BEAT:
            run.say(f"{state.get('note', '')} 実行中", "beat", force=True)


def alive(pid: object) -> bool:
    """Does a process with this id run? Asked without touching it."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: it exists, it is not ours
        try:
            code = wintypes.DWORD()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)  # signal 0 checks only; it sends nothing (unlike os.kill on Windows)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def running(rec: dict) -> bool:
    """Not ended, its heartbeat is fresh and (once it has said who it is) its process is there."""
    if "end" in rec:
        return False
    if time.time() - float(rec.get("beat") or 0) >= STALE:
        return False
    return rec.get("pid") is None or alive(rec["pid"])


def records(home: Path) -> list[dict]:
    folder = home / RUNS
    found = [_load(f) for f in folder.glob("r-*.json")] if folder.is_dir() else []
    return sorted((r for r in found if r and isinstance(r.get("run"), str)), key=lambda r: float(r.get("t") or 0))  # oldest first


def active(home: Path, own: str | None = None) -> list[dict]:
    return [r for r in records(home) if r["run"] != own and running(r)]


def view(home: Path, limit: int = 5) -> list[dict]:
    """The last runs, newest first, as the live page shows them: running (at which step), ended (how), or interrupted
    (no end, and its process is gone or its heartbeat stopped: nothing will finish it). An interrupted run is a
    request to run the command again: once that was done, it is not shown any more."""
    found, again = [], set()
    for rec in reversed(records(home)):
        what = (rec.get("cmd"), rec.get("feature"))
        if what not in again or "end" in rec or running(rec):
            found.append(rec)
        again.add(what)
    out = []
    for rec in found[:limit]:
        state, end = rec.get("state") or {}, rec.get("end")
        row = {"run": rec["run"], "cmd": rec.get("cmd"), "feature": rec.get("feature"), "started": rec.get("started"),
               "status": "ended" if end else "running" if running(rec) else "interrupted",
               **{k: state[k] for k in ("step", "note", "i", "n") if k in state}}
        if end:
            row.update(code=end.get("code"), ended=end.get("time"), ms=end.get("ms"), summary=end.get("summary") or end.get("error"))
        out.append(row)
    return out


def tail(home: Path, offset: int, most: int = 1_000_000, log: Path = LOG) -> tuple[list[tuple[dict, int]], int]:
    """The complete records of a log (the progress log unless ``log`` names another) after byte ``offset``, each with
    the offset after it, and where to go on from. A log shorter than ``offset`` was rotated: it is read from its start."""
    path = home / log
    try:
        size = path.stat().st_size
    except OSError:
        return [], 0
    if size < offset:
        offset = 0
    if size == offset:
        return [], offset
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read(min(size - offset, most))
    except OSError:
        return [], offset
    found, at = [], offset
    for line in data.split(b"\n")[:-1]:  # the last piece is an unfinished line (or nothing)
        at += len(line) + 1
        try:
            found.append((json.loads(line), at))
        except ValueError:
            continue
    return found, at


def describe(rec: dict) -> str:
    state = rec.get("state") or {}
    where = state.get("note", "")
    if state.get("n"):
        where += f" {state.get('i')}/{state['n']}"
    return f"{rec.get('cmd')} {rec.get('feature') or ''}".strip() + f"（{rec['run']}" + (f"、{where}" if where else "") + "）"


def ensure_idle(home: Path, own: str | None = None) -> None:
    """One long command at a time per Home: two would start the same systems and run the tests over each other, and a
    canary changes the new code while it runs."""
    for rec in active(home, own):
        wait_for = f"`cm wait {rec['feature']}`" if rec.get("feature") else "終わるまで"
        raise Problem(f"{describe(rec)} が実行中です。{wait_for} で終わるのを待ってから実行してください。"
                      "実行中は新コードを編集しないでください（canary が実装ファイルを一時的に変えています）。")


def mark_read(home: Path, run_id: str) -> None:
    path = run_file(home, run_id)
    rec = _load(path)
    if rec is not None and not rec.get("read"):
        rec["read"] = True
        _store(path, rec)


def prune(home: Path, keep: str | None = None) -> None:
    ended = [r for r in records(home) if r["run"] != keep and not running(r)]
    for rec in ended[:max(0, len(ended) - KEEP)]:
        for suffix in (".json", ".out", ".log"):
            try:
                (home / RUNS / f"{rec['run']}{suffix}").unlink(missing_ok=True)
            except OSError:
                pass


def _popen(argv: list[str], home: Path, out, err) -> subprocess.Popen:
    common = dict(cwd=home, stdin=subprocess.DEVNULL, stdout=out, stderr=err, close_fds=True)
    if os.name != "nt":
        return subprocess.Popen(argv, start_new_session=True, **common)
    # a console of its own and no window (DETACHED_PROCESS would give each test run a window of its own); out of the
    # shell's job when that is allowed, so closing the shell does not end the run
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    try:
        return subprocess.Popen(argv, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **common)
    except OSError:
        return subprocess.Popen(argv, creationflags=flags, **common)


def spawn(home: Path, cmd: str, feature: str, args: list[str]) -> dict:
    """Start ``cm <cmd> <feature> <args>`` in a process of its own; return at once with the run's id."""
    for rec in active(home):
        if rec.get("cmd") == cmd and rec.get("feature") == feature:
            return {"run": rec["run"], "cmd": cmd, "feature": feature, "already": True, "next": f"cm wait {feature}"}
        ensure_idle(home)
    run_id = new_id()
    path = run_file(home, run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    # written before the process starts, and by nobody else afterwards: the process adds its own id and the end
    _store(path, {"run": run_id, "cmd": cmd, "feature": feature, "pid": None, "started": now(), "t": time.time(),
                  "beat": time.time(), "background": True})
    argv = [sys.executable, "-I", "-X", "utf8", str(RUN_PY), "--home", str(home), cmd, feature, *args, "--run", run_id]
    try:
        with open(path.with_suffix(".out"), "wb") as out, open(path.with_suffix(".log"), "wb") as err:
            _popen(argv, home, out, err)
    except OSError as exc:
        path.unlink(missing_ok=True)
        raise Problem(f"バックグラウンドで実行できません（{exc}）。`--background` を付けずに実行してください。") from exc
    prune(home, keep=run_id)
    return {"run": run_id, "cmd": cmd, "feature": feature, "next": f"cm wait {feature}"}


def find(home: Path, feature: str, run_id: str | None = None) -> Path:
    if run_id:
        path = run_file(home, run_id)
        require(path.is_file(), f"run {run_id} の記録がありません。")
        return path
    mine = [r for r in records(home) if r.get("feature") == feature]
    require(mine, f"{feature} の実行記録がありません。`cm verify {feature} --background` などで開始してください。")
    return run_file(home, mine[-1]["run"])


def wait(home: Path, feature: str, run_id: str | None = None, timeout: float = 540.0) -> int:
    """Follow a run until it ends: its stderr goes to stderr as it comes, then what the command printed goes to stdout,
    and the command's exit code is returned. 4: still running when ``timeout`` ran out; 5: it stopped without ending."""
    path = find(home, feature, run_id)
    log = path.with_suffix(".log")
    seen: list[str] = []
    pos = 0
    if log.is_file():  # attaching: say where it stands, not the whole history again
        data = log.read_bytes()
        cut = data.rfind(b"\n", 0, len(data) - 1) if data.endswith(b"\n") else data.rfind(b"\n")
        pos = cut + 1 if cut >= 0 else 0
    deadline = time.monotonic() + max(0.0, timeout)

    def follow() -> None:
        nonlocal pos
        if not log.is_file():
            return
        with open(log, "rb") as f:
            f.seek(pos)
            chunk = f.read()
        end = chunk.rfind(b"\n") + 1  # whole lines only
        if end:
            text = chunk[:end].decode("utf-8", "replace")
            seen.append(text)
            sys.stderr.write(text)
            sys.stderr.flush()
            pos += end

    while True:
        rec = _load(path) or {}
        follow()
        if "end" in rec:
            follow()
            end = rec["end"]
            mark_read(home, rec["run"])  # the result is in front of the agent: a hook need not report it again
            out = path.with_suffix(".out")
            if out.is_file():
                sys.stdout.write(out.read_text(encoding="utf-8", errors="replace"))
            error = end.get("error")
            if error and not any(error in text for text in seen):
                print(error, file=sys.stderr)
            if not log.is_file():
                print(f"[{rec.get('cmd')} {feature}] 終了: {end.get('summary') or '終了コード ' + str(end.get('code'))}", file=sys.stderr)
            return int(end.get("code", 2))
        if not running(rec):
            print(f"{describe(rec)} は終了の記録がないまま止まりました（中断）。もう一度 `cm {rec.get('cmd')} {feature}` から実行してください。",
                  file=sys.stderr)
            return EXIT_INTERRUPTED
        if time.monotonic() >= deadline:
            started = rec.get("started")
            print(f"まだ実行中です: {describe(rec)}" + (f"、開始 {started}" if started else "")
                  + f"。もう一度 `cm wait {feature}` を実行してください。", file=sys.stderr)
            return EXIT_TIMEOUT
        time.sleep(POLL)
