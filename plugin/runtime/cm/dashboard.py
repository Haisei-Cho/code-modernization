"""The live page: ``cm serve`` shows progress, proof and activity, read from the files on disk (never from memory).

On 127.0.0.1 only, and it answers only to a Host that is the machine itself (a page on another site cannot read it through DNS
rebinding). Everything the page draws from the model goes in as text, never as markup. The page is read-only except for the intake
form (gate G1): its two POST routes need the per-run token, a local Origin and a JSON body, and they only write what ``cm init`` writes.
"""

from __future__ import annotations

import hmac
import json
import secrets
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import core, flow, guard, intake, observe, project, status
from .core import CONFIG, inside, read

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


def feature_detail(home: Path, fid: str) -> dict:
    base = flow.folder(home, fid)
    result, probe, tests = read(base / flow.RESULT), read(base / "probe.json"), None
    detail: dict = {"differences": [], "probe": None, "tests": {}}
    if result:
        detail["verdict"] = result["verdict"]
        detail["tests"] = result.get("tests") or {}
        detail["warnings"] = result.get("warnings", [])
        for d in result["differences"][:8]:
            detail["differences"].append({k: (str(v)[:200] if k in ("old", "new") else v) for k, v in d.items() if k in ("path", "kind", "old", "new", "excerpt")})
        detail["differenceCount"] = len(result["differences"])
        accepted = read(base / flow.ACCEPTANCE)
        detail["accepted"] = bool(accepted and accepted["result"] == core.digest(result))
    if probe:
        detail["probe"] = {"steps": probe["steps"], "differences": len(probe["differences"]), "time": probe["time"]}
    return detail


def build_model(home: Path, up_cache: dict | None = None) -> dict:
    m = status.model(home)
    for r in m["features"]:
        r["detail_ext"] = feature_detail(home, r["id"])
    systems = []
    if inside(home, CONFIG).exists():
        cfg = project.load(home)
        for c in cfg["components"]:
            if not c.get("url"):
                continue
            hit = (up_cache or {}).get(c["id"])
            if hit and time.monotonic() - hit[0] < 4:
                up = hit[1]
            else:
                up = observe.is_up(c["url"])
                if up_cache is not None:
                    up_cache[c["id"]] = (time.monotonic(), up)
            systems.append({"id": c["id"], "side": c["side"], "url": c["url"], "up": up})
        m["goal"] = cfg.get("goal", "")
        m["seal"] = guard.check(home, cfg)["state"] if (inside(home, guard.SEAL)).exists() else "unsealed"
    m["systems"] = systems
    m["assessment"] = read(inside(home, "analysis/assessment.json"))
    m["doctor"] = read(inside(home, core.STATE / "doctor.json"))
    m["events"] = core.events(home, 40)[::-1]
    m["generatedAt"] = core.now()
    m["version"] = core.digest({k: v for k, v in m.items() if k != "generatedAt"})[:12]
    return m


def make_server(home: Path, port: int = 8765) -> ThreadingHTTPServer:
    cache: dict = {}
    token = secrets.token_urlsafe(24)
    lock = threading.Lock()
    write_lock = threading.Lock()
    memo: dict = {"at": 0.0, "body": b""}

    class Handler(BaseHTTPRequestHandler):
        server_version = "cm-live"

        def log_message(self, *args):  # noqa: D102
            pass

        def _send(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(body)

        def _local(self) -> bool:
            host = self.headers.get("Host") or ""
            host = "[::1]" if host.startswith("[") else host.rsplit(":", 1)[0]
            return host in LOCAL_HOSTS

        def _json(self, code: int, data) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_POST(self):  # noqa: N802
            path = urllib.parse.urlsplit(self.path).path
            origin = self.headers.get("Origin")
            same = origin is None or (urllib.parse.urlsplit(origin).hostname in LOCAL_HOSTS | {"::1"} and urllib.parse.urlsplit(origin).port == self.server.server_port)
            ok = (self._local() and same and path in ("/api/intake/check", "/api/intake/apply", "/api/intake/preview")
                  and (self.headers.get("Content-Type") or "").split(";")[0].strip() == "application/json"
                  and hmac.compare_digest(self.headers.get("X-CM-Token") or "", token))
            if not ok:
                return self._send(403, "Forbidden".encode(), "text/plain; charset=utf-8")
            size = int(self.headers.get("Content-Length") or 0)
            if size > 262144:
                return self._json(413, {"error": "入力が大きすぎます。"})
            try:
                form = json.loads(self.rfile.read(size).decode("utf-8"))
                with write_lock:
                    if path.endswith("/check"):
                        return self._json(200, intake.check(home, form))
                    if path.endswith("/preview"):
                        return self._json(200, intake.preview(home, form))
                    result = intake.apply(home, form)
                    memo["at"] = 0.0
                core.event(home, cmd="intake", code=0, note=f"初期設定を保存しました（{result['system']}）")
                return self._json(200, result)
            except (core.Problem, ValueError) as exc:
                return self._json(400, {"error": str(exc)})

        def do_GET(self):  # noqa: N802
            if not self._local():
                return self._send(403, "Forbidden".encode(), "text/plain; charset=utf-8")
            path = urllib.parse.urlsplit(self.path).path
            if path == "/":
                return self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            if path == "/api/intake":
                try:
                    cfg = project.load(home) if inside(home, CONFIG).exists() else None
                except core.Problem:
                    cfg = None
                return self._json(200, {"token": token, "exists": cfg is not None, "scan": intake.scan(home), "form": intake.to_form(cfg)})
            if path == "/healthz":
                return self._send(200, b"ok", "text/plain")
            if path == "/api/model":
                with lock:  # one build per second at most, however many tabs are open
                    if time.monotonic() - memo["at"] > 1.0:
                        try:
                            memo["body"] = json.dumps(build_model(home, cache), ensure_ascii=False).encode("utf-8")
                        except core.Problem as exc:
                            memo["body"] = json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                        memo["at"] = time.monotonic()
                    body = memo["body"]
                return self._send(200, body, "application/json; charset=utf-8")
            self._send(404, b"not found", "text/plain")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def serve(home: Path, port: int = 8765, open_browser: bool = False) -> None:
    server = make_server(home, port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"ライブ画面: {url}（Ctrl+C で停止します）", flush=True)
    core.event(home, cmd="serve", note=url)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


PAGE = r"""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>code-modernization — ライブ</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#1b1f24;--mute:#6a737d;--line:#e3e6ea;--ok:#1a7f37;--warn:#b54708;--bad:#cf222e;--info:#2f6fdb;--okbg:#dafbe1;--warnbg:#fff1d6;--badbg:#ffebe9;--infobg:#ddeeff}
@media (prefers-color-scheme:dark){:root{--bg:#0f1318;--card:#171c23;--ink:#e6e9ed;--mute:#8b949e;--line:#2a313a;--ok:#56d364;--warn:#e3b341;--bad:#ff7b72;--info:#79b8ff;--okbg:#12351d;--warnbg:#3a2d0c;--badbg:#431b1c;--infobg:#112a45}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 system-ui,'Yu Gothic UI','Hiragino Sans',sans-serif}
header{display:flex;align-items:center;gap:1rem;padding:.9rem 1.4rem;border-bottom:1px solid var(--line);background:var(--card);position:sticky;top:0;z-index:2}
h1{font-size:1.05rem;margin:0}.goal{color:var(--mute);font-size:.85rem;flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.live{font-size:.8rem;color:var(--mute);display:flex;align-items:center;gap:.4rem}.dot{width:.6rem;height:.6rem;border-radius:50%;background:var(--ok);display:inline-block}
.dot.off{background:var(--bad)}.dot.pulse{animation:p 1.2s ease-out}@keyframes p{0%{box-shadow:0 0 0 0 var(--ok)}100%{box-shadow:0 0 0 8px transparent}}
main{max-width:1180px;margin:0 auto;padding:1.2rem;display:grid;gap:1rem}
.row{display:grid;gap:1rem;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:1rem 1.1rem}
.card h2{font-size:.78rem;letter-spacing:.04em;color:var(--mute);margin:0 0 .6rem;font-weight:600}
.big{font-size:2rem;font-weight:700;line-height:1.1}.bar{height:10px;border-radius:6px;background:var(--line);overflow:hidden;display:flex;margin:.6rem 0 .4rem}
.bar i{display:block;height:100%}.b-proven{background:var(--ok)}.b-done{background:var(--info)}.b-wip{background:var(--warn)}
.legend{display:flex;gap:.9rem;flex-wrap:wrap;font-size:.78rem;color:var(--mute)}.legend b{display:inline-block;width:.6rem;height:.6rem;border-radius:2px;margin-right:.3rem}
code{background:var(--bg);border:1px solid var(--line);padding:.15rem .45rem;border-radius:5px;font:12.5px ui-monospace,Consolas,monospace;word-break:break-all}
button{font:inherit;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:6px;padding:.1rem .6rem;cursor:pointer}
.chip{display:inline-block;padding:.05rem .55rem;border-radius:999px;font-size:.75rem;font-weight:600;white-space:nowrap}
.c-proven,.c-pass,.c-ok{background:var(--okbg);color:var(--ok)}.c-partly,.c-gap,.c-warn,.c-decide{background:var(--warnbg);color:var(--warn)}
.c-not,.c-fail{background:var(--badbg);color:var(--bad)}.c-none,.c-info{background:var(--infobg);color:var(--info)}.c-mute{background:var(--line);color:var(--mute)}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.5rem .6rem;border-bottom:1px solid var(--line);vertical-align:top}th{font-size:.75rem;color:var(--mute);font-weight:600}
tr.f{cursor:pointer}tr.f:hover{background:var(--bg)}tr.open>td{background:var(--bg)}.mute{color:var(--mute)}
.pipe{display:flex;gap:3px;align-items:center}.pipe span{width:2.2rem;height:.5rem;border-radius:3px;background:var(--line)}.pipe span.on{background:var(--info)}.pipe span.now{background:var(--warn)}.pipe span.fin{background:var(--ok)}
.detail{padding:.4rem .2rem .8rem}.detail h3{font-size:.8rem;margin:.8rem 0 .3rem;color:var(--mute)}.checks div{display:flex;gap:.6rem;padding:.2rem 0;align-items:flex-start}
pre{background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:.5rem .7rem;overflow:auto;font:12px/1.5 ui-monospace,Consolas,monospace;margin:.3rem 0}
.ev{display:grid;grid-template-columns:5.2rem 6rem 1fr;gap:.5rem;padding:.25rem 0;border-bottom:1px dashed var(--line);font-size:.85rem}.ev:last-child{border:0}
.sys{display:flex;align-items:center;gap:.5rem;padding:.2rem 0}.banner{display:none;background:var(--badbg);color:var(--bad);padding:.5rem 1.4rem;font-weight:600}
ul{margin:.2rem 0;padding-left:1.2rem}li{margin:.15rem 0}.kv{display:grid;grid-template-columns:auto 1fr;gap:.2rem .8rem}.kv b{font-weight:600}
.tabs{display:flex;gap:.3rem;padding:.5rem 1.4rem 0;background:var(--card);border-bottom:1px solid var(--line)}.tabs button{border:0;border-bottom:3px solid transparent;border-radius:0;padding:.4rem .9rem;background:none;font-weight:600;color:var(--mute)}
.tabs button.on{color:var(--ink);border-color:var(--info)}.stack{display:grid;gap:1rem}.two{display:grid;gap:.8rem;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))}
.fld{display:flex;flex-direction:column;gap:.15rem;margin:.35rem 0}.fld span{font-size:.78rem;font-weight:600;color:var(--mute)}.fld small{color:var(--mute)}.fld.chk{flex-direction:row;align-items:center}
input:not([type=checkbox]),textarea{font:inherit;color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:.35rem .5rem;width:100%}
.sub{border:1px dashed var(--line);border-radius:8px;padding:.5rem .8rem;margin:.5rem 0}.hit{padding:.2rem 0}.ck{padding:.15rem 0}.res{padding:.5rem .7rem;border-radius:6px;margin:.5rem 0}.res.ok{background:var(--okbg);color:var(--ok)}.res.bad{background:var(--badbg);color:var(--bad)}
button.primary{background:var(--info);color:#fff;border-color:var(--info);padding:.35rem .9rem}
.wiz{display:grid;gap:1rem;grid-template-columns:230px 1fr;align-items:start}@media(max-width:760px){.wiz{grid-template-columns:1fr}}
.st{list-style:none;margin:.2rem 0 .8rem;padding:0}.st li{display:flex;gap:.6rem;align-items:center;padding:.5rem .5rem;border-radius:8px;cursor:pointer;color:var(--mute)}
.st li:hover{background:var(--bg)}.st li b{width:1.6rem;height:1.6rem;border-radius:50%;border:2px solid var(--line);display:flex;align-items:center;justify-content:center;font-size:.8rem;flex:none}
.st li small{display:block;font-size:.72rem}.st li.now{color:var(--ink);background:var(--infobg)}.st li.now b{border-color:var(--info);color:var(--info)}
.st li.done b{background:var(--ok);border-color:var(--ok);color:#fff}.st li.todo b{border-color:var(--warn);color:var(--warn)}
.panel{border:1px solid var(--line);border-radius:10px;padding:.7rem 1rem .9rem;margin:.9rem 0}.panel h3{font-size:.85rem;margin:.1rem 0 .4rem}
.line{display:grid;grid-template-columns:1fr 2fr auto;gap:.6rem;align-items:end}.hits{display:grid;gap:.25rem}.hit{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap}
.chips{display:flex;gap:.4rem;flex-wrap:wrap;margin:.5rem 0}.navbar{display:flex;justify-content:space-between;margin-top:1.2rem;padding-top:.8rem;border-top:1px solid var(--line)}
.res.info{background:var(--infobg);color:var(--info)}button.ghost{border-color:transparent;color:var(--mute)}.actions{margin-top:.8rem}#pv{max-height:22rem}
.flow{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.5rem}.fs{display:flex;gap:.6rem;align-items:center;padding:.6rem .8rem;background:var(--card);border:1px solid var(--line);border-radius:10px;color:var(--mute)}
.fs b{width:1.6rem;height:1.6rem;border-radius:50%;border:2px solid var(--line);display:flex;align-items:center;justify-content:center;font-size:.8rem;flex:none}.fs small{display:block;font-size:.72rem}
.fs.ok{color:var(--ink)}.fs.ok b{background:var(--ok);border-color:var(--ok);color:#fff}.fs.now{color:var(--ink);border-color:var(--info);background:var(--infobg)}.fs.now b{border-color:var(--info);color:var(--info)}
.hero{display:grid;gap:1rem;grid-template-columns:minmax(300px,1.1fr) 2fr}@media(max-width:900px){.hero{grid-template-columns:1fr}}
.nextc{border-left:4px solid var(--info)}.cmd{display:flex;gap:.5rem;align-items:center;flex-wrap:wrap}.cmd code{font-size:13.5px}.small{font-size:.78rem}
.tiles{display:grid;gap:1rem;grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:1rem 1.1rem}.tile h2{font-size:.78rem;color:var(--mute);margin:0 0 .5rem;font-weight:600}
.board{display:grid;gap:.7rem;grid-template-columns:repeat(5,minmax(170px,1fr));overflow-x:auto}.col{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:.5rem;min-height:6rem}
.col.alert{border-color:var(--warn);background:var(--warnbg)}.ch{display:flex;justify-content:space-between;font-size:.78rem;font-weight:600;color:var(--mute);margin:.1rem .2rem .5rem}.n{background:var(--line);border-radius:999px;padding:0 .5rem}
.kc{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:.55rem .65rem;margin-bottom:.5rem;cursor:pointer}.kc:hover,.kc.sel{border-color:var(--info)}.kh{display:flex;justify-content:space-between;align-items:center;gap:.4rem}
.kn{margin:.2rem 0;font-weight:600}.ka{margin-top:.4rem}
.drawer{position:fixed;top:0;right:0;bottom:0;width:min(460px,100%);background:var(--card);border-left:1px solid var(--line);box-shadow:-8px 0 24px rgba(0,0,0,.12);padding:1rem 1.2rem;overflow:auto;transform:translateX(105%);transition:transform .18s;z-index:5}
.drawer.on{transform:none}.dh{display:flex;justify-content:space-between;align-items:center;gap:.5rem;margin-bottom:.4rem;font-size:1rem}
.sys{display:grid;grid-template-columns:auto 1fr auto;gap:.1rem .5rem;align-items:center;padding:.3rem 0}.sys b{white-space:nowrap}.sys .url{grid-column:2 / -1;word-break:break-all}
.tiles{grid-template-columns:repeat(auto-fit,minmax(240px,1fr))}.cmd code{flex:1 1 16rem}.legend{row-gap:.2rem}
</style>
<div class="banner" id="banner">サーバーに接続できません。`cm serve` が起動しているか確認してください。</div>
<header><h1 id="sys">code-modernization</h1><div class="goal" id="goal"></div><div class="live"><span class="dot" id="dot"></span><span id="stamp">接続中…</span></div></header>
<nav class="tabs"><button id="tab-dash" class="on" onclick="show('dash')">ダッシュボード</button><button id="tab-intake" onclick="show('intake')">初期設定</button></nav>
<main id="intakeView" style="display:none"></main>
<main id="dash">
 <div class="flow" id="flow"></div>
 <div class="hero">
  <div class="card nextc"><h2>次の操作</h2><div id="next"></div></div>
  <div class="tiles">
   <div class="tile"><h2>完了した機能</h2><div class="big" id="prog">—</div><div class="bar" id="bar"></div>
    <div class="legend"><span><b class="b-proven"></b>証明済み</span><span><b class="b-done"></b>検収済み</span><span><b class="b-wip"></b>作業中</span></div></div>
   <div class="tile"><h2>判断待ち</h2><div class="big" id="waiting">—</div><div class="mute" id="waitingNote"></div></div>
   <div class="tile"><h2>環境</h2><div id="systems"></div><div id="seal" style="margin-top:.4rem"></div></div>
  </div>
 </div>
 <div class="card"><h2>機能ボード（カードをクリックすると詳細を表示）</h2><div class="board" id="rows"></div></div>
 <div class="row">
  <div class="card"><h2>操作履歴（新しい順）</h2><div id="events"></div></div>
  <div class="card"><h2>システム概要</h2><div id="assess"></div></div>
  <div class="card"><h2>注意事項</h2><div id="notes"></div></div>
 </div>
</main>
<aside id="drawer" class="drawer"></aside>
<script>
const $=id=>document.getElementById(id);
const STAGES=['baseline','migrate','verify','done'], LABEL={baseline:'ベースライン',migrate:'実装',verify:'比較',decide:'差異の判断',done:'完了'};
const open=new Set();let last='',lastV='';
function el(tag,props,...kids){const e=document.createElement(tag);for(const k in props||{}){if(k==='class')e.className=props[k];else if(k==='onclick')e.onclick=props[k];else e.setAttribute(k,props[k])}
 for(const x of kids.flat()){if(x==null)continue;e.append(x.nodeType?x:document.createTextNode(String(x)))}return e}
function chip(text,cls){return el('span',{class:'chip c-'+cls},text)}
function verdictChip(v){if(!v)return chip('未検証','none');return v==='PROVEN'?chip('PROVEN','proven'):v==='PARTLY PROVEN'?chip('PARTLY PROVEN','partly'):chip('NOT PROVEN','not')}
function pipe(stage){const i=stage==='decide'?2:STAGES.indexOf(stage);return el('div',{class:'pipe',title:LABEL[stage]||stage},STAGES.map((s,k)=>el('span',{class:stage==='done'?'fin':k<i?'on':k===i?'now':''})))}
function time(t){return t?t.slice(11,19):''}
let sel=null;
const COLS=[['baseline','ベースライン取得'],['migrate','実装'],['verify','比較'],['decide','差異の判断'],['done','完了']];
function copyBtn(cmd,label){return el('button',{title:cmd,onclick:ev=>{ev.stopPropagation();navigator.clipboard&&navigator.clipboard.writeText(cmd);ev.target.textContent='コピーしました'}},label||'コピー')}
function flowStrip(m){
 const fs=m.features||[],c=m.counts||{total:0,done:0,proven:0},started=fs.filter(f=>f.stage!=='baseline').length;
 const steps=[['初期設定','設定と AGENTS.md の作成',!!m.system,false],['機能の調査','入口と機能一覧の洗い出し',fs.length>0,!!m.system&&!fs.length],
  ['ベースラインと実装','旧システムの観測と新システムの実装',c.total>0&&started===c.total,fs.length>0&&started<c.total],['比較','新旧の一致を確認',c.total>0&&c.done===c.total,c.total>0&&started===c.total&&c.done<c.total],
  ['証明','PROVEN',c.total>0&&c.proven===c.total,c.total>0&&c.done===c.total&&c.proven<c.total]];
 return steps.map((s,i)=>el('div',{class:'fs '+(s[2]?'ok':s[3]?'now':'')},el('b',null,s[2]?'✓':String(i+1)),el('span',null,el('div',null,s[0]),el('small',null,s[1]))))}
function card(f){
 return el('div',{class:'kc'+(sel===f.id?' sel':''),onclick:()=>{sel=sel===f.id?null:f.id;render(JSON.parse(last))}},
  el('div',{class:'kh'},el('b',null,f.id),f.stage==='done'||f.proof?verdictChip(f.proof&&f.proof.verdict):null),
  el('div',{class:'kn'},f.name),el('div',{class:'mute small'},f.detail),
  f.command?el('div',{class:'ka'},copyBtn(f.command)):null)}
function drawer(m){
 const d=$('drawer'),f=(m.features||[]).find(x=>x.id===sel);
 if(!f){d.className='drawer';d.replaceChildren();return}
 d.className='drawer on';
 d.replaceChildren(el('div',{class:'dh'},el('div',null,el('b',null,f.id),' ',f.name),el('button',{onclick:()=>{sel=null;render(JSON.parse(last))}},'閉じる')),
  el('div',{class:'mute'},LABEL[f.stage]+'：'+f.detail),f.command?el('div',{style:'margin:.5rem 0'},el('code',null,f.command),' ',copyBtn(f.command)):null,detail(f))}
function render(m){
 if(!m.error&&!m.system&&!autoShown){autoShown=true;show('intake')}
 if(m.error){$('sys').textContent='エラー';$('notes').replaceChildren(el('div',null,m.error));return}
 $('sys').textContent=m.system||'未設定';$('goal').textContent=m.goal||'';
 const c=m.counts||{total:0,done:0,proven:0},pr=c.proven||0,dn=(c.done||0)-pr,wip=(c.total||0)-(c.done||0),T=c.total||1;
 $('flow').replaceChildren(...flowStrip(m));
 $('prog').textContent=c.total?`${c.done} / ${c.total} 機能`:'機能一覧は未確定';
 $('bar').replaceChildren(el('i',{class:'b-proven',style:`width:${pr/T*100}%`}),el('i',{class:'b-done',style:`width:${dn/T*100}%`}),el('i',{class:'b-wip',style:`width:${wip/T*100}%`}));
 const waiting=(m.features||[]).filter(f=>f.stage==='decide'),review=(m.review||[]).length;
 $('waiting').textContent=waiting.length+review?String(waiting.length+review)+' 件':'なし';
 $('waitingNote').textContent=waiting.length?`差異の判断（確認ポイント G3）: ${waiting.map(f=>f.id).join('、')}`:review?'機能一覧の確認（確認ポイント G2）':'現在、判断が必要な項目はありません。';
 const nx=m.next||{};
 $('next').replaceChildren(nx.command?el('div',{class:'cmd'},el('code',null,nx.command),copyBtn(nx.command)):el('div',null,'—'),el('div',{class:'mute',style:'margin-top:.5rem'},nx.reason||''),
  el('div',{class:'mute small',style:'margin-top:.4rem'},'このコマンドを Copilot CLI（または Claude Code）に貼り付けて実行してください。'));
 $('systems').replaceChildren(...(m.systems||[]).map(s=>el('div',{class:'sys'},el('span',{class:'dot'+(s.up?'':' off')}),el('b',null,s.id),chip(s.up?'応答中':'停止中（必要時に cm が起動）',s.up?'ok':'mute'),el('span',{class:'mute small url'},(s.side==='legacy'?'旧 ':'新 ')+s.url))));
 const seal=m.seal;$('seal').replaceChildren(seal==='intact'?chip('旧コード: 記録時から変更なし','ok'):seal==='changed'?chip('旧コードが変更されています','fail'):chip('旧コード未記録（cm doctor で記録）','gap'));
 const board=$('rows');board.replaceChildren();
 if(!(m.features||[]).length)board.append(el('div',{class:'mute'},'機能一覧はまだありません。「次の操作」のコマンドから始めてください。'));
 else for(const [key,label] of COLS){const fs=m.features.filter(f=>f.stage===key);
  board.append(el('div',{class:'col'+(key==='decide'&&fs.length?' alert':'')},el('div',{class:'ch'},label,el('span',{class:'n'},String(fs.length))),...(fs.length?fs.map(card):[el('div',{class:'mute small'},'—')])))}
 drawer(m);
 $('events').replaceChildren(...(m.events||[]).slice(0,20).map(e=>el('div',{class:'ev'},el('span',{class:'mute'},time(e.time)),el('span',null,chip(e.cmd+(e.id?' '+e.id:''),e.code>0?'fail':'info')),el('span',null,e.note||e.error||(e.code>0?'終了コード '+e.code:'完了')))));
 if(!(m.events||[]).length)$('events').textContent='操作履歴はまだありません。';
 $('assess').replaceChildren(assessView(m.assessment));
 const notes=[];(m.gaps||[]).forEach(g=>notes.push(['gap',g]));((m.doctor||{}).checks||[]).filter(k=>k.level!=='ok').forEach(k=>notes.push([k.level,k.text]));
 $('notes').replaceChildren(notes.length?el('ul',null,notes.slice(0,12).map(n=>el('li',null,chip(n[0]==='fail'?'要対応':n[0]==='warn'?'注意':'確認','warn'==n[0]?'warn':n[0]==='fail'?'fail':'gap'),' ',n[1]))):'なし');
}
function assessView(a){
 if(!a)return el('div',{class:'mute'},'`cm assess` を実行すると、ここにシステムの概要が表示されます。');
 const kv=el('div',{class:'kv'});
 for(const k of a.components)kv.append(el('b',null,k.id),el('span',null,`${k.files} ファイル / ${k.lines.toLocaleString()} 行（${k.languages.slice(0,3).map(l=>l.ext+' '+l.lines).join('、')}）`));
 kv.append(el('b',null,'入口'),el('span',null,a.entries),el('b',null,'モジュール'),el('span',null,`${a.modules}（依存関係 ${a.edges}）`),el('b',null,'業務ルール'),el('span',null,a.rules),el('b',null,'共有モジュール'),el('span',null,a.shared.length+' 件'));
 const box=el('div',null,kv);
 if(a.hotspots.length)box.append(el('div',{class:'mute',style:'margin-top:.5rem'},'利用元の多いモジュール: '+a.hotspots.slice(0,3).map(h=>h.module.split('/').pop()+'×'+h.dependents).join('、')));
 return box}
function detail(f){
 const d=f.detail_ext||{},wrap=el('div',{class:'detail'});
 if(f.proof){wrap.append(el('h3',null,'証明の内訳（'+f.proof.verdict+'）'),el('div',{class:'checks'},f.proof.checks.map(k=>el('div',null,chip(k.status==='pass'?'OK':k.status==='gap'?'不足':'NG',k.status),el('div',null,el('b',null,k.name),el('div',{class:'mute'},k.detail))))))}
 else wrap.append(el('h3',null,'証明'),el('div',{class:'mute'},'比較（cm verify）はまだ実行されていません。'));
 if(f.todo&&f.todo.length)wrap.append(el('h3',null,'次の作業'),el('ul',null,f.todo.map(t=>el('li',null,t))));
 if((d.differences||[]).length){wrap.append(el('h3',null,`差異 ${d.differenceCount} 件`+(d.accepted?'（受け入れ済み）':'')));
  for(const x of d.differences)wrap.append(el('div',null,el('code',null,x.path),' ',el('span',{class:'mute'},`${x.old??''} → ${x.new??''}`),x.excerpt&&x.excerpt.length?el('pre',null,x.excerpt.join('\n')):null))}
 if(d.probe)wrap.append(el('h3',null,'新しい入力での比較（probe）'),el('div',null,`${d.probe.steps} ステップ、差異 ${d.probe.differences} 件`));
 const t=Object.entries(d.tests||{});if(t.length)wrap.append(el('h3',null,'新システムのテスト'),el('div',null,t.map(([k,v])=>typeof v==='object'?`${k}: ${v.tests??'?'} 件、canary ${v.canary}`:`${k}: ${v}`).join(' / ')));
 if(f.hardening)wrap.append(el('h3',null,'セキュリティ強化'),el('div',null,f.hardening.detail));
 return wrap}
async function tick(){
 try{const r=await fetch('/api/model',{cache:'no-store'});const txt=await r.text();$('banner').style.display='none';$('dot').className='dot';
  const m=JSON.parse(txt);if(m.version!==lastV){lastV=m.version;last=txt;render(m);$('dot').className='dot pulse'}
  $('stamp').textContent='最終更新 '+time(m.generatedAt)+'（2 秒ごとに自動更新）'}
 catch(e){$('banner').style.display='block';$('dot').className='dot off';$('stamp').textContent='接続が切れました'}
}
let tab='dash',IN=null,TOKEN='',FORM=null,RESULT=null,PREVIEW='',STEP=0,SEEN=new Set([0]),autoShown=false,DRAFT=null;
const DRAFT_KEY='cm-intake-draft',NL=String.fromCharCode(10);
const STEPS=[
 {t:'範囲',h:'旧側と新側',ok:f=>!!f.system&&f.components.some(c=>c.side==='legacy'&&c.path)&&f.components.some(c=>c.side==='target'&&c.path)},
 {t:'技術',h:'旧システムと新システムの技術',ok:f=>f.components.length>0&&f.components.every(c=>c.stack)},
 {t:'実行環境',h:'起動方法・データベース・ログイン',ok:f=>f.components.some(c=>c.side==='legacy'&&c.url)},
 {t:'制約・ルール',h:'移行中に守るルール',opt:true,ok:f=>!!f.constraints},
 {t:'確認',h:'内容を確認して保存',ok:()=>!!RESULT&&!!RESULT.system}];
const NORMS=['文字コード: ','日付・時刻の形式とタイムゾーン: ','金額の精度と端数処理: ','変更してはいけない範囲: ','使用禁止の技術: ','画面デザインの変更可否: ','命名規則・コメントの言語: ','テストの網羅率の目標: '];
function show(t){tab=t;$('dash').style.display=t==='dash'?'':'none';$('intakeView').style.display=t==='intake'?'':'none';
 $('tab-dash').className=t==='dash'?'on':'';$('tab-intake').className=t==='intake'?'on':'';if(t==='intake'&&!IN)loadIntake()}
async function loadIntake(){try{const r=await fetch('/api/intake',{cache:'no-store'});IN=await r.json();TOKEN=IN.token;FORM=IN.form;
  try{const d=localStorage.getItem(DRAFT_KEY);DRAFT=!IN.exists&&d?JSON.parse(d):null}catch(e){DRAFT=null}drawIntake()}catch(e){IN=null}}
function touch(){if(IN&&!IN.exists){try{localStorage.setItem(DRAFT_KEY,JSON.stringify(FORM))}catch(e){}}RESULT=RESULT&&RESULT.system?RESULT:null;drawStepper()}
function inp(obj,key,label,ph,area,help){const i=el(area?'textarea':'input',{placeholder:ph||'',rows:area?'4':'1'});i.value=obj[key]||'';i.oninput=()=>{obj[key]=i.value;touch()};
 return el('label',{class:'fld'},el('span',null,label),i,help?el('small',null,help):null)}
function chk(obj,key,label,help){const i=el('input',{type:'checkbox'});i.checked=!!obj[key];i.onchange=()=>{obj[key]=i.checked;touch()};return el('label',{class:'fld chk'},i,el('span',null,label),help?el('small',null,help):null)}
function newComp(side){const n=FORM.components.filter(x=>x.side===side).length+1;return {id:(side==='legacy'?'old-':'new-')+n,side,path:'',stack:'',url:'',testOnly:false,start:'',reset:'',test:'',testReports:'',entryPaths:''}}
function fillSide(path,side){const c=FORM.components.find(x=>x.side===side&&!x.path)||(()=>{const n=newComp(side);FORM.components.push(n);return n})();c.path=path;touch();drawIntake()}
function sideName(s){return s==='legacy'?'旧システム':'新システム'}
function goStep(n){STEP=n;SEEN.add(n);drawIntake();if(n===STEPS.length-1)verify()}
function drawStepper(){const s=$('stepper');if(!s)return;s.replaceChildren(...STEPS.map((x,i)=>{
  const done=SEEN.has(i)&&i!==STEP&&x.ok(FORM),warn=SEEN.has(i)&&i!==STEP&&!x.ok(FORM)&&!x.opt;
  return el('li',{class:(i===STEP?'now ':'')+(done?'done':warn?'todo':''),onclick:()=>goStep(i)},el('b',null,done?'✓':String(i+1)),el('span',null,el('div',null,x.t),el('small',null,x.h)))}))}
function nav(){const last=STEP===STEPS.length-1;
 return el('div',{class:'navbar'},STEP>0?el('button',{onclick:()=>goStep(STEP-1)},'← 戻る'):el('span'),last?el('span'):el('button',{class:'primary',onclick:()=>goStep(STEP+1)},'次へ：'+STEPS[STEP+1].t+' →'))}
function scanHits(){const sc=IN.scan,hits=el('div',{class:'hits'});
 for(const r of sc.repos)hits.append(el('div',{class:'hit'},el('code',null,r.path),el('span',{class:'mute'},(r.git?'Git ':'')+r.markers.join(' ')),
   el('button',{onclick:()=>fillSide(r.path,'legacy')},'旧システムに設定'),el('button',{onclick:()=>fillSide(r.path,'target')},'新システムに設定')));
 for(const d of sc.documents)hits.append(el('div',{class:'hit'},el('code',null,d.path),el('span',{class:'mute'},'資料 '+d.count+' 件'),
   el('button',{onclick:()=>{const a=FORM.documents.split(NL).filter(Boolean);if(!a.includes(d.path))a.push(d.path);FORM.documents=a.join(NL);touch();drawIntake()}},'設計資料に追加')));
 return (sc.repos.length||sc.documents.length)?el('div',{class:'panel'},el('h3',null,'作業フォルダ内で見つかったリポジトリ・資料'),hits):el('div',{class:'mute'},'作業フォルダ内にリポジトリや資料は見つかりませんでした。場所を直接入力してください。')}
function stepScope(){const f=FORM,box=el('div');
 box.append(scanHits(),el('div',{class:'two'},inp(f,'system','システム名（英数字・ハイフン）','my-system'),inp(f,'goal','移行の目的','例: 旧技術から新技術へ移行する。画面の動作は変えない')));
 for(const side of ['legacy','target']){
  const sec=el('div',{class:'panel'},el('h3',null,side==='legacy'?'旧システム（読み取り専用。変更しません）':'新システム（新側）'));
  for(const c of f.components.filter(x=>x.side===side))sec.append(el('div',{class:'line'},inp(c,'id','名前','old-web'),inp(c,'path','場所（作業フォルダからの相対パス）','legacy/old-web'),
    el('button',{class:'ghost',title:'この行を削除',onclick:()=>{FORM.components=FORM.components.filter(x=>x!==c);touch();drawIntake()}},'削除')));
  sec.append(el('button',{onclick:()=>{f.components.push(newComp(side));touch();drawIntake()}},'＋ '+sideName(side)+'の場所を追加'));box.append(sec)}
 box.append(inp(f,'documents','設計書・資料の場所（1 行に 1 件）','documents/基本設計書',true,'なければ空欄のままで構いません。その場合は、コードと実際の動作から機能を推定します。'));return box}
function stepStack(){const box=el('div');box.append(el('div',{class:'mute'},'言語・フレームワークとそのバージョンを入力してください。新システムの技術が未定の場合は「未定」と入力し、調査後に決めることもできます。'));
 for(const c of FORM.components)box.append(el('div',{class:'panel'},el('h3',null,c.id+'（'+sideName(c.side)+'） ',el('code',null,c.path||'場所未入力')),inp(c,'stack','技術とバージョン',c.side==='legacy'?'例: 使用している言語・フレームワークとバージョン':'例: 新側の言語・フレームワークとバージョン')));return box}
function stepRun(){const f=FORM,box=el('div');
 for(const c of f.components){const legacy=c.side==='legacy';
  box.append(el('div',{class:'panel'},el('h3',null,c.id+'（'+sideName(c.side)+'）'),
   el('div',{class:'two'},inp(c,'url',legacy?'稼働中の旧システムの URL（ベース URL のみ）':'新システムの URL','http://localhost:8080'),inp(c,'start','起動コマンド（任意）','コマンドと引数（空白を含む引数は "" で囲む）')),
   legacy?el('div',null,chk(c,'testOnly','この URL はテスト環境で、データを更新してもよい','データを更新する機能のベースラインを取得するには、チェックが必要です。'),
     el('div',{class:'two'},inp(c,'reset','データのリセットコマンド（テスト環境のみ）',''),inp(c,'entryPaths','巡回を始めるパス（任意・1 行に 1 件）','/ で始まるパス',true))):
     el('div',{class:'two'},inp(c,'test','テストコマンド','コマンドと引数'),inp(c,'reset','データのリセットコマンド（テスト用）','')),
   legacy?null:inp(c,'testReports','テストレポートのファイル（glob、1 行に 1 件）','reports/**/*.xml',true)))}
 box.append(el('div',{class:'panel'},el('h3',null,'データベース（環境変数名のみ。値は入力しません）'),
  el('div',{class:'two'},inp(f.database,'kind','種類','製品名・バージョン'),inp(f.database,'url','接続 URL の環境変数名','DB_URL')),
  el('div',{class:'two'},inp(f.database,'user','ユーザー名の環境変数名','DB_USER'),inp(f.database,'password','パスワードの環境変数名','DB_PASSWORD'))),
  el('div',{class:'panel'},el('h3',null,'テスト用ログイン（環境変数名のみ）'),
  el('div',{class:'two'},inp(f.login,'user','ログイン ID の環境変数名','APP_USER'),inp(f.login,'password','パスワードの環境変数名','APP_PASSWORD'))));return box}
function stepNorms(){const f=FORM,box=el('div');
 box.append(el('div',{class:'mute'},'移行作業の間ずっと守るルールを、1 行に 1 件ずつ入力してください。下のボタンを押すと、その項目が追加されます。'),
  el('div',{class:'chips'},NORMS.map(n=>el('button',{onclick:()=>{f.constraints=(f.constraints?f.constraints+NL:'')+n;touch();drawIntake()}},'＋ '+n.replace(': ','')))),
  inp(f,'constraints','制約・ルール（1 行に 1 件）','',true));return box}
function stepConfirm(){const box=el('div'),out=el('div',{id:'intakeOut'});
 box.append(el('div',{class:'mute'},'入力内容をチェックし、保存時に書き込まれる内容を確認します。チェックだけではファイルは書き込まれません。'),out,
  el('div',{class:'panel'},el('h3',null,'AGENTS.md に書き込まれる内容（プレビュー）'),el('pre',{id:'pv'},PREVIEW||'作成中…')),
  el('div',{class:'actions'},el('button',{onclick:verify},'再チェック'),' ',el('button',{class:'primary',onclick:()=>run('apply')},'保存して AGENTS.md を作成')));return box}
function drawIntake(){
 const v=$('intakeView');if(!IN)return;
 const body=[stepScope,stepStack,stepRun,stepNorms,stepConfirm][STEP]();
 const head=[];
 if(DRAFT){head.push(el('div',{class:'res info'},'前回保存されなかった入力内容があります。 ',el('button',{onclick:()=>{FORM=DRAFT;DRAFT=null;drawIntake()}},'復元'),' ',el('button',{onclick:()=>{DRAFT=null;try{localStorage.removeItem(DRAFT_KEY)}catch(e){}drawIntake()}},'破棄')))}
 if(IN.exists)head.push(el('div',{class:'res info'},'設定は保存済みです。内容を変更して保存し直せます（AGENTS.md に手で書いた文章はそのまま残ります）。'));
 v.replaceChildren(el('div',{class:'wiz'},el('aside',{class:'card'},el('h2',null,'初期設定（確認ポイント G1）'),el('ol',{id:'stepper',class:'st'}),
   el('small',{class:'mute'},'パスワードや秘密鍵は入力しないでください。データベースとログインは、環境変数名のみを入力します。')),
  el('section',{class:'card'},...head,el('h2',null,'ステップ '+(STEP+1)+' / '+STEPS.length+'：'+STEPS[STEP].h),body,nav())));
 drawStepper();drawResult()}
function drawResult(){const out=$('intakeOut'),pv=$('pv');if(pv&&PREVIEW)pv.textContent=PREVIEW;if(!out||!RESULT)return;out.replaceChildren();
 if(RESULT.error)out.append(el('div',{class:'res bad'},RESULT.error));
 for(const k of RESULT.checks||[])out.append(el('div',{class:'ck'},chip({ok:'OK',warn:'注意',fail:'要対応',info:'情報'}[k.level],k.level==='ok'?'ok':k.level==='fail'?'fail':k.level==='warn'?'warn':'info'),' ',k.text));
 if(RESULT.system){out.append(el('div',{class:'res ok'},'保存しました: '+RESULT.files.join('、')+'（有効なパック: '+(RESULT.activePacks.join('、')||'なし')+'）'));
  out.append(el('div',null,'次の操作: ',el('code',null,'/code-modernization:modernize-discover'),' ',el('button',{onclick:()=>navigator.clipboard&&navigator.clipboard.writeText('/code-modernization:modernize-discover')},'コピー')));
  for(const [id,qs] of Object.entries(RESULT.morePacksQuestions||{}))if(qs.length)out.append(el('div',null,el('b',null,id+' パックからの追加質問'),el('ul',null,qs.map(q=>el('li',null,q)))))}}
async function post(kind){const r=await fetch('/api/intake/'+kind,{method:'POST',headers:{'Content-Type':'application/json','X-CM-Token':TOKEN},body:JSON.stringify(FORM)});return r.json()}
async function verify(){RESULT={checks:[{level:'info',text:'チェック中…'}]};PREVIEW='';drawResult();
 try{RESULT=await post('check');const p=await post('preview');PREVIEW=p.agents||p.error||''}catch(e){RESULT={error:'送信できませんでした。cm serve が起動しているか確認してください。'}}
 drawResult()}
async function run(kind){RESULT={checks:[{level:'info',text:'実行中…'}]};drawResult();
 try{RESULT=await post(kind);if(kind==='apply'&&!RESULT.error){IN.exists=true;try{localStorage.removeItem(DRAFT_KEY)}catch(e){}lastV='';tick()}}catch(e){RESULT={error:'送信できませんでした。cm serve が起動しているか確認してください。'}}
 drawResult();drawStepper()}
tick();setInterval(tick,2000);
</script></html>
"""
