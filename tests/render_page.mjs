// Renders the live page's script against a tiny DOM stand-in, then prints what each page drew. Stdin has the summary
// model (/api/model) and the parts a view asks for (/api/feature/<ID>, /api/map), as the server makes them.
import fs from 'node:fs';
const [, , jsPath] = process.argv;
const { model, parts, withMap, discover, preparing, clicks, review, visits, replies = {} } = JSON.parse(fs.readFileSync(0, 'utf8'));
class Node { constructor(t){this.nodeType=1;this.tag=t;this.children=[];this.attrs={};this.text='';this.style={};this.className='';this.value='';}
  append(...k){for(const x of k)this.children.push(typeof x==='string'?Object.assign(new Node('#text'),{text:x}):x)}
  replaceChildren(...k){this.children=[];this.append(...k)}
  setAttribute(k,v){this.attrs[k]=v} set textContent(v){this.children=[];this.text=String(v)} get textContent(){return this.text+this.children.map(c=>c.textContent).join('')}}
const ids = {}; const doc = {getElementById:id=>ids[id]??=new Node(id),createElement:t=>new Node(t),createTextNode:t=>Object.assign(new Node('#text'),{text:t})};
doc.createElementNS = (_,t)=>new Node(t);
globalThis.document = doc;
ids.stopServer = Object.assign(new Node('stopServer'), { dataset: { token: 'T0K' } });  // the page's token, as the server writes it
globalThis.location = {hash:''};
const asked = (globalThis.asked = []);  // the If-None-Match of each model request; after the first, the server says 304 (nothing changed)
const fetched = (globalThis.fetched = []);  // the parts asked for
let prepared = !preparing;  // with preparing, the first model request finds it still being built (503)
const posts = (globalThis.posts = []);  // what the page sent: each answer with its token
globalThis.fetch = async (url, opt) => {
  if (opt?.method === 'POST') {
    posts.push({ url, token: opt.headers['X-CM-Token'], body: JSON.parse(opt.body) });
    return { status: 200, ok: true, text: async () => JSON.stringify((replies[url] || []).shift() || {}) };
  }
  if (url === '/api/model' && !prepared) {
    prepared = true;
    return { status: 503, ok: false, text: async () => JSON.stringify({ error: 'ライブ画面のモデルを作成しています。しばらくお待ちください。' }) };
  }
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
  const out = {};
  if (preparing) {
    await tick();
    Object.assign(out, {preparing: $('view').textContent, preparingStamp: $('stamp').textContent, preparingBanner: $('banner').hidden});
  }
  await tick();
  Object.assign(out, {home: $('view').textContent, nav: $('nav-home').className});
  out.features = await go('#features');
  if (visits) {  // each page, then each button pressed on it ("#area/x|CRUD図"), or a line of the tree by its ▸ ("▸ x")
    // or by the rest of the line ("= x"): what the page shows at the end
    out.visits = {};
    for (const v of visits) {
      const [hash, ...press] = v.split('|');
      out.visits[v] = await go(hash);
      for (const text of press) {
        if (/^[▸=] /.test(text)) {
          const line = find($('view'), (n) => n.tag === 'summary' && n.textContent.slice(1).startsWith(text.slice(2)));
          line.onclick({ target: text[0] === '▸' ? find(line, (n) => n.className === 'twist') : line, preventDefault() {} });
          if (text[0] === '=') route();  // the browser's hashchange
        } else find($('view'), (n) => n.tag === 'button' && n.textContent.startsWith(text)).onclick();
        await settle();
        out.visits[v] = $('view').textContent;
      }
    }
    out.fetched = fetched;
    return out;
  }
  if (discover) {
    find($('view'), n => n.tag === 'button' && n.textContent.startsWith('コードのみ')).onclick();
    out.chipped = $('view').textContent;
    out.navCount = $('navCount').textContent;
    if (review) {
      const later = async () => { for (let i = 0; i < 20; i++) await settle(); };  // the answer is sent and the model asked again
      const labelled = (label) => find($('view'), (n) => n.attrs['aria-label'] === label);
      const press = async (text) => { await find($('view'), (n) => n.tag === 'button' && n.textContent.startsWith(text)).onclick(); await later(); };
      const fill = (label, value) => { const x = labelled(label); x.value = value; (x.oninput || x.onchange)(); };
      const box = labelled('F-002 を選ぶ'); box.checked = true; box.onchange();
      out.pickedButton = find($('view'), (n) => n.tag === 'button' && n.textContent.startsWith('選んだ案を確定')).textContent;
      await press('選んだ案を確定');
      out.listSaid = $('view').textContent;
      out.proposal = await go('#feature/F-002');
      fill('機能名', 'ログイン');
      await press('名前を変更');
      await press('除外する');  // without a reason
      out.warned = $('view').textContent;
      const entry = labelled('/logoff.do を選ぶ'); entry.checked = true; entry.onchange();
      fill('入口の移し先', 'new');
      fill('新しい機能の名前', 'ログオフ');
      await press('選んだ入口を移す');
      out.other = await go('#feature/F-003');
      fill('まとめる先の案', 'F-002');
      await press('この案をまとめる');
      out.followed = location.hash;
      out.posts = posts;
      out.fetched = fetched;
    }
    return out;
  }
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
    const diagram = () => find($('view'), n => classes(n).includes('diagram'))?.textContent ?? '';
    out.diagram = diagram();
    out.clicked = [];
    for (const text of clicks || []) {  // press each button whose text starts so, and keep what the page shows then
      find($('view'), n => n.tag === 'button' && n.textContent.startsWith(text)).onclick();
      out.clicked.push(diagram());
    }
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
const views = await new Function('find', 'count', 'classes', 'withMap', 'discover', 'preparing', 'clicks', 'review', 'visits', 'return (async()=>{'+src+';'+driver+'})()')(find, count, classes, withMap, discover, preparing, clicks, review, visits);
const out = {};
for (const id of ['sys','goal','systems','seal','stamp','navCount','banner','runs']) out[id] = (ids[id]?.textContent) ?? null;
console.log(JSON.stringify({...out,...views}, null, 1));
