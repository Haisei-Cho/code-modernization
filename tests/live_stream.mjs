// Runs the live page's script against a running `cm serve` with Node's own fetch and EventSource (a tiny DOM stand-in
// for the page), and prints a JSON line whenever what the page shows of the runs, or the model it has, changes.
// Usage: node --experimental-eventsource live_stream.mjs page.js http://127.0.0.1:PORT
import fs from 'node:fs';
const [, , jsPath, base] = process.argv;
class Node { constructor(t){this.nodeType=1;this.tag=t;this.children=[];this.attrs={};this.text='';this.style={};this.className='';this.value='';this.hidden=false;}
  append(...k){for(const x of k)this.children.push(typeof x==='string'?Object.assign(new Node('#text'),{text:x}):x)}
  replaceChildren(...k){this.children=[];this.append(...k)}
  setAttribute(k,v){this.attrs[k]=v} set textContent(v){this.children=[];this.text=String(v)} get textContent(){return this.text+this.children.map(c=>c.textContent).join('')}}
const ids = {};
globalThis.document = {getElementById:id=>ids[id]??=new Node(id),createElement:t=>new Node(t),createElementNS:(_,t)=>new Node(t),createTextNode:t=>Object.assign(new Node('#text'),{text:t})};
globalThis.location = {hash:'#history'};
const realFetch = globalThis.fetch, RealSource = globalThis.EventSource;
globalThis.fetch = (url, opt) => realFetch(base + url, opt);
globalThis.EventSource = class extends RealSource { constructor(url) { super(base + url); } };
const src = fs.readFileSync(jsPath, 'utf8');
const peek = new Function(src + ';return () => ({open: live.open, runs: $("runs").hidden ? "" : $("runs").textContent, version: model?.version ?? null});')();
let last = '';
setInterval(() => {
  const now = JSON.stringify(peek());
  if (now !== last) console.log((last = now));
}, 50);
setTimeout(() => process.exit(0), 60000);
process.stdin.on('end', () => process.exit(0)).resume();
