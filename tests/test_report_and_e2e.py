"""``cm report --features`` (HTML files, one page per feature) and ``cm e2e`` (the baselines as tests that run alone)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from conftest import FIXTURES, Home
from test_flow import ready, redirect  # noqa: F401 - the fixture: one confirmed feature, both systems up


def page_data(home: Home, rel: str) -> dict:
    text = (home.root / rel).read_text(encoding="utf-8")
    return json.loads(re.search(r"<script>const CM = (.*?);</script>", text, re.S)[1])


def run_suite(home: Home, *args: str, cwd=None, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-X", "utf8", str((cwd or home.root) / "e2e/test_baseline.py"), "-v", *args], capture_output=True,
                          text=True, encoding="utf-8", env={**os.environ, **env}, timeout=120)


def migrated(home: Home) -> str:
    """The feature's baseline, its new code registered and compared; returns the feature's ID."""
    fid = home.read("analysis/features.json")["features"][0]["id"]
    assert home.cm("baseline", fid).code == 0
    entries = home.read("analysis/features.json")["features"][0]["entries"]
    home.file("modernized/orders/Order.txt", "new")
    files = ["modernized/orders/Order.txt"]
    done = home.cm("migrate", fid, "--file", "-", stdin=json.dumps({"summary": "s", "files": files, "mapping": {e: files for e in entries}}))
    assert done.code in (0, 1), done.err
    return fid


# ---- the report

def test_the_report_has_a_page_per_feature_with_its_test_cases(ready: Home):  # noqa: F811
    fid = migrated(ready)
    ready.cm("verify", fid)
    done = ready.cm("report", "--features")
    assert done.code == 0, done.err
    assert (ready.root / "report/index.html").is_file() and (ready.root / "report/assets/elk.js").is_file()
    data = page_data(ready, f"report/features/{fid}.html")["data"]
    assert data["id"] == fid and data["flow"] and data["code"] and data["entries"]
    scenarios = ready.read(f"migration/{fid}/scenarios.json")["scenarios"]
    cases = data["tests"]["cases"]
    assert [c["id"] for c in cases] == [s["id"] for s in scenarios] and {c["state"] for c in cases} == {"same"}
    seen = [row for c in cases for s in c["steps"] for row in s["expect"]]
    assert ["ステータス", "302"] in seen and ["リダイレクト先", "/done.do"] in seen
    assert page_data(ready, "report/index.html")["cases"] == {fid: len(scenarios)}


def test_a_baseline_that_no_longer_holds_expects_nothing(ready: Home):  # noqa: F811
    fid = migrated(ready)
    doc = ready.read(f"migration/{fid}/scenarios.json")
    doc["scenarios"][0]["steps"][0]["path"] += "&x=1"
    ready.json_file(f"migration/{fid}/scenarios.json", doc)
    ready.cm("report", "--features")
    tests = page_data(ready, f"report/features/{fid}.html")["data"]["tests"]
    assert "無効" in tests["problem"] and all(not s["expect"] for c in tests["cases"] for s in c["steps"])


def test_text_from_the_code_cannot_leave_the_pages_script_and_old_pages_go(ready: Home):  # noqa: F811
    doc = ready.read("analysis/features.json")
    fid = doc["features"][0]["id"]
    doc["features"][0]["name"] = "</script><img src=x onerror=alert(1)>"
    ready.json_file("analysis/features.json", doc)
    assert ready.cm("report", "--features").code == 0
    ready.file("report/features/F-999.html", "old")
    assert ready.cm("report", "--features").code == 0
    text = (ready.root / f"report/features/{fid}.html").read_text(encoding="utf-8")
    assert "<img" not in text and page_data(ready, f"report/features/{fid}.html")["data"]["name"].startswith("</script>")
    assert not (ready.root / "report/features/F-999.html").exists()


@pytest.mark.parametrize(("folder", "command"), [("report", ("report", "--features")), ("e2e", ("e2e",))])
def test_a_folder_a_person_made_is_not_written_into(ready: Home, folder: str, command: tuple):  # noqa: F811
    migrated(ready)
    ready.file(f"{folder}/mine.txt", "mine")
    assert ready.cm(*command).code == 2
    assert [p.name for p in (ready.root / folder).iterdir()] == ["mine.txt"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_every_page_of_the_report_draws(ready: Home):  # noqa: F811
    fid = migrated(ready)
    ready.cm("report", "--features")
    out = ready.root / "report"
    pages = [p.relative_to(out).as_posix() for p in out.rglob("*.html")]
    got = subprocess.run(["node", str(FIXTURES.parent / "render_report.mjs"), str(out), *pages], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert got.returncode == 0, got.stderr
    drawn = json.loads(got.stdout)
    assert len(drawn) == len(pages) >= 6
    assert not [p for p, text in drawn.items() if re.search(r"undefined|\[object|NaN", text)]
    feature = drawn[f"features/{fid}.html"]
    assert "画面遷移図" in feature and "プログラム構成図" in feature and "期待結果" in feature and "/done.do" in feature
    assert fid in drawn["index.html"] and "未比較" in feature


# ---- the E2E tests

def test_the_suite_passes_on_a_system_that_answers_as_the_legacy_one_did_and_says_what_differs(ready: Home, systems):  # noqa: F811
    fid = migrated(ready)
    done = ready.cm("e2e")
    assert done.code == 0, done.err
    count = len(ready.read(f"migration/{fid}/scenarios.json")["scenarios"])
    assert done.json()["features"] == 1 and sum(done.json()["scenarios"].values()) == count
    ok = run_suite(ready)
    assert ok.returncode == 0 and f"Ran {count} test" in ok.stderr, ok.stderr
    systems[1].routes[("POST", "/order.do")] = redirect("/elsewhere.do")
    bad = run_suite(ready)
    assert bad.returncode == 1 and "/elsewhere.do" in bad.stderr and "旧: /done.do" in bad.stderr, bad.stderr


def test_the_suite_runs_without_the_plugin_or_the_home(ready: Home, tmp_path):  # noqa: F811
    migrated(ready)
    ready.cm("e2e")
    alone = tmp_path / "alone"
    shutil.copytree(ready.root / "e2e", alone / "e2e")
    shutil.copytree(ready.root / "modernized", alone / "modernized")  # where the registered commands run
    shutil.rmtree(ready.root / "e2e")
    ran = run_suite(ready, cwd=alone)
    assert ran.returncode == 0, ran.stderr


def test_an_accepted_difference_is_expected(ready: Home, systems):  # noqa: F811
    fid = migrated(ready)
    systems[1].routes[("POST", "/order.do")] = redirect("/elsewhere.do")
    assert ready.cm("verify", fid).code == 1
    ready.cm("e2e")
    assert run_suite(ready).returncode == 1  # nobody accepted it yet
    paths = [d["path"] for d in ready.read(f"migration/{fid}/result.json")["differences"]]
    assert ready.cm("accept", fid, "--file", "-", stdin=json.dumps([{"path": p, "reason": "意図した変更"} for p in paths])).code == 0
    ready.cm("e2e")
    ran = run_suite(ready)
    assert ran.returncode == 0, ran.stderr
    systems[1].routes[("POST", "/order.do")] = redirect("/third.do")
    assert run_suite(ready).returncode == 1  # another difference at the same place is not


def test_another_url_gets_no_updates_unless_a_person_says_so(ready: Home, systems):  # noqa: F811
    fid = migrated(ready)
    assert any(s["writes"] for s in ready.read(f"migration/{fid}/scenarios.json")["scenarios"])
    ready.cm("e2e")
    old = systems[0]  # answers as the baseline does
    ran = run_suite(ready, E2E_URL=old.url)
    assert ran.returncode == 0 and "skipped" in ran.stderr, ran.stderr
    ran = run_suite(ready, E2E_URL=old.url, E2E_ALLOW_WRITES="1")
    assert ran.returncode == 0 and "skipped" not in ran.stderr, ran.stderr


def test_a_feature_whose_baseline_no_longer_holds_loses_its_cases(ready: Home):  # noqa: F811
    fid = migrated(ready)
    assert ready.cm("e2e").code == 0
    doc = ready.read(f"migration/{fid}/scenarios.json")
    doc["scenarios"][0]["steps"][0]["path"] += "&x=1"
    ready.json_file(f"migration/{fid}/scenarios.json", doc)
    done = ready.cm("e2e")
    assert done.code == 2 and "ベースライン" in done.err
    assert ready.cm("e2e", "--ids", fid).code == 2


def test_the_copied_runtime_is_all_the_suite_needs():
    """observe and everything it imports is copied: an import added to one of them must be added to the list too."""
    from cm import e2e
    for name in e2e.MODULES:
        text = (e2e.RUNTIME / "cm" / f"{name}.py").read_text(encoding="utf-8")
        used = set(re.findall(r"^from \.(\w+) import", text, re.M))
        for names in re.findall(r"^from \. import (.+)$", text, re.M):
            used |= {n.split(" as ")[0].strip() for n in names.split(",")}
        assert used <= set(e2e.MODULES), name
