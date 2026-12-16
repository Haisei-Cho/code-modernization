// Renders the live page's script against a tiny DOM stand-in and a model on stdin, then prints what it drew.
import fs from 'node:fs';
const [, , jsPath] = process.argv;
const model = JSON.parse(fs.readFileSync(0, 'utf8'));
class Node { constructor(t){this.nodeType=1;this.tag=t;this.children=[];this.attrs={};this.text='';this.style={};this.className='';}
  append(...k){for(const x of k)this.children.push(typeof x==='string'?Object.assign(new Node('#text'),{text:x}):x)}
  replaceChildren(...k){this.children=[];this.append(...k)}
  setAttribute(k,v){this.attrs[k]=v} set textContent(v){this.children=[];this.text=String(v)} get textContent(){return this.text+this.children.map(c=>c.textContent).join('')}}
const ids = {}; const doc = {getElementById:id=>ids[id]??=new Node(id),createElement:t=>new Node(t),createTextNode:t=>Object.assign(new Node('#text'),{text:t})};
doc.createElementNS = (_,t)=>new Node(t);
globalThis.document = doc;
globalThis.location = {hash:''};
globalThis.fetch = async () => ({ text: async () => JSON.stringify(model) });
globalThis.setInterval = () => 0;
const src = fs.readFileSync(jsPath, 'utf8');
const driver = `
  await tick();
  if (model.modules) {
    location.hash='#feature/F-002';
    route();
    location.hash='#map';
    route();
    const graph=$('graph').textContent;
    const lines=$('graph').children[0].children[0].children.length;
    const agentPaths=(root)=>{let n=0;const walk=(x)=>{if(x.tag==='path'&&(x.attrs.class||'').split(' ').includes('agent'))n++;for(const c of x.children||[])walk(c)};walk(root);return n};
    const graphAgent=agentPaths($('graph'));
    $('common').checked=true;
    $('common').onchange();
    return {graph, lines, filtered:$('graph').textContent, detail:$('detail').textContent, graphAgent, detailAgent:agentPaths($('detail'))};
  }
  return {};
`;
const views = await new Function('return (async()=>{'+src+';'+driver+'})()')();
const out = {};
for (const id of ['sys','goal','flow','prog','waiting','waitingNote','next','systems','seal','rows','events','assess','notes','stamp','drawer']) out[id] = (ids[id]?.textContent) ?? null;
console.log(JSON.stringify({...out,...views}, null, 1));
