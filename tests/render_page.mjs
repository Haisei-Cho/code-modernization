// Renders the live page's script against a tiny DOM stand-in, then prints what each page drew. Stdin has the summary
// model (/api/model) and the parts a view asks for (/api/feature/<ID>, /api/map), as the server makes them.
import fs from 'node:fs';
const [, , jsPath] = process.argv;
const { model, parts, withMap } = JSON.parse(fs.readFileSync(0, 'utf8'));
class Node { constructor(t){this.nodeType=1;this.tag=t;this.children=[];this.attrs={};this.text='';this.style={};this.className='';this.value='';}
  append(...k){for(const x of k)this.children.push(typeof x==='string'?Object.assign(new Node('#text'),{text:x}):x)}
  replaceChildren(...k){this.children=[];this.append(...k)}
  setAttribute(k,v){this.attrs[k]=v} set textContent(v){this.children=[];this.text=String(v)} get textContent(){return this.text+this.children.map(c=>c.textContent).join('')}}
const ids = {}; const doc = {getElementById:id=>ids[id]??=new Node(id),createElement:t=>new Node(t),createTextNode:t=>Object.assign(new Node('#text'),{text:t})};
doc.createElementNS = (_,t)=>new Node(t);
globalThis.document = doc;
globalThis.location = {hash:''};
const asked = (globalThis.asked = []);  // the If-None-Match of each model request; after the first, the server says 304 (nothing changed)
const fetched = (globalThis.fetched = []);  // the parts asked for
globalThis.fetch = async (url, opt) => {
  if (url !== '/api/model') {
    if (url !== '/api/runs') fetched.push(url);
    return url in parts ? { status: 200, ok: true, text: async () => JSON.stringify(parts[url]) }
                        : { status: 404, ok: false, text: async () => JSON.stringify({ error: '機能が見つかりません' }) };
  }
  const tag = opt?.headers?.['If-None-Match'] ?? null; asked.push(tag);
  return tag ? { status: 304, text: async () => { throw new Error('a 304 has no body'); } } : { status: 200, ok: true, text: async () => JSON.stringify(model) }; };
globalThis.setInterval = () => 0;
const find = (n, pred) => pred(n) ? n : n.children.map(c => find(c, pred)).find(Boolean);
const count = (n, pred) => (pred(n) ? 1 : 0) + n.children.reduce((s, c) => s + count(c, pred), 0);
const classes = (n) => (n.className || n.attrs.class || '').split(' ');
const src = fs.readFileSync(jsPath, 'utf8');
const driver = `
  const settle = () => new Promise((r) => setTimeout(r, 0));  // the parts a view asked for have come
  const go = async (hash) => { location.hash = hash; route(); await settle(); return $('view').textContent; };
  const input = (type) => find($('view'), n => n.tag === 'input' && n.attrs.type === type);
  await tick();
  const out = {home: $('view').textContent, nav: $('nav-home').className};
  out.features = await go('#features');
  const search = input('search');
  search.value = 'second'; search.oninput();
  out.searched = $('view').textContent;
  search.value = ''; search.oninput();
  find($('view'), n => n.tag === 'button' && n.textContent.startsWith('差異の判断待ち')).onclick();
  out.chipped = $('view').textContent;
  out.history = await go('#history');
  if (withMap) {
    location.hash = '#feature/F-002'; route();
    out.loading = $('view').textContent;
    out.detail = await go('#feature/F-002');
    out.detailAgent = count($('view'), n => n.tag === 'path' && classes(n).includes('agent'));
    out.agentNodes = count($('view'), n => classes(n).includes('node') && classes(n).includes('agent'));
    out.paths = count($('view'), n => n.tag === 'path');
    out.map = await go('#map');
    const common = input('checkbox');
    common.checked = true; common.onchange();
    out.filtered = $('view').textContent;
    out.data = await go('#data');
    out.dataAgent = count($('view'), n => classes(n).includes('mode') && classes(n).includes('agent'));
  }
  out.missing = await go('#feature/F-404');
  const before = $('view').textContent;
  await tick();  // the model has not changed: a 304, nothing parsed or redrawn, no error shown
  out.unchanged = $('view').textContent === before && $('banner').hidden !== false;
  out.asked = asked;
  out.fetched = fetched;
  return out;
`;
const views = await new Function('find', 'count', 'classes', 'withMap', 'return (async()=>{'+src+';'+driver+'})()')(find, count, classes, withMap);
const out = {};
for (const id of ['sys','goal','systems','seal','stamp','navCount','banner','runs']) out[id] = (ids[id]?.textContent) ?? null;
console.log(JSON.stringify({...out,...views}, null, 1));
