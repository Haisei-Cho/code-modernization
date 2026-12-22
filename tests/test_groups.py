"""Putting entries together into features: groups to start from, and one JSON that the script applies (never by hand)."""

from __future__ import annotations

import json

from cm import features
from conftest import Home
from test_output import big_home


def test_entries_are_grouped_by_where_they_sit_and_one_group_can_be_read_whole(home: Home):
    big_home(home, confirmed=False)
    inventory = home.root / "analysis/features.json"
    kept = inventory.read_bytes()
    inventory.unlink()  # before the inventory: how to split the code between the analysts
    assert home.cm("features", "groups").json()["list"][0]["features"] == 0
    inventory.write_bytes(kept)
    out = home.cm("features", "groups").json()
    assert out["by"] == "folder" and out["groups"] == 200 and out["entries"] == 2000 and len(out["list"]) == 20
    first = out["list"][0]
    assert first["entries"] == 10 and first["features"] == 10 and first["key"].startswith("legacy/big/src/area")
    one = home.cm("features", "groups", "--key", "legacy/big/src/area7").json()
    assert [e["id"] for e in one["entries"]][:2] == ["E0007", "E0207"] and one["entries"][0]["name"] == "/area7/op7"
    assert set(one) == {"key", "entries", "features", "gaps"}
    assert home.cm("features", "groups", "--key", "nowhere").code == 2
    by_url = home.cm("features", "groups", "--by", "url", "--all").json()
    assert by_url["groups"] == 200 and by_url["list"][0]["key"].startswith("/area")
    # all 200 do not fit in what one command prints: the whole list is in the file it names
    saved = json.loads((home.root / by_url["truncated"]["full"]).read_text(encoding="utf-8"))
    assert len(saved["list"]) == 200


def test_a_grouping_is_applied_by_the_script_and_keeps_every_entry_claimed(home: Home):
    big_home(home, confirmed=False)
    spec = {"features": [{"name": "注文を登録する", "entries": ["E0007", "E0207", "E0407"]}],
            "exclude": [{"entries": ["E0607"], "reason": "保守担当だけが使う画面"}]}
    home.json_file("groups.json", spec)
    out = home.cm("features", "group", "--file", str(home.root / "groups.json")).json()
    assert out["made"] == ["F-0007", "F-0607"] and out["removed"] == ["F-0207", "F-0407"] and out["features"] == 1998
    assert out["problems"] == 0
    doc = home.read("analysis/features.json")
    by_id = {f["id"]: f for f in doc["features"]}
    assert by_id["F-0007"].pop("named") == {"by": "given", "text": "注文を登録する"}  # a name given when put together
    assert by_id["F-0007"] == {"id": "F-0007", "name": "注文を登録する", "entries": ["E0007", "E0207", "E0407"],
                               "source": "derived", "evidence": "code", "status": "proposed"}
    assert by_id["F-0607"]["status"] == "excluded" and by_id["F-0607"]["reason"] == "保守担当だけが使う画面"
    assert [f["id"] for f in doc["features"]][:9] == [f"F-{i:04d}" for i in range(9)]  # where the feature was
    assert home.cm("features", "check").code == 0


def test_a_grouping_that_is_wrong_changes_nothing(home: Home):
    big_home(home, confirmed=False)
    before = (home.root / "analysis/features.json").read_bytes()
    for spec, says in (({"features": [{"name": "x", "entries": ["E9999"]}]}, "証拠にありません"),
                       ({"features": [{"name": "x", "entries": ["E0001"]}, {"name": "y", "entries": ["E0001"]}]}, "2 つの項目"),
                       ({"features": [{"entries": ["E0001"]}]}, "機能名"),
                       ({"exclude": [{"entries": ["E0001"]}]}, "理由"),
                       ({}, "features か exclude")):
        home.json_file("groups.json", spec)
        result = home.cm("features", "group", "--file", str(home.root / "groups.json"))
        assert result.code == 2 and says in result.err, (spec, result.err)
    assert (home.root / "analysis/features.json").read_bytes() == before
    doc = json.loads(before)
    doc["features"][1]["status"] = "confirmed"
    home.json_file("analysis/features.json", doc)
    home.json_file("groups.json", {"features": [{"name": "x", "entries": ["E0001", "E0002"]}]})
    result = home.cm("features", "group", "--file", str(home.root / "groups.json"))
    assert result.code == 2 and "確定済み" in result.err


def test_the_evidence_of_features_put_together_is_what_all_of_them_have():
    g = {"entries": {f"E{i}": {"module": f"a/{i}.x#run"} for i in range(4)}, "gaps": []}
    doc = {"features": [{"id": f"F-00{i}", "name": f"n{i}", "entries": [f"E{i}"], "status": "proposed", "evidence": level,
                         "source": "document" if level in ("triple", "document") else "derived",
                         **({"sources": {"document": [f"doc.md {i}"], "runtime": []}} if level != "code" else {})}
                        for i, level in enumerate(["triple", "triple", "document", "runtime"])]}
    features.regroup(g, doc, {"features": [{"name": "a", "entries": ["E0", "E1"], "evidence": "code"}]})
    assert doc["features"][0]["evidence"] == "triple" and doc["features"][0]["sources"]["document"] == ["doc.md 0", "doc.md 1"]
    features.regroup(g, doc, {"features": [{"name": "b", "entries": ["E0", "E1", "E2"], "evidence": "triple"}]})
    assert doc["features"][0]["evidence"] == "document"  # written by the script, whatever the JSON says
    features.regroup(g, doc, {"features": [{"name": "c", "entries": ["E0", "E1", "E2", "E3"]}]})
    assert [f["evidence"] for f in doc["features"]] == ["code"] and doc["features"][0]["source"] == "document"
