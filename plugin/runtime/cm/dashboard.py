"""The live page: ``cm serve`` shows progress, proof and activity, read from the files on disk (never from memory).

Read-only, on 127.0.0.1 only, and it answers only to a Host that is the machine itself (a page on another site cannot read it
through DNS rebinding). Everything the page draws from the model goes in as text, never as markup.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import core, flow, guard, observe, status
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
        from . import project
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
    lock = threading.Lock()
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

        def do_GET(self):  # noqa: N802
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0] if not (self.headers.get("Host") or "").startswith("[") else "[::1]"
            if host not in LOCAL_HOSTS:
                return self._send(403, "Forbidden".encode(), "text/plain; charset=utf-8")
            path = urllib.parse.urlsplit(self.path).path
            if path == "/":
                return self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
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
    print(f"ライブ画面: {url}（Ctrl+C で止めます）", flush=True)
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
</style>
<div class="banner" id="banner">サーバーに接続できません。`cm serve` が止まっていないか確認してください。</div>
<header><h1 id="sys">code-modernization</h1><div class="goal" id="goal"></div><div class="live"><span class="dot" id="dot"></span><span id="stamp">接続中…</span></div></header>
<main>
<div class="row">
 <div class="card"><h2>進捗</h2><div class="big" id="prog">—</div><div class="bar" id="bar"></div>
  <div class="legend"><span><b class="b-proven"></b>証明済み</span><span><b class="b-done"></b>検収済み</span><span><b class="b-wip"></b>作業中</span></div></div>
 <div class="card"><h2>次の操作</h2><div id="next"></div></div>
 <div class="card"><h2>システム</h2><div id="systems"></div><h2 style="margin-top:.8rem">旧コード</h2><div id="seal"></div></div>
</div>
<div class="card"><h2>機能（クリックで詳細）</h2><table><thead><tr><th>ID</th><th>機能</th><th>流れ</th><th>証明</th><th>状況</th></tr></thead><tbody id="rows"></tbody></table></div>
<div class="row">
 <div class="card"><h2>動き（新しい順）</h2><div id="events"></div></div>
 <div class="card"><h2>概況</h2><div id="assess"></div></div>
 <div class="card"><h2>注意</h2><div id="notes"></div></div>
</div>
</main>
<script>
const $=id=>document.getElementById(id);
const STAGES=['baseline','migrate','verify','done'], LABEL={baseline:'基準',migrate:'実装',verify:'比較',decide:'差異の判断',done:'完了'};
const open=new Set();let last='',lastV='';
function el(tag,props,...kids){const e=document.createElement(tag);for(const k in props||{}){if(k==='class')e.className=props[k];else if(k==='onclick')e.onclick=props[k];else e.setAttribute(k,props[k])}
 for(const x of kids.flat()){if(x==null)continue;e.append(x.nodeType?x:document.createTextNode(String(x)))}return e}
function chip(text,cls){return el('span',{class:'chip c-'+cls},text)}
function verdictChip(v){if(!v)return chip('未検証','none');return v==='PROVEN'?chip('PROVEN','proven'):v==='PARTLY PROVEN'?chip('PARTLY PROVEN','partly'):chip('NOT PROVEN','not')}
function pipe(stage){const i=stage==='decide'?2:STAGES.indexOf(stage);return el('div',{class:'pipe',title:LABEL[stage]||stage},STAGES.map((s,k)=>el('span',{class:stage==='done'?'fin':k<i?'on':k===i?'now':''})))}
function time(t){return t?t.slice(11,19):''}
function render(m){
 if(m.error){$('sys').textContent='エラー';$('notes').replaceChildren(el('div',null,m.error));return}
 $('sys').textContent=m.system||'未設定';$('goal').textContent=m.goal||'';
 const c=m.counts||{total:0,done:0,proven:0},pr=c.proven||0,dn=(c.done||0)-pr,wip=(c.total||0)-(c.done||0),T=c.total||1;
 $('prog').textContent=c.total?`${c.done} / ${c.total} 機能`:'機能一覧は未確定';
 $('bar').replaceChildren(el('i',{class:'b-proven',style:`width:${pr/T*100}%`}),el('i',{class:'b-done',style:`width:${dn/T*100}%`}),el('i',{class:'b-wip',style:`width:${wip/T*100}%`}));
 const nx=m.next||{};
 $('next').replaceChildren(nx.command?el('div',null,el('code',null,nx.command),' ',el('button',{onclick:()=>navigator.clipboard&&navigator.clipboard.writeText(nx.command)},'コピー')):el('div',null,'—'),el('div',{class:'mute',style:'margin-top:.4rem'},nx.reason||''));
 $('systems').replaceChildren(...(m.systems||[]).map(s=>el('div',{class:'sys'},el('span',{class:'dot'+(s.up?'':' off')}),el('b',null,s.id),el('span',{class:'mute'},(s.side==='legacy'?'旧 ':'新 ')+s.url),chip(s.up?'応答中':'停止','mute'))));
 const seal=m.seal;$('seal').replaceChildren(seal==='intact'?chip('取り込み時から変更なし','ok'):seal==='changed'?chip('変更あり！','fail'):chip('記録なし（cm doctor）','gap'));
 const tb=$('rows');tb.replaceChildren();
 for(const f of m.features||[]){
  const p=f.proof,o=open.has(f.id);
  tb.append(el('tr',{class:'f'+(o?' open':''),onclick:()=>{o?open.delete(f.id):open.add(f.id);render(JSON.parse(last))}},
   el('td',null,f.id),el('td',null,f.name),el('td',null,pipe(f.stage)),el('td',null,verdictChip(p&&p.verdict)),el('td',{class:'mute'},LABEL[f.stage]+'：'+f.detail)));
  if(o)tb.append(el('tr',{class:'open'},el('td',{colspan:5},detail(f))));
 }
 $('events').replaceChildren(...(m.events||[]).slice(0,20).map(e=>el('div',{class:'ev'},el('span',{class:'mute'},time(e.time)),el('span',null,chip(e.cmd+(e.id?' '+e.id:''),e.code>0?'fail':'info')),el('span',null,e.note||e.error||(e.code>0?'終了コード '+e.code:'完了')))));
 if(!(m.events||[]).length)$('events').textContent='まだ動きがありません。';
 $('assess').replaceChildren(assessView(m.assessment));
 const notes=[];(m.gaps||[]).forEach(g=>notes.push(['gap',g]));((m.doctor||{}).checks||[]).filter(k=>k.level!=='ok').forEach(k=>notes.push([k.level,k.text]));
 $('notes').replaceChildren(notes.length?el('ul',null,notes.slice(0,12).map(n=>el('li',null,chip(n[0]==='fail'?'要対応':n[0]==='warn'?'注意':'確認','warn'==n[0]?'warn':n[0]==='fail'?'fail':'gap'),' ',n[1]))):'なし');
}
function assessView(a){
 if(!a)return el('div',{class:'mute'},'`cm assess` で概況を作れます。');
 const kv=el('div',{class:'kv'});
 for(const k of a.components)kv.append(el('b',null,k.id),el('span',null,`${k.files} ファイル / ${k.lines.toLocaleString()} 行（${k.languages.slice(0,3).map(l=>l.ext+' '+l.lines).join('、')}）`));
 kv.append(el('b',null,'入口'),el('span',null,a.entries),el('b',null,'モジュール'),el('span',null,`${a.modules}（依存 ${a.edges}）`),el('b',null,'規則'),el('span',null,a.rules),el('b',null,'共有'),el('span',null,a.shared.length+' 件'));
 const box=el('div',null,kv);
 if(a.hotspots.length)box.append(el('div',{class:'mute',style:'margin-top:.5rem'},'多くから使われる: '+a.hotspots.slice(0,3).map(h=>h.module.split('/').pop()+'×'+h.dependents).join('、')));
 return box}
function detail(f){
 const d=f.detail_ext||{},wrap=el('div',{class:'detail'});
 if(f.proof){wrap.append(el('h3',null,'証明の内訳（'+f.proof.verdict+'）'),el('div',{class:'checks'},f.proof.checks.map(k=>el('div',null,chip(k.status==='pass'?'OK':k.status==='gap'?'穴':'NG',k.status),el('div',null,el('b',null,k.name),el('div',{class:'mute'},k.detail))))))}
 else wrap.append(el('h3',null,'証明'),el('div',{class:'mute'},'まだ比較（cm verify）がありません。'));
 if(f.todo&&f.todo.length)wrap.append(el('h3',null,'次にやること'),el('ul',null,f.todo.map(t=>el('li',null,t))));
 if((d.differences||[]).length){wrap.append(el('h3',null,`差異 ${d.differenceCount} 件`+(d.accepted?'（受け入れ済み）':'')));
  for(const x of d.differences)wrap.append(el('div',null,el('code',null,x.path),' ',el('span',{class:'mute'},`${x.old??''} → ${x.new??''}`),x.excerpt&&x.excerpt.length?el('pre',null,x.excerpt.join('\n')):null))}
 if(d.probe)wrap.append(el('h3',null,'新しい入力での比較（probe）'),el('div',null,`${d.probe.steps} 操作、差異 ${d.probe.differences} 件`));
 const t=Object.entries(d.tests||{});if(t.length)wrap.append(el('h3',null,'新側の試験'),el('div',null,t.map(([k,v])=>typeof v==='object'?`${k}: ${v.tests??'?'} 件、canary ${v.canary}`:`${k}: ${v}`).join(' / ')));
 if(f.hardening)wrap.append(el('h3',null,'強化'),el('div',null,f.hardening.detail));
 return wrap}
async function tick(){
 try{const r=await fetch('/api/model',{cache:'no-store'});const txt=await r.text();$('banner').style.display='none';$('dot').className='dot';
  const m=JSON.parse(txt);if(m.version!==lastV){lastV=m.version;last=txt;render(m);$('dot').className='dot pulse'}
  $('stamp').textContent='更新 '+time(m.generatedAt)+'（2 秒ごと）'}
 catch(e){$('banner').style.display='block';$('dot').className='dot off';$('stamp').textContent='切断'}
}
tick();setInterval(tick,2000);
</script></html>
"""
