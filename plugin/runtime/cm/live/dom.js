// What every page is drawn with: the live page and the pages of `cm report --features` (report.js).
const $ = (id) => document.getElementById(id);
function el(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const x of kids.flat(Infinity)) {
    if (x != null && x !== false) e.append(x.nodeType ? x : document.createTextNode(String(x)));
  }
  return e;
}
// replaceChildren would draw a null or false as the text "null" / "false": the parts a view leaves out are dropped
const put = (node, ...kids) => node.replaceChildren(...kids.flat(Infinity).filter((x) => x != null && x !== false));
const div = (cls, ...kids) => el('div', { class: cls }, ...kids);
const span = (cls, ...kids) => el('span', { class: cls }, ...kids);
const small = (...kids) => el('small', null, ...kids);
const bold = (...kids) => el('b', null, ...kids);
const heading = (...kids) => el('h2', null, ...kids);
const num = (n) => (n ?? 0).toLocaleString('ja-JP');
const icon = (kind, mark) => span('icon ' + kind, mark);
const badge = (kind, mark, text) => span('badge ' + kind, el('i', null, mark), text);
const card = (title, note, ...kids) =>
  el('section', { class: 'card' }, div('cardHead', heading(title), note ? small(note) : null), ...kids);
const pageHead = (title, note, ...right) =>
  div('pageHead', div('', el('h1', null, title), note ? el('p', null, note) : null), right.length ? div('', ...right) : null);
const fileName = (path) => path.split('/').pop();
// a long URL or path may break after a slash, not in the middle of a word
const breakable = (text) => String(text ?? '').split(/(?<=\/)/).flatMap((x, i) => (i ? [el('wbr'), x] : [x]));
const folder = (path) => path.split('/').slice(0, -1).join('/');

// the words and marks both use
const BY = { document: '機能一覧', guard: '権限', menu: 'メニュー', folder: 'フォルダ', tables: 'テーブル', common: '共通', given: '人の指定', none: '手がかりなし' };
const BY_HINT = {
  document: '機能一覧の大分類・中分類の列から',
  guard: 'コードが確かめる権限の名前から',
  menu: 'メニューの見出しから',
  folder: 'URL やファイルのフォルダから（同じフォルダの機能の多くがこの業務）',
  tables: '使うテーブルから（そのテーブルを書く機能の多くがこの業務）',
  common: '3 つ以上の業務から開かれ、自分の権限やメニューを持たない画面',
  given: '人が指定した業務',
  none: 'フォルダのほかに手がかりがありません',
};
const byBadge = (by, why) => el('span', { class: 'byBadge by-' + by, title: (BY_HINT[by] || '') + (why ? '\n' + why : '') }, BY[by] || by);
const PART = { screen: '同じ画面の操作', operation: '画面のない操作', child: 'この機能からだけ開く画面', member: 'まとめて開く画面' };
const NAMED = {
  document: '機能一覧の行',
  link: 'リンクの文字',
  title: '画面のタイトル',
  comment: 'コードのコメント',
  table: '画面をまとめる表やフォルダ',
  agent: 'AI の提案',
  given: 'まとめたときに付けた名前',
  entry: 'URL・コード上の名前',
};
const LETTER = { C: '登録', R: '照会', U: '更新', D: '削除', X: '実行', W: '書き込み' };
const crud = (letters, agent) =>
  span('crud' + (agent ? ' agent' : ''), [...letters].map((c) => el('i', { class: 'c-' + c, title: LETTER[c] || c }, c)));
