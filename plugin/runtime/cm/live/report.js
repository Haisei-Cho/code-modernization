// The pages of `cm report --features`: the same deliverables as the live page, as files that open without a server.
// Each page has its data in CM; the pages about the whole system also load assets/overview.js (OVERVIEW).
const at = (path) => CM.root + path;
const featureHref = (fid) => at('features/' + encodeURIComponent(fid) + '.html');
const areaHref = (key) => (key in CM.areaPages ? at('areas/' + CM.areaPages[key]) : null);
const go = (href) => href && (location.href = href);
const openFeature = (fid) => go(featureHref(fid));
const openArea = (key) => go(areaHref(key));
const areaLink = (key, name) => (areaHref(key) ? el('a', { href: areaHref(key) }, name) : span('', name));
const STATE = { confirmed: '確定', proposed: '案', excluded: '除外' };
const none = (text) => el('p', { class: 'mute' }, text);
const row = (...cells) => el('tr', null, cells);
const cell = (cls, ...kids) => el('td', { class: cls || null }, ...kids);
const table = (heads, rows, cls) =>
  div('tableWrap', el('table', { class: cls }, el('thead', null, el('tr', null, heads.map((t) => el('th', null, t)))), el('tbody', null, rows)));

const isWrite = (letters) => /[CUDXW]/.test(letters);
const writesOf = (f) => Object.entries(f.crud || {}).filter(([, c]) => isWrite(c));
const readsOf = (f) => Object.keys(f.crud || {}).length - writesOf(f).length;
const lookup = () => {
  const names = new Map(OVERVIEW.areas.map((a) => [a.key, a.name]));
  const areas = new Map(OVERVIEW.features.map((f) => [f.id, f.area]));
  return { name: (k) => names.get(k) || k, areaOf: (fid) => areas.get(fid) };
};

// 業務機能構成表: 大分類 and 中分類 merged over their features
function structure(feats, withArea) {
  const names = lookup();
  const order = new Map(OVERVIEW.areas.map((a, i) => [a.key, i]));
  const sorted = [...feats].sort((a, b) => (order.get(a.area) ?? 1e9) - (order.get(b.area) ?? 1e9)
    || !a.sub - !b.sub || (a.sub || '').localeCompare(b.sub || '') || a.id.localeCompare(b.id));
  const run = (i, same) => {
    if (i && same(sorted[i - 1], sorted[i])) return 0; // the cell above covers this row
    let n = 1;
    while (i + n < sorted.length && same(sorted[i], sorted[i + n])) n++;
    return n;
  };
  const rows = sorted.map((f, i) => {
    const a = withArea ? run(i, (x, y) => x.area === y.area) : 0;
    const s = run(i, (x, y) => x.area === y.area && (x.sub || '') === (y.sub || ''));
    const changed = writesOf(f);
    return row(
      a ? el('td', { class: 'rs', rowspan: a }, areaLink(f.area, names.name(f.area)), small(' ' + a)) : null,
      s ? el('td', { class: 'rs', rowspan: s }, f.sub || '（中分類なし）', small(' ' + s)) : null,
      cell('mono', el('a', { href: featureHref(f.id) }, f.id)),
      cell('fname', el('a', { href: featureHref(f.id) }, f.name), f.parts ? small('　＋' + f.parts) : null),
      cell('', STATE[f.status] || f.status),
      cell('num', num(f.entries)),
      cell('', changed.slice(0, 6).map(([t, c]) => span('tbl', t, ' ', crud(c.replace('R', '') || c))),
        changed.length > 6 ? small('ほか ' + (changed.length - 6)) : null, readsOf(f) ? small(' 読む ' + readsOf(f)) : null),
      cell('num', CM.cases[f.id] ? num(CM.cases[f.id]) : '—'));
  });
  return table([...(withArea ? ['大分類（業務）'] : []), '中分類', '機能ID', '機能（小分類）', '状態', '入口', '書くデータ', 'テストケース'], rows, 'structure');
}

// ---- the whole system
function drawIndex() {
  const listed = OVERVIEW.features.filter((f) => !f.unused);
  const unused = OVERVIEW.features.filter((f) => f.unused);
  const names = lookup();
  const holder = div('');
  const fill = (q) => {
    const hit = listed.filter((f) => !q || [f.id, f.name, f.sub, names.name(f.area)].some((t) => String(t || '').toLowerCase().includes(q)));
    put(holder, hit.length ? structure(hit, true) : none('条件に合う機能はありません。'));
  };
  fill('');
  const counts = [['業務', OVERVIEW.areas.length], ['機能', listed.length], ['確定した機能', listed.filter((f) => f.status === 'confirmed').length],
    ['テストケース', Object.values(CM.cases).reduce((a, b) => a + b, 0)]];
  return [
    pageHead('業務機能構成表', '機能を 大分類（業務）▸ 中分類 ▸ 機能 に分けた一覧です。機能を開くと、画面遷移図・プログラム構成図・CRUD・テストケースがあります。'),
    div('stats', counts.map(([k, n]) => div('stat', small(k), bold(num(n))))),
    card('業務の一覧', num(OVERVIEW.areas.length) + ' 業務',
      table(['業務（大分類）', '推定の根拠', '機能', '確定'], OVERVIEW.areas.map((a) =>
        row(cell('', areaLink(a.key, a.name)), cell('', byBadge(a.by)), cell('num', num(a.features)), cell('num', num(a.confirmed)))))),
    div('toolbar', heading('機能の一覧'), el('input', { type: 'search', placeholder: 'ID・機能名・業務で絞り込み', 'aria-label': '機能を絞り込む',
      oninput: (e) => fill(e.target.value.trim().toLowerCase()) })),
    holder,
    unused.length
      ? card('未使用の候補', num(unused.length) + ' 件 · 開くリンクも名前も、ほかのコードに見つからない画面',
          table(['機能ID', '画面', '入口'], unused.map((f) =>
            row(cell('mono', el('a', { href: featureHref(f.id) }, f.id)), cell('', f.name), cell('path', breakable(f.url))))))
      : null,
  ];
}
function drawArea() {
  const feats = OVERVIEW.features.filter((f) => f.area === CM.area && !f.unused);
  const names = lookup();
  const graph = div('');
  DG.areaGraph(graph, CM.area, feats, names, openFeature, openArea);
  return [
    pageHead(names.name(CM.area), '機能 ' + num(feats.length) + ' 件'),
    heading('業務機能構成表'), structure(feats, false),
    card('機能関連図', '業務の中と外への、画面のつながり', graph),
    heading('CRUD図'), DG.areaCrud(CM.area, feats, OVERVIEW.tables, openFeature),
  ];
}
const drawCrud = () => [
  pageHead('CRUD図', 'テーブルを、主に書く業務ごとにまとめ、どの業務が何をするか（C 登録・R 照会・U 更新・D 削除・X 実行・W 書き込み）を示します。緑のセルはそのテーブルを持つ業務です。'),
  OVERVIEW.everyone.length ? small('どの業務も読むテーブル（行にはありません）: ' + OVERVIEW.everyone.join('、')) : null,
  DG.dataMap(OVERVIEW.tables, OVERVIEW.areas, lookup(), '', Infinity),
];
const drawRelations = () => [
  pageHead('業務関連図', '行の業務から列の業務へのつながりの数です。色が濃いほど多く、クリックすると行の業務を開きます。'),
  card('画面のつながり（リンク・ボタン・転送）', null, DG.areaMatrix(OVERVIEW.relations, OVERVIEW.areas, '遷移', openArea)),
  card('データのつながり（書く業務 → 読む業務）', null, DG.areaMatrix(OVERVIEW.relations, OVERVIEW.areas, 'データ', openArea)),
];
function drawCommon() {
  const c = OVERVIEW.common, names = lookup();
  const listOf = (heads, rows) => (rows.length ? table(heads, rows) : none('ありません。'));
  return [
    pageHead('共通部品一覧', '1 つの業務のものではない画面・プログラム・データです。'),
    card('共通画面', num(c.screens.length) + ' 件 · 3 つ以上の業務から開かれる',
      listOf(['機能', 'この画面の業務', '開く業務'], c.screens.map((s) =>
        row(cell('', el('a', { href: featureHref(s.id) }, span('mono', s.id), ' ', s.name)), cell('', s.area ? names.name(s.area) : '共通'), cell('', s.areas.map(names.name).join('、')))))),
    card('共通部品（プログラム）', num(c.partsTotal) + ' 件 · 3 つ以上の業務のコードから呼ばれる',
      listOf(['ファイル', '使う業務'], c.parts.map((p) => row(cell('path', breakable(p.path)), cell('num', p.areas)))),
      c.partsTotal > c.parts.length ? small('ほか ' + num(c.partsTotal - c.parts.length) + ' 件') : null),
    card('マスタの候補（データ）', num(c.masters.length) + ' 件 · 1 つの業務が書き、多くの業務が読む',
      listOf(['テーブル', '書く業務', '読む業務'], c.masters.map((t) =>
        row(cell('mono', t.id, t.label ? small('　' + t.label) : null), cell('', names.name(t.owner)), cell('num', t.readers))))),
  ];
}

// ---- one feature
const RESULT = { same: ['good', '✓', '新システムと一致'], different: ['serious', '!', '新システムと差異'], pending: ['', '○', '新システムと未比較'] };
const HOW = { http: ['⇄', 'HTTP'], browser: ['▣', 'ブラウザ'], batch: ['≡', 'バッチ'] };
function casesCard(t) {
  if (!t.cases.length)
    return card('テストケース', null, none('まだありません。旧システムの動作を記録すると（ベースライン）、手順と期待結果がここに載ります。'));
  const step = (s, i) => row(cell('num', i + 1), cell('mono', s.id), cell('path', s.does.map((x) => div('', breakable(x)))),
    cell('', s.input.length ? s.input.map(([k, v]) => div('', span('mono', k), ' = ', v)) : small('—')),
    cell('', s.expect.length ? s.expect.map(([k, v]) => div('', small(k + '　'), v)) : small('未記録')));
  return card('テストケース', num(t.cases.length) + ' 件 · 期待結果は、稼働中の旧システムで観測した結果',
    t.problem ? el('p', null, badge('warn', '!', t.problem)) : null,
    t.cases.map((c) => div('case',
      div('caseHead', bold(span('mono', c.id)), badge('', ...HOW[c.kind]), c.writes ? badge('warn', '!', 'データを更新') : null, badge(...RESULT[c.state]),
        c.rules.length ? small('業務ルール: ' + c.rules.join('、')) : null),
      table(['#', 'ステップ', '操作', '入力', '期待結果'], c.steps.map(step)),
      c.data.length ? div('', small('データの変化（旧システム）'), el('pre', null, c.data.join('\n'))) : null)));
}
function dataCard(f) {
  const changed = f.tables.filter((t) => isWrite(t.crud)), read = f.tables.filter((t) => !isWrite(t.crud));
  return card('CRUD', num(changed.length) + ' 件を書き換え · ' + num(read.length) + ' 件を読むだけ', f.tables.length
    ? table(['テーブル', '名称', 'CRUD'], [...changed, ...read].map((t) => row(cell('mono', t.id.replace(/^db:/, '')), cell('', t.label || ''), cell('', crud(t.crud, t.agent)))))
    : none('入口からたどれるデータはありません（SQL の文字列を使わない読み書きは、ここに出ません）。'));
}
function screensCard(f) {
  return card('画面', num(f.screens.length) + ' 件', f.screens.length
    ? table(['画面', '入力項目', 'ボタン', 'ファイル'], f.screens.map((s) => row(cell('', bold(s.title || fileName(s.module))),
        cell('', s.fields.join('、') || small('—')), cell('', s.buttons.join('、') || small('—')), cell('path', breakable(s.module)))))
    : none('この機能は画面を持たないか、コードから読み取れませんでした。'));
}
function partsCard(f) {
  if (!f.parts.length) return null;
  const rows = Object.keys(PART).flatMap((k) => f.parts.filter((p) => p.kind === k).map((p) =>
    row(cell('', PART[k]), cell('', p.name), cell('mute', breakable(p.why)), cell('num', num(p.entries.length)))));
  return card('この機能に含まれるもの', num(f.parts.length) + ' 件 · だれが開くか・呼ぶかからまとめました', table(['種類', '名前', '理由', '入口'], rows));
}
function entriesCard(f) {
  return card('入口', num(f.entries.length) + ' 件', table(['入口', '画面の文字', '書くデータ', '場所'], f.entries.map((e) =>
    row(cell('path', breakable(e.name)), cell('', (e.words || []).join('、') || small('—')),
      cell('', writesOf(e).map(([t, c]) => div('', crud(c), ' ', span('mono', t.replace(/^db:/, ''))))),
      cell('path', e.path ? breakable(e.path + ':' + e.line) : '')))),
    f.manyEntries ? small('入口が多いため、入口ごとのデータは省いています（機能全体のデータは「CRUD」）。') : null);
}
function drawFeature() {
  const f = CM.data;
  const flow = div(''), code = div('');
  DG.flow(flow, f, openFeature, openArea);
  DG.code(code, f);
  const summary = f.notes.summary;
  return [
    div('crumbs', el('a', { href: at('index.html') }, '業務機能構成表'), ' › ', f.area ? [areaLink(f.area.key, f.areaName), ' › '] : null, f.sub?.key ? f.sub.key + ' › ' : null, f.id),
    div('pageHead',
      div('', el('h1', null, span('mono id', f.id), f.name),
        el('p', null, STATE[f.status] || f.status, '　·　名前の出典 ', NAMED[f.named.by] || '—', '　·　入口 ' + num(f.entries.length), f.reason ? '　·　理由 ' + f.reason : null)),
      div('turn', CM.prev ? el('a', { href: featureHref(CM.prev) }, '‹ ' + CM.prev) : null, CM.next ? el('a', { href: featureHref(CM.next) }, CM.next + ' ›') : null)),
    summary.length ? card('この機能は何か', 'AI がコードを読んで書いた説明', el('ul', { class: 'tasks' }, summary.map((x) => el('li', null, x.text, small('　' + x.where))))) : null,
    card('画面遷移図', '画面と、画面から呼ぶ操作・行き先', flow),
    card('プログラム構成図', '入口 → この機能の処理 → 共通部品 → テーブル', code),
    dataCard(f), screensCard(f), partsCard(f), entriesCard(f),
    f.rules.length ? card('業務ルール', num(f.rules.length) + ' 件', table(['ID', 'ルール', '根拠'], f.rules.map((r) =>
      row(cell('mono', r.id), cell('', r.text), cell('path', breakable(r.path + ':' + r.line)))))) : null,
    casesCard(f.tests),
    card('ファイル', num(f.fileCount) + ' 件', el('ul', { class: 'paths mono' }, f.files.map((x) => el('li', null, breakable(x.path)))),
      f.fileCount > f.files.length ? small('ほか ' + num(f.fileCount - f.files.length) + ' 件') : null),
    f.gapCount ? card('調査で分からなかったこと', num(f.gapCount) + ' 件', el('ul', { class: 'tasks' }, f.gaps.map((t) => el('li', null, t))),
      f.gapCount > f.gaps.length ? small('ほか ' + num(f.gapCount - f.gaps.length) + ' 件') : null) : null,
  ];
}

const PAGES = { index: ['業務機能構成表', drawIndex], crud: ['CRUD図', drawCrud], relations: ['業務関連図', drawRelations], common: ['共通部品一覧', drawCommon] };
const drawPage = PAGES[CM.page]?.[1] || { area: drawArea, feature: drawFeature }[CM.page];
put($('top'), bold(CM.system),
  el('nav', null, Object.entries(PAGES).map(([k, [title]]) => el('a', { href: at(k + '.html'), class: k === CM.page || (k === 'index' && !PAGES[CM.page]) ? 'here' : null }, title))),
  small('作成 ' + CM.time));
put($('view'), drawPage());
