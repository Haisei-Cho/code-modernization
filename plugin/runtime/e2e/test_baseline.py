"""旧システムのベースラインを期待結果とする E2E テスト（`cm e2e` が作成。編集しても、次の `cm e2e` で上書きされる）。

    python e2e/test_baseline.py            すべて
    python e2e/test_baseline.py -k F_001   1 機能だけ（-v でシナリオごとの結果）
    python -m pytest e2e                   pytest でも動く

実行と比較は `cm verify` と同じコード（runtime/）で行う。使い方と環境変数は README.md にある。
"""

import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "runtime"))

from cm import env, observe  # noqa: E402

HOME = Path(os.environ.get("E2E_HOME") or HERE.parent).resolve()  # the folder the components' paths start from
SUITE = json.loads((HERE / "suite.json").read_text(encoding="utf-8"))
OUT = HERE / "out"  # what the new system answered in the last run
MOVED = set()  # the components whose URL was given for this run


def word(text):
    return re.sub(r"\W", "_", text)


def prepare():
    env.load(HOME)
    env.passed.update(env.names(SUITE))
    with_url = [c for c in SUITE["components"] if c.get("url")]
    for c in with_url:
        url = os.environ.get("E2E_URL_" + word(c["id"]).upper()) or (os.environ.get("E2E_URL") if len(with_url) == 1 else None)
        if url and url.rstrip("/") != c["url"].rstrip("/"):
            c["url"] = url
            c["commands"].pop("start", None)  # it starts the system at the URL that was replaced
            MOVED.add(c["id"])


prepare()
_running = None


def setUpModule():  # noqa: N802
    global _running
    _running = observe.running(HOME, SUITE, "target")  # starts what is registered and does not answer; stops it afterwards
    _running.__enter__()


def tearDownModule():  # noqa: N802
    _running.__exit__(None, None, None)


def told(difference):
    """One difference as a person reads it."""
    lines = [difference["path"]]
    if difference["kind"] != "changed":
        lines.append("    " + {"missing": "新システムにありません", "extra": "新システムにだけあります"}[difference["kind"]])
    else:
        lines += [f"    旧: {difference.get('old')}", f"    新: {difference.get('new')}"]
    return "\n".join(lines + ["      " + x for x in difference.get("excerpt", [])])


def scenario_test(folder, case, scenario):
    sid = scenario["id"]

    def test(self):
        component = scenario.get("target") or SUITE["components"][0]["id"]
        if scenario["writes"] and component in MOVED and os.environ.get("E2E_ALLOW_WRITES") != "1":
            self.skipTest("URL を変えたため、データを更新するシナリオは実行しません（E2E_ALLOW_WRITES=1 で実行）")
        out = OUT / case["feature"] / sid
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        seen = observe.capture(HOME, SUITE, [scenario], SUITE["packs"], "target", out, "new", expect_strict=False)
        found = observe.differences({sid: case["expected"][sid]}, seen, folder / "observed", out)
        found = [d for d in json.loads(json.dumps(found)) if d not in case["accepted"]]
        if found:
            self.fail(f"旧システムと {len(found)} 件の差異があります。新システムの応答: {out}\n" + "\n".join(map(told, found)))

    test.__doc__ = f"{case['feature']} {case['name']} / {sid}"
    return test


def feature_tests(path):
    case = json.loads(path.read_text(encoding="utf-8"))
    tests = {}
    for scenario in case["scenarios"]:
        name = "test_" + word(scenario["id"])
        while name in tests:
            name += "_"
        tests[name] = scenario_test(path.parent, case, scenario)
    return type(word(case["feature"]), (unittest.TestCase,), {**tests, "__doc__": case["name"], "__module__": __name__})


globals().update({t.__name__: t for t in map(feature_tests, sorted((HERE / "cases").glob("*/case.json")))})

if __name__ == "__main__":
    unittest.main()
