// Renders the live page's script against a tiny DOM stand-in and a model on stdin, then prints what it drew.
import fs from 'node:fs';
const [, , jsPath] = process.argv;
const model = JSON.parse(fs.readFileSync(0, 'utf8'));
class Node { constructor(t){this.nodeType=1;this.tag=t;this.children=[];this.attrs={};this.text='';this.style={};this.className='';}
  append(...k){for(const x of k)this.children.push(typeof x==='string'?Object.assign(new Node('#text'),{text:x}):x)}
  replaceChildren(...k){this.children=[];this.append(...k)}
  setAttribute(k,v){this.attrs[k]=v} set textContent(v){this.children=[];this.text=String(v)} get textContent(){return this.text+this.children.map(c=>c.textContent).join('')}}
const ids = {}; const doc = {getElementById:id=>ids[id]??=new Node(id),createElement:t=>new Node(t),createTextNode:t=>Object.assign(new Node('#text'),{text:t})};
globalThis.document = doc; 
globalThis.fetch = async () => ({ text: async () => JSON.stringify(model) });
globalThis.setInterval = () => 0;
const src = fs.readFileSync(jsPath, 'utf8');
await new Promise(r => { globalThis.__done = r; new Function(src + ';tick().then(()=>__done())')(); });
const out = {};
for (const id of ['sys','goal','flow','prog','waiting','waitingNote','next','systems','seal','rows','events','assess','notes','stamp','drawer']) out[id] = (ids[id]?.textContent) ?? null;
console.log(JSON.stringify(out, null, 1));
