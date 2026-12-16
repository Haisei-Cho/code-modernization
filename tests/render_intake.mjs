// Runs the live page's script against a tiny DOM stand-in and walks the setup one question at a time: open with the
// suggested answers, fill from a scan hit, answer a pack's question, check, apply.
import fs from 'node:fs';
const [, , jsPath] = process.argv;
class Node { constructor(t){this.nodeType=1;this.tag=t;this.children=[];this.attrs={};this.text='';this.style={};this.className='';this.value='';}
  append(...k){for(const x of k)this.children.push(typeof x==='string'?Object.assign(new Node('#text'),{text:x}):x)}
  replaceChildren(...k){this.children=[];this.append(...k)}
  setAttribute(k,v){this.attrs[k]=v} set textContent(v){this.children=[];this.text=String(v)} get textContent(){return this.text+this.children.map(c=>c.textContent).join('')}}
const ids = {}; globalThis.document = {getElementById:id=>ids[id]??=new Node(id),createElement:t=>new Node(t),createTextNode:t=>Object.assign(new Node('#text'),{text:t})};
const intake = {token:'T0K', exists:false, scan:{repos:[{path:'legacy/web',git:true,markers:['pom.xml'],side:'legacy'}],documents:[{path:'documents',count:2}]},
  form:{system:'shop-folder',goal:'',components:[{id:'old-web',side:'legacy',path:'',stack:'',artifacts:'',url:'',entryPaths:'',start:'',testOnly:false,reset:''},
        {id:'new-web',side:'target',path:'modernized/web',stack:''}],
        documents:'documents',database:{kind:'',url:'',user:'',password:''},login:{user:'',password:''},constraints:'',packAnswers:[]}};
const sent = [];
globalThis.fetch = async (url, opt) => {
  if (opt && opt.method === 'POST') { sent.push({url, token: opt.headers['X-CM-Token'], body: JSON.parse(opt.body)});
    return { json: async () => url.endsWith('/preview') ? {agents:'# shop'+String.fromCharCode(10)+'旧コードは変更しない',activePacks:['p1'],questions:[{pack:'p1',question:'質問 1'}]}
      : url.endsWith('/check') ? {ok:true,checks:[{level:'ok',text:'legacy/web/ が見つかりました'},{level:'info',text:'new-web: modernized/web/ はまだありません'}]}
      : {system:'shop',files:['AGENTS.md'],activePacks:['p1'],doctor:{ok:true,checks:[{level:'ok',id:'python',text:'Python'},{level:'warn',id:'env-DB_PASSWORD',text:'環境変数 DB_PASSWORD: 値がありません'}]}} }; }
  if (url === '/api/intake') return { json: async () => intake };
  return { text: async () => JSON.stringify({system:null,features:[],counts:{total:0,done:0,proven:0},next:{command:'/x modernize',reason:'r'},version:'v',generatedAt:'2026-12-14T01:00:00+00:00',events:[],systems:[]}) };
};
globalThis.setInterval = () => 0;
const find = (n, pred) => pred(n) ? n : n.children.map(c => find(c, pred)).find(Boolean);
const src = fs.readFileSync(jsPath, 'utf8');
const driver = `
 const sleep=()=>new Promise(r=>setTimeout(r,20));
 await tick();await sleep();
 const shown=()=>$('stepCard').textContent, next=()=>find($('stepCard'),n=>n.tag==='button'&&n.textContent==='次へ →').onclick();
 const first=$('intakeView').textContent+shown(), progress=$('progress').textContent;
 const autoOpen=$('intakeView').style.display, suggested=FORM.system;
 FORM.system='受注管理';FORM.goal='移行する';
 next();const legacy=shown();
 find($('stepCard'),n=>n.tag==='button'&&n.textContent==='旧コードに設定').onclick();
 const afterFill=FORM.components[0].path;
 next();const docs=shown();
 next();const url=shown();FORM.components[0].url='http://localhost:18080';
 next();const before=shown();FORM.components[0].testOnly=true;drawStep();const data=shown();
 next();const login=shown();
 next();const target=shown();FORM.components[1].stack='new';
 next();find($('stepCard'),n=>n.tag==='button'&&n.textContent.startsWith('＋ 文字コード')).onclick();const constraints=FORM.constraints;
 next();const asking=shown()+$('packQs').textContent;await sleep();const packs=$('packQs').textContent;
 const field=find($('packQs'),n=>n.tag==='textarea');field.value='lib/ にあります';field.oninput();
 next();await sleep();await sleep();
 const checked=$('intakeOut').textContent,preview=$('pv').textContent,steps=$('stepper').textContent,last=shown();
 await run('apply');const applied=$('intakeOut').textContent;
 return {first,progress,autoOpen,suggested,legacy,afterFill,docs,url,before,data,login,target,constraints,asking,packs,checked,preview,steps,last,applied};`;
const result = await new Function('find', 'return (async()=>{' + src + ';' + driver + '})()')(find);
console.log(JSON.stringify({...result, sent}, null, 1));
