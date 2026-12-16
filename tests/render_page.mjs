// Renders the live page's script against a tiny DOM stand-in and a model on stdin, then prints what each page drew.
import fs from 'node:fs';
const [, , jsPath] = process.argv;
const model = JSON.parse(fs.readFileSync(0, 'utf8'));
class Node { constructor(t){this.nodeType=1;this.tag=t;this.children=[];this.attrs={};this.text='';this.style={};this.className='';this.value='';}
  append(...k){for(const x of k)this.children.push(typeof x==='string'?Object.assign(new Node('#text'),{text:x}):x)}
  replaceChildren(...k){this.children=[];this.append(...k)}
  setAttribute(k,v){this.attrs[k]=v} set textContent(v){this.children=[];this.text=String(v)} get textContent(){return this.text+this.children.map(c=>c.textContent).join('')}}
const ids = {}; const doc = {getElementById:id=>ids[id]??=new Node(id),createElement:t=>new Node(t),createTextNode:t=>Object.assign(new Node('#text'),{text:t})};
doc.createElementNS = (_,t)=>new Node(t);
globalThis.document = doc;
globalThis.location = {hash:''};
const asked = (globalThis.asked = []);  // the If-None-Match of each request; after the first, the server says 304 (nothing changed)
globalThis.fetch = async (url, opt) => { const tag = opt?.headers?.['If-None-Match'] ?? null; asked.push(tag);
  return tag ? { status: 304, text: async () => { throw new Error('a 304 has no body'); } } : { status: 200, text: async () => JSON.stringify(model) }; };
globalThis.setInterval = () => 0;
const find = (n, pred) => pred(n) ? n : n.children.map(c => find(c, pred)).find(Boolean);
const count = (n, pred) => (pred(n) ? 1 : 0) + n.children.reduce((s, c) => s + count(c, pred), 0);
const classes = (n) => (n.className || n.attrs.class || '').split(' ');
const src = fs.readFileSync(jsPath, 'utf8');
const driver = `
  const go = (hash) => { location.hash = hash; route(); return $('view').textContent; };
  const input = (type) => find($('view'), n => n.tag === 'input' && n.attrs.type === type);
  await tick();
  const out = {home: $('view').textContent, nav: $('nav-home').className};
  out.features = go('#features');
  const search = input('search');
  search.value = 'second'; search.oninput();
  out.searched = $('view').textContent;
  search.value = ''; search.oninput();
  find($('view'), n => n.tag === 'button' && n.textContent.startsWith('差異の判断待ち')).onclick();
  out.chipped = $('view').textContent;
  out.history = go('#history');
  if (model.files) {
    out.detail = go('#feature/F-002');
    out.detailAgent = count($('view'), n => n.tag === 'path' && classes(n).includes('agent'));
    out.agentNodes = count($('view'), n => classes(n).includes('node') && classes(n).includes('agent'));
    out.paths = count($('view'), n => n.tag === 'path');
    out.map = go('#map');
    const common = input('checkbox');
    common.checked = true; common.onchange();
    out.filtered = $('view').textContent;
    out.data = go('#data');
    out.dataAgent = count($('view'), n => classes(n).includes('mode') && classes(n).includes('agent'));
  }
  out.missing = go('#feature/F-404');
  const before = $('view').textContent;
  await tick();  // the model has not changed: a 304, nothing parsed or redrawn, no error shown
  out.unchanged = $('view').textContent === before && $('banner').hidden !== false;
  out.asked = asked;
  return out;
`;
const views = await new Function('find', 'count', 'classes', 'return (async()=>{'+src+';'+driver+'})()')(find, count, classes);
const out = {};
for (const id of ['sys','goal','systems','seal','stamp','navCount','banner']) out[id] = (ids[id]?.textContent) ?? null;
console.log(JSON.stringify({...out,...views}, null, 1));
