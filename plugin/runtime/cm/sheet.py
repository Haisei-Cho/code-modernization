"""The inventory as a workbook, so that the person who answers G2 can answer in a spreadsheet: ``cm features export``
writes it, ``cm features import`` takes the answers back (ADR 0021). It is a third place to answer G2, after the
conversation and the live page, not a fourth gate: the answers go through the same functions and checks
(``areas.edit``, ``features.regroup``, ``features.check``, ``features.confirm``), so that the same answers are refused.
They are taken all together or not at all.

A person writes in the shaded columns only: a feature's 大分類 (業務) and 中分類, its name, 確定 or 除外 (with the
reason), and, for an entry, the feature it belongs to (another feature's ID, or the name of a new one). The features are
listed by 業務 and 中分類, as an SI's 業務機能構成表 is. A workbook written before the inventory last
changed is refused, so that an answer is never given to a feature it was not about. What a person wrote is never
written over: an answered workbook is kept under another name when a new one takes its place."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import areas, describe, features, merge, sources, xlsx
from .core import Problem, digest, inside, now, read, require

FEATURES_SHEET, ENTRIES_SHEET, HOW_SHEET, META_SHEET = "機能一覧", "入口", "使い方", "_cm"
CONFIRM, EXCLUDE = "確定", "除外"
STATE = {"confirmed": "確定済み", "proposed": "案", "excluded": "除外"}
LEVEL = {"triple": "資料・実際の動作・コード", "document": "資料とコード", "runtime": "実際の動作とコード", "code": "コードのみ"}
NAMED = {"document": "機能一覧の行", "link": "リンクの文字", "title": "画面のタイトル", "comment": "コードのコメント",
         "table": "画面をまとめる表やフォルダ", "agent": "AI の提案", "given": "まとめたときの名前", "entry": "URL・コード上の名前"}
CLUE = {"id": "ID", "url": "URL", "name": "名前", "title": "画面のタイトル"}
FEATURE_ANSWERS, ENTRY_ANSWERS = [1, 2, 3, 4, 5], [2, 3]  # the columns a person writes in
SHOWN = 5  # screens, tables and entries named in one cell
HOW = [
    ["機能一覧の確認（確認ポイント G2）"],
    [""],
    ["色の付いた列だけに書いてください。書いたら `cm features import --file <このファイル>` で取り込みます。"],
    ["「機能一覧」シート: 大分類（業務）・中分類を直す / 機能名を直す / 判断に「確定」か「除外」を選ぶ（除外には理由が必要）。空欄の行は変えません。"],
    ["大分類を、ほかの行と同じ名前に書き換えるとその業務へ移り、新しい名前にすると新しい業務になります。「業務の根拠」は大分類をどこから推定したかです。"],
    ["「入口」シート: 入口をほかの機能へ移すときは、機能ID を書き換えます。新しい機能にするときは、新しい機能の名前を書きます（同じ名前の入口が 1 つの機能になります）。"],
    ["確定済みの機能は変えられません。書き出した後に機能一覧が変わった場合（画面やコマンドで答えた場合）は取り込めません。もう一度書き出してください（記入済みのブックは別の名前で残ります）。"],
    [""],
    ["「確認してほしいこと」: 一覧の行が食い違う / 根拠が 1 つだけ / 一覧にない入口、と AI の質問。「名前の出典」: 機能名をどこから取ったか。"],
    ["「データ」: C 登録・R 照会・U 更新・D 削除・X 実行・W 書き込み（種類が分からない）。読むだけのデータは件数だけを書きます。"],
]


def fingerprint(doc: dict) -> str:
    """What the answers in a workbook are about: each feature's ID, name, state, entries, 業務 (by its name) and 中分類."""
    named = doc.get("areas") or {}
    return digest([[f.get("id"), f.get("name"), f.get("status"), sorted(f.get("entries") or []), _area_name(f, named), _sub(f)]
                   for f in doc["features"]])[:16]


def _written(features_rows: list[list], entries_rows: list[list]) -> str:
    """The cells a person writes in, as one value: the same as when the workbook was written if nobody wrote."""
    def cells(rows: list[list], columns: list[int]) -> list[list[str]]:
        text = lambda r, c: xlsx._text(r[c]).replace("\r\n", "\n").strip() if c < len(r) else ""  # noqa: E731
        return sorted([text(r, 0), *(text(r, c) for c in columns)] for r in rows[1:] if text(r, 0))  # it may have been sorted

    return digest([cells(features_rows, FEATURE_ANSWERS), cells(entries_rows, ENTRY_ANSWERS)])[:16]


def _asks(f: dict, notes: list[str]) -> str:
    said = [a.get("text", "") for a in f.get("asks") or [] if isinstance(a, dict)]
    if f.get("unused"):
        said.append(f"{f['unused']}。使っていなければ「除外」にしてください。")
    return "\n".join([x for x in said if x] + [f"AI: {q}" for q in notes])


def _sub(f: dict) -> str:
    return (f.get("sub") or {}).get("key", "")


def _area_name(f: dict, named: dict) -> str:
    key = (f.get("area") or {}).get("key", "")
    return (named.get(key) or {}).get("name", key)


def _made_of(f: dict) -> str:
    """What was put into the feature, by kind: 「画面のない操作 3」 and the names of the first ones."""
    parts = f.get("parts") or []
    out = []
    for kind, word in merge.KINDS.items():
        those = [p["name"] for p in parts if p.get("kind") == kind]
        if those:
            out.append(f"\n{word} {len(those)}: " + "、".join(those[:SHOWN]) + (" ほか" if len(those) > SHOWN else ""))
    return "".join(out)


def _feature_row(g: dict, f: dict, names: dict, areas_named: dict) -> list[str]:
    entries = [i for i in f.get("entries") or [] if i in g["entries"]]
    said = {k: [] for k in ("summary", "question")}
    screens: list[str] = []
    for i in entries:
        texts = describe.texts(g, i)
        for k in said:
            said[k] += [x["text"] for x in texts.get(k, []) if x["text"] not in said[k]]
        screens += [x["text"] for x in texts.get("title", []) if x["text"] not in screens]
    data = describe.crud(g, features.closure(g, entries)[0]) if entries else {}
    changed = [f"{r.removeprefix('db:')}（{names[r]['text']}）{c}" if r in names else f"{r.removeprefix('db:')} {c}"
               for r, c in data.items() if set(c) & set("CUDXW")]
    read_only = sum(1 for c in data.values() if not set(c) & set("CUDXW"))
    named = f.get("named") or {"by": "entry"}
    clues = ["、".join(f"{CLUE.get(k, k)}: {v}" for k, v in (c.get("how") or {}).items()) for c in f.get("clues") or []]
    level = "そろった（" + "／".join(clues) + "）" if features.settled(f) and clues else LEVEL.get(f.get("evidence"), "")
    area = f.get("area") or {}
    return [f["id"], _area_name(f, areas_named), _sub(f), f["name"], "", "",
            "未使用の候補" if f.get("unused") and f.get("status") == "proposed" else STATE.get(f.get("status"), f.get("status")),
            level, _asks(f, said["question"]),
            areas.WORDS.get(area.get("by", "none"), "") + (f"（{area['why']}）" if area.get("why") else ""),
            NAMED.get(named.get("by"), named.get("by", "")) + (f"（{named['where']}）" if named.get("where") else ""),
            "\n".join(said["summary"]), "\n".join(screens[:SHOWN]) + (f"\nほか {len(screens) - SHOWN} 画面" if len(screens) > SHOWN else ""),
            "\n".join(changed[:SHOWN * 2] + ([f"ほか {len(changed) - SHOWN * 2} 件"] if len(changed) > SHOWN * 2 else [])
                      + ([f"読むだけ {read_only} 件"] if read_only else [])),
            f"{len(entries)} 件: " + "、".join(features.label(g["entries"][i]) or i for i in entries[:SHOWN])
            + (" ほか" if len(entries) > SHOWN else "") + _made_of(f)]


def _set_aside(path: Path) -> str | None:
    """Before a workbook is written at ``path``: what is there must be a workbook of ours (never a document of the
    project), and one a person wrote in is kept under another name. Returns that name."""
    if not path.exists():
        return None
    try:
        book = _sheets(path)
    except Problem:
        book = {}
    require(all(n in book for n in (FEATURES_SHEET, ENTRIES_SHEET, META_SHEET)),
            f"{path.name} は `cm features export` で書き出したブックではないため、上書きしません。--file で別の名前を指定してください。")
    meta = {r[0]: r[1] for r in book[META_SHEET] if len(r) > 1}
    if meta.get("answers") == _written(book[FEATURES_SHEET], book[ENTRIES_SHEET]):
        return None
    stamp, n = datetime.now().strftime("%Y%m%d-%H%M%S"), 1
    kept = path.with_name(f"{path.stem}-answered-{stamp}{path.suffix}")
    while kept.exists():
        n += 1
        kept = path.with_name(f"{path.stem}-answered-{stamp}-{n}{path.suffix}")
    path.rename(kept)
    return kept.name


def export(home: Path, path: Path) -> dict:
    """Write the inventory as a workbook to answer G2 in. Returns what was written, and the name an answered workbook
    that was there is ``kept`` under."""
    doc, g = features.load(home), features.graph(home)
    names = describe.table_names(g, read(inside(home, sources.SOURCES / "documents.json")) or {})
    rows = [["機能ID", "大分類（業務）", "中分類", "機能名", "判断", "除外の理由", "状態", "根拠", "確認してほしいこと", "業務の根拠",
             "名前の出典", "AI の説明", "画面", "データ", "入口"]]
    named = doc.get("areas") or {}
    rank = {a["key"]: n for n, a in enumerate(areas.summary(doc))}
    listed = sorted(doc["features"], key=lambda f: ("unused" in f, rank.get((f.get("area") or {}).get("key"), len(rank)),
                                                    _sub(f) == "", _sub(f), f["id"]))
    rows += [_feature_row(g, f, names, named) for f in listed]
    entries = [["入口ID", "入口", "機能ID", "新しい機能の名前", "いまの機能名", "画面の文字", "定義の場所"]]
    for f in doc["features"]:
        for i in f.get("entries") or []:
            e = g["entries"].get(i) or {}
            words = list(dict.fromkeys(x["text"] for k in ("link", "leads") for x in describe.texts(g, i).get(k, []))) if e else []
            entries.append([i, features.label(e) or i if e else i, f["id"], "", f["name"], "、".join(words[:3]),
                            f"{e.get('path')}:{e.get('line')}" if e.get("path") else ""])
    sheets = [
        {"name": FEATURES_SHEET, "rows": rows, "widths": [9, 18, 16, 28, 8, 20, 9, 22, 40, 30, 26, 40, 26, 30, 40],
         "answers": FEATURE_ANSWERS, "choices": {4: [CONFIRM, EXCLUDE]}},
        {"name": ENTRIES_SHEET, "rows": entries, "widths": [14, 44, 10, 22, 28, 28, 40], "answers": ENTRY_ANSWERS},
        {"name": HOW_SHEET, "rows": HOW, "widths": [120], "header": False},
        {"name": META_SHEET, "rows": [["fingerprint", fingerprint(doc)], ["exported", now()], ["answers", _written(rows, entries)]],
         "header": False, "hidden": True},
    ]
    try:
        kept = _set_aside(path)
        xlsx.write(path, sheets)
    except PermissionError:
        require(False, f"{path.name} に書き込めません。ブックを開いているプログラムを閉じてから、もう一度書き出してください。")
    return {"file": str(path), "features": len(rows) - 1, "entries": len(entries) - 1,
            "review": len(features.pending_review(doc)), **({"kept": kept} if kept else {})}


def _sheets(path: Path) -> dict[str, list[list[str]]]:
    require(path.is_file(), f"ファイルがありません: {path}")
    out: dict[str, list[list[str]]] = {}
    try:
        for sheet, _, cells in sources._xlsx_rows(path):
            out.setdefault(sheet, []).append([str(c).strip() for c in cells])
    except Exception as exc:  # noqa: BLE001 - any broken workbook is the same answer to the person
        require(False, f"ブックを読めません: {path.name}（{exc}）")
    return out


def answers(home: Path, path: Path) -> dict:
    """The answers in a workbook as ``cm features group`` and ``cm features confirm`` take them: ``{"group": spec or
    None, "confirm": [an entry of each feature to confirm]}``. Refused as a whole if anything in it is wrong."""
    book = _sheets(path)
    for name in (FEATURES_SHEET, ENTRIES_SHEET, META_SHEET):
        require(name in book, f"「{name}」シートがありません。`cm features export` で書き出したブックを使ってください。")
    doc = features.load(home)
    meta = {r[0]: r[1] for r in book[META_SHEET] if len(r) > 1}
    require(meta.get("fingerprint") == fingerprint(doc),
            "書き出した後に機能一覧が変わりました（画面やコマンドで答えた場合など）。もう一度書き出して、そちらに記入してください（このブックは別の名前で残ります）。")
    by_id = {f["id"]: f for f in doc["features"]}
    named = doc.get("areas") or {}
    said: dict[str, tuple[str, str, str]] = {}
    moves: dict[tuple[str, str], list[str]] = {}
    for r in book[FEATURES_SHEET][1:]:
        r = r + [""] * (6 - len(r))
        if not r[0]:
            continue
        require(r[0] in by_id, f"「{FEATURES_SHEET}」の機能ID {r[0]} が機能一覧にありません。")
        require(r[4] in ("", CONFIRM, EXCLUDE), f"{r[0]}: 判断は「{CONFIRM}」「{EXCLUDE}」か空欄にしてください（{r[4]}）。")
        said[r[0]] = (r[3] or by_id[r[0]]["name"], r[4], r[5])
        f = by_id[r[0]]
        area, sub = r[1] or _area_name(f, named), r[2]
        if area != _area_name(f, named) or sub != _sub(f):
            moves.setdefault((area, sub), []).append(r[0])
    holder = {i: f["id"] for f in doc["features"] for i in f.get("entries") or []}
    target: dict[str, tuple[str, str]] = {}
    for r in book[ENTRIES_SHEET][1:]:
        r = r + [""] * (4 - len(r))
        if not r[0]:
            continue
        require(r[0] in holder, f"「{ENTRIES_SHEET}」の入口ID {r[0]} が機能一覧にありません。")
        if r[3]:
            target[r[0]] = ("new", r[3])
        else:
            require(r[2] in by_id, f"入口 {r[0]} の機能ID {r[2] or '（空欄）'} が機能一覧にありません。新しい機能にするなら「新しい機能の名前」に書いてください。")
            target[r[0]] = ("id", r[2])
    members: dict[tuple[str, str], list[str]] = {}
    for i in holder:  # in the order of the inventory
        members.setdefault(target.get(i, ("id", holder[i])), []).append(i)
    group, exclude, confirm = [], [], []
    for f in doc["features"]:
        now_in = members.get(("id", f["id"]), [])
        name, decision, reason = said.get(f["id"], (f["name"], "", ""))
        moved = set(now_in) != set(f.get("entries") or [])
        renamed = name != f["name"]
        if f["status"] != "proposed":  # decided: only the same decision again
            require(not moved and not renamed and decision in ("", {"confirmed": CONFIRM, "excluded": EXCLUDE}[f["status"]]),
                    f"{f['id']}: {STATE[f['status']]}の機能は変えられません（名前・入口・判断）。")
            continue
        if not now_in:
            continue  # every entry went elsewhere
        if decision == EXCLUDE:
            require(reason, f"{f['id']}: 除外の理由を書いてください。")
            exclude.append({"entries": now_in, "reason": reason})
            continue
        if moved or renamed:
            group.append({"name": name, "entries": now_in})
        if decision == CONFIRM:
            confirm.append(now_in[0])
    group += [{"name": key[1], "entries": ids} for key, ids in members.items() if key[0] == "new"]
    spec = {k: v for k, v in (("features", group), ("exclude", exclude)) if v} or None
    moved = {"move": [{"ids": ids, "area": a, "sub": s} for (a, s), ids in moves.items()]} if moves else None
    return {"group": spec, "confirm": confirm, "areas": moved}


def apply(home: Path, path: Path) -> dict:
    """Take the answers of a workbook: move features between 業務, put entries together and exclude as it says, then
    confirm. Saved once, when all of it is accepted: nothing is taken from a workbook that is refused. Returns what
    changed."""
    todo = answers(home, path)
    out: dict = {"grouped": None, "confirmed": []}
    doc, g = features.load(home), features.graph(home)
    if todo["areas"]:  # by the IDs the workbook was written with: before entries are put together
        out["areas"] = areas.edit(doc, todo["areas"])
    if todo["group"]:
        out["grouped"] = features.regroup(g, doc, todo["group"])
    problems = features.check(home, doc, g)
    require(not (problems and todo["confirm"]), "取り込むと機能一覧に問題が残るため、確定できません（何も取り込んでいません）: " + (problems[0] if problems else ""))
    if out["grouped"]:
        out["grouped"] |= {"problems": len(problems), **({"firstProblems": problems[:5]} if problems else {})}
    if todo["confirm"]:
        holder = {i: f["id"] for f in doc["features"] for i in f.get("entries") or []}
        out["confirmed"] = features.confirm(doc, sorted({holder[i] for i in todo["confirm"]}), False)
    if any(todo.values()):
        features.save_doc(home, doc)
    out["needsReview"] = [f["id"] for f in features.pending_review(doc)]
    return out
