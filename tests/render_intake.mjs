// Runs the live page's script against a tiny DOM stand-in and walks the intake form: open, fill from a scan hit, check, apply.
import fs from 'node:fs';
const [, , jsPath] = process.argv;
class Node { constructor(t){this.nodeType=1;this.tag=t;this.children=[];this.attrs={};this.text='';this.style={};this.className='';this.value='';}
  append(...k){for(const x of k)this.children.push(typeof x==='string'?Object.assign(new Node('#text'),{text:x}):x)}
  replaceChildren(...k){this.children=[];this.append(...k)}
  setAttribute(k,v){this.attrs[k]=v} set textContent(v){this.children=[];this.text=String(v)} get textContent(){return this.text+this.children.map(c=>c.textContent).join('')}}
const ids = {}; globalThis.document = {getElementById:id=>ids[id]??=new Node(id),createElement:t=>new Node(t),createTextNode:t=>Object.assign(new Node('#text'),{text:t})};
const intake = {token:'T0K', exists:false, scan:{repos:[{path:'legacy/web',git:true,markers:['pom.xml'],side:'legacy'}],documents:[{path:'documents',count:2}]},
  form:{system:'',goal:'',components:[{id:'old-web',side:'legacy',path:'',stack:'',url:'',testOnly:false,start:'',reset:'',test:'',testReports:'',entryPaths:''},
        {id:'new-web',side:'target',path:'',stack:'',url:'',testOnly:false,start:'',reset:'',test:'',testReports:'',entryPaths:''}],
        documents:'',database:{kind:'',url:'',user:'',password:''},login:{user:'',password:''},constraints:''}};
const sent = [];
globalThis.fetch = async (url, opt) => {
  if (opt && opt.method === 'POST') { sent.push({url, token: opt.headers['X-CM-Token'], body: JSON.parse(opt.body)});
    return { json: async () => url.endsWith('/check') ? {ok:true,checks:[{level:'ok',text:'legacy/web/ があります'},{level:'warn',text:'new-web: 起動コマンドが見つかりません'}]}
      : {system:'shop',files:['AGENTS.md'],activePacks:['p1'],morePacksQuestions:{p1:['質問 1']}} }; }
  if (url === '/api/intake') return { json: async () => intake };
  return { text: async () => JSON.stringify({system:null,features:[],counts:{total:0,done:0,proven:0},next:{command:'/x modernize',reason:'r'},version:'v',generatedAt:'2026-12-14T01:00:00+00:00',events:[],systems:[]}) };
};
globalThis.setInterval = () => 0;
const find = (n, pred) => pred(n) ? n : n.children.map(c => find(c, pred)).find(Boolean);
const src = fs.readFileSync(jsPath, 'utf8');
const driver = `
 const sleep=()=>new Promise(r=>setTimeout(r,5));
 await tick();await sleep();
 const first=$('intakeView').textContent;
 const autoOpen=$('intakeView').style.display;
 await sleep();
 const hit=find($('intakeView'),n=>n.tag==='button'&&n.textContent==='旧に使う');
 hit.onclick();
 FORM.system='shop';FORM.components[0].start='run-old "a b"';
 const afterFill=FORM.components[0].path;
 await run('check');const checked=$('intakeOut').textContent;
 await run('apply');const applied=$('intakeOut').textContent;
 return {first,autoOpen,afterFill,checked,applied};`;
const result = await new Function('find', 'return (async()=>{' + src + ';' + driver + '})()')(find);
console.log(JSON.stringify({...result, sent}, null, 1));
