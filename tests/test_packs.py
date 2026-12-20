"""Packs: found, checked, activated by technology name or files; detectors validated before they become evidence."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import Home


def answers(**over):
    base = {"system": "orders", "goal": "Struts 1 から移行",
            "components": [{"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 1.3 / Java 8"}]}
    return {**base, **over}


def test_the_bundled_packs_are_valid(home: Home):
    result = home.cm("packs", "check")
    assert result.code == 0, result.err


def test_a_pack_is_active_for_its_technology_name_with_version_boundaries(struts_home: Home):
    out = struts_home.cm("init", "--file", "-", stdin=json.dumps(answers())).json()
    assert out["activePacks"] == ["java", "javaee", "struts1"]  # Java maps the calls behind the entries; Java EE reads web.xml

    other = answers(components=[{"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 10"}])
    struts_home.root.joinpath(".modernize/config.json").unlink()
    names = struts_home.cm("init", "--file", "-", stdin=json.dumps({**other, "components": [{**other["components"][0], "path": "legacy"}]})).json()
    # "Struts 10" is not "Struts 1", but the struts-config.xml under legacy/ still activates the pack by its files
    assert names["activePacks"] == ["java", "javaee", "struts1"]


def test_a_pack_is_active_when_only_the_files_show_it(struts_home: Home):
    spec = answers(components=[{"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": ""}])
    assert struts_home.cm("init", "--file", "-", stdin=json.dumps(spec)).json()["activePacks"] == ["java", "javaee", "struts1"]


def test_the_files_are_listed_only_as_far_as_a_pattern_needs(struts_home: Home, monkeypatch):
    from cm import packs, project

    struts_home.cm("init", "--file", "-", stdin=json.dumps(answers(components=[
        {"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 1.3"}])))
    for i in range(300):
        struts_home.file(f"legacy/orders/zz/F{i}.java", "class F {}\n")
    walked = []
    real = packs.walk

    def counting(root):
        for path in real(root):
            walked.append(path)
            yield path

    monkeypatch.setattr(packs, "walk", counting)
    active = packs.resolve(struts_home.root, project.load(struts_home.root))
    assert [p["id"] for p in active] == ["java", "javaee", "struts1"]
    assert len(walked) < 50  # the first .java file was enough; struts1 matched by its name and listed nothing


def test_no_pack_is_active_for_an_unknown_technology(home: Home):
    home.file("legacy/x/main.cob", "       IDENTIFICATION DIVISION.\n")
    spec = answers(components=[{"id": "old", "side": "legacy", "path": "legacy/x", "stack": "COBOL"}])
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).json()["activePacks"] == []
    assert "パックはありません" in home.cm("guide", "discover").out


def test_guide_prints_the_active_packs_phase_guidance(struts_home: Home):
    struts_home.cm("init", "--file", "-", stdin=json.dumps(answers()))
    text = struts_home.cm("guide", "baseline").out
    assert "Apache Struts 1" in text and "同じ内容を 2 回送信" in text


def test_init_writes_agents_md_without_touching_the_persons_text(struts_home: Home):
    struts_home.file("AGENTS.md", "# 自分のメモ\n\n大事なこと\n")
    struts_home.cm("init", "--file", "-", stdin=json.dumps(answers()))
    text = (struts_home.root / "AGENTS.md").read_text(encoding="utf-8")
    assert text.startswith("# 自分のメモ") and "大事なこと" in text
    assert "<!-- code-modernization begin -->" in text and "Apache Struts 1" in text
    assert "/legacy/orders/" in (struts_home.root / ".gitignore").read_text(encoding="utf-8")


def test_init_refuses_credentials_in_the_answers(struts_home: Home):
    spec = answers(constraints=["password=hunter2"])
    result = struts_home.cm("init", "--file", "-", stdin=json.dumps(spec))
    assert result.code == 2 and "認証情報" in result.err
    assert not (struts_home.root / ".modernize/config.json").exists()


def test_init_refuses_a_url_with_a_login(struts_home: Home):
    spec = answers(components=[{"id": "old-web", "side": "legacy", "path": "legacy/orders", "url": "http://u:p@host/app"}])
    assert struts_home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 2


def test_paths_cannot_leave_the_home(struts_home: Home):
    spec = answers(components=[{"id": "old-web", "side": "legacy", "path": "../outside"}])
    assert struts_home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 2


def test_a_local_pack_cannot_run_its_script_until_it_is_trusted(struts_home: Home):
    import shutil
    from cm.packs import BUILTIN
    shutil.copytree(BUILTIN / "pack-struts1", struts_home.root / ".github/skills/pack-struts2")
    pack = json.loads((struts_home.root / ".github/skills/pack-struts2/pack.json").read_text(encoding="utf-8"))
    pack["id"] = "struts2"
    pack["detect"] = {"stack": ["struts 2"], "files": []}
    struts_home.json_file(".github/skills/pack-struts2/pack.json", pack)
    spec = answers(components=[{"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 2"}])
    struts_home.cm("init", "--file", "-", stdin=json.dumps(spec))
    result = struts_home.cm("detect")
    assert result.code == 2 and "struts2" in result.err and "trustedPacks" in result.err


def test_a_malformed_pack_is_reported_not_fatal(home: Home):
    home.json_file(".github/skills/pack-bad/pack.json", {"schema": 1, "id": "bad", "version": "x", "side": "legacy", "title": "Bad"})
    home.file(".github/skills/pack-bad/SKILL.md", "---\nname: pack-bad\n---\n")
    result = home.cm("packs", "check")
    assert result.code == 2 and "version" in result.err


def test_a_pack_s_scripts_must_exist(home: Home):
    home.json_file(".github/skills/pack-tools/pack.json", {"schema": 1, "id": "tools", "version": "1.0.0", "side": "legacy", "title": "T",
                                                          "tools": {"detect": "scripts/detect.py", "check": "scripts/check.py"}})
    home.file(".github/skills/pack-tools/SKILL.md", "---\nname: pack-tools\n---\n")
    home.file(".github/skills/pack-tools/scripts/detect.py", "print('[]')\n")
    result = home.cm("packs", "check")
    assert result.code == 2 and "事前チェックのスクリプトがありません: scripts/check.py" in result.err


def test_a_new_side_pack_s_canary_rules_are_checked(home: Home):
    canary = {"files": ["**/*.java"], "skip": "(", "rules": [{"find": "==", "replace": "!="}, {"find": "[", "replace": "x"}]}
    home.json_file(".github/skills/pack-mut/pack.json", {"schema": 1, "id": "mut", "version": "1.0.0", "side": "target", "title": "M",
                                                        "detect": {"stack": ["mutlang"]}, "canary": canary})
    home.file(".github/skills/pack-mut/SKILL.md", "---\nname: pack-mut\n---\n")
    result = home.cm("packs", "check")
    assert result.code == 2 and "不正な正規表現があります: (" in result.err and "不正な正規表現があります: [" in result.err
    canary.update(skip="^#", rules=[{"find": "=="}])
    home.json_file(".github/skills/pack-mut/pack.json", {"schema": 1, "id": "mut", "version": "1.0.0", "side": "target", "title": "M",
                                                        "detect": {"stack": ["mutlang"]}, "canary": canary})
    result = home.cm("packs", "check")
    assert result.code == 2 and "canary.rules" in result.err


def test_the_java_pack_says_whether_the_language_server_is_there(monkeypatch):
    import importlib.util
    import shutil
    path = Path(__file__).resolve().parents[1] / "plugin/skills/pack-java/scripts/check.py"
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location("java_check", path)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    monkeypatch.setattr(shutil, "which", lambda name: "/opt/jdtls/bin/jdtls" if name == "jdtls" else None)
    row = check.jdtls_row()
    assert row["level"] == "ok" and "/opt/jdtls/bin/jdtls" in row["text"]
    monkeypatch.setattr(shutil, "which", lambda name: None)
    row = check.jdtls_row()
    assert row["level"] == "ok" and "不要" in row["text"]  # the pack does not need it: never a warning
