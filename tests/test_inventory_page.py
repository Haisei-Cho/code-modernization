"""G2 on the live page: what a proposed feature reaches, and the answers, taken as `cm features confirm` and
`cm features group` take them (ADR 0020)."""

from __future__ import annotations

import json
import threading

from cm import dashboard
from conftest import Home
from test_discover import add_evidence, calls_the_dao, detected, feature_doc, feature_entry, merged  # noqa: F401
from test_intake import post
from test_live import get


def test_a_proposal_shows_what_its_entries_reach_and_the_page_answers_g2_as_the_commands_do(detected: Home):
    calls_the_dao(detected)
    assert add_evidence(detected, {"edges": [
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/OrderDao.java#update", "kind": "call"},
        {"from": "src/app/OrderDao.java#update", "to": "db:orders", "kind": "write"}]}).code == 0
    merged(detected)  # F-001 order (cancel + form, all three sources), F-002 logon (code only)
    cancel, logon = feature_entry(detected, "/order.do?method=cancel"), feature_entry(detected, "/logon.do")
    server = dashboard.make_server(detected.root, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        token = json.loads(get(base, "/api/server")[1])["token"]
        model = json.loads(get(base, "/api/model")[1])
        assert [p["id"] for p in model["proposals"]] == ["F-001", "F-002"] and model["review"] == ["F-002"]

        code, body = get(base, "/api/proposal/F-001")
        detail = json.loads(body)
        assert code == 200 and detail["version"] == model["version"] and detail["evidence"] == "triple"
        assert [e["name"] for e in detail["entries"]] == ["/order.do?method=cancel", "/order.do?method=form"]
        assert all(e["path"].endswith("struts-config.xml") and e["line"] > 0 for e in detail["entries"])
        assert detail["data"] == [{"id": "db:orders", "mode": "W", "agent": True}]  # only an agent's report reaches it
        files = {x["path"]: x["layer"] for x in detail["files"]}
        assert files["legacy/orders/src/app/OrderAction.java"] == 1 and "legacy/orders/src/app/OrderDao.java" in files
        assert detail["fileCount"] == len(detail["files"]) and detail["agentOnly"]["resources"] == 1
        assert get(base, "/api/proposal/F-404")[0] == 404

        rename = {"features": [{"name": "ログイン", "entries": [logon]}]}
        assert post(base, "/api/inventory/group", rename, None)[0] == 403                               # no token
        assert post(base, "/api/inventory/group", rename, token, Origin="http://evil.example")[0] == 403  # a foreign page
        assert post(base, "/api/inventory/confirm", {"ids": ["F-002"]}, token, Host="evil.example")[0] == 403
        assert feature_doc(detected)["features"][1]["name"] == "ログオン"

        code, done = post(base, "/api/inventory/group", rename, token, Origin=base)
        assert code == 200 and done["made"] == ["F-002"] and done["problems"] == 0
        assert feature_doc(detected)["features"][1]["name"] == "ログイン"
        code, done = post(base, "/api/inventory/confirm", {"ids": ["F-002"]}, token)
        assert code == 200 and done == {"confirmed": ["F-002"], "needsReview": []}

        # what the commands refuse, the page is refused too
        code, bad = post(base, "/api/inventory/group", {"features": [{"name": "x", "entries": [logon]}]}, token)
        assert code == 400 and "確定済み" in bad["error"]
        code, bad = post(base, "/api/inventory/group", {"exclude": [{"entries": [cancel], "reason": " "}]}, token)
        assert code == 400 and "理由" in bad["error"]
        code, bad = post(base, "/api/inventory/confirm", {"ids": ["F-404"]}, token)
        assert code == 400 and "見つかりません: F-404" in bad["error"]
        assert post(base, "/api/inventory/confirm", {"ids": []}, token)[0] == 400

        model = json.loads(get(base, "/api/model")[1])  # built again with the answers before it is sent
        assert {p["id"]: p["status"] for p in model["proposals"]} == {"F-001": "proposed", "F-002": "confirmed"}
        events = [(e["cmd"], e.get("note") or "") for e in model["events"]]
        assert ("features confirm", "ライブ画面で確定: F-002") in events
        assert ("features group", "ライブ画面でまとめ方を変更: F-002") in events
        assert "未確定の機能が 1 件" in detected.read(".modernize/state/next.json")["next"]["reason"]  # for the agent's hooks
    finally:
        server.shutdown()
        server.server_close()
