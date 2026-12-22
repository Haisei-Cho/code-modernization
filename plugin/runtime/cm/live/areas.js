// ---- the inventory by 業務 (ADR 0022), laid out as an SI's deliverables: 業務機能構成表 (大分類 ▸ 中分類 ▸ 機能, with
// a 業務's 機能関連図 and CRUD図), the CRUD図 of the whole system (テーブル × 業務), the 業務関連図 (業務 × 業務) and the
// 共通部品一覧. All of it comes from /api/areas, asked once per model version.
const BY = { document: '機能一覧', guard: '権限', menu: 'メニュー', folder: 'フォルダ', tables: 'テーブル', common: '共通', given: '人の指定', none: '手がかりなし' };
const BY_HINT = {
  document: '機能一覧の大分類・中分類の列から',
  guard: 'コードが確かめる権限の名前から',
  menu: 'メニューの見出しから',
  folder: 'URL やファイルのフォルダから（同じフォルダの機能の多くがこの業務）',
  tables: '使うテーブルから（そのテーブルを書く機能の多くがこの業務）',
  common: '3 つ以上の業務から開かれる画面',
  given: '人が指定した業務',
  none: 'フォルダのほかに手がかりがありません',
};
const areaUi = { tab: 'list', relation: '遷移', table: '', moveTo: '', picked: new Set(), said: '', failed: false, busy: false, renaming: false };
let areaData = null; // the overview of the current model version, with its lookups

function overview() {
  const d = part('/api/areas');
  if (!d || d.error) return d;
  if (areaData?.src !== d) {
    const feats = new Map(d.features.map((f) => [f.id, f]));
    const names = new Map(d.areas.map((a) => [a.key, a.name]));
    areaData = { src: d, feats, names, lookup: { name: (k) => names.get(k) || k, areaOf: (fid) => feats.get(fid)?.area } };
  }
  return d;
}
const byBadge = (by, why) => el('span', { class: 'byBadge by-' + by, title: (BY_HINT[by] || '') + (why ? '\n' + why : '') }, BY[by] || by);
const areaHref = (key, sub) => '#area/' + encodeURIComponent(key) + (sub != null ? '/' + encodeURIComponent(sub) : '');
const statusDot = (f) =>
  f.status === 'confirmed' ? span('ok', '確定') : f.status === 'excluded' ? span('mute', '除外') : f.review ? badge('serious', '!', '確認') : span('mute', '案');

// the tree: 大分類 ▸ 中分類 ▸ 機能, always beside the 業務 pages
function areaTree(d, key, sub, fid) {
  return el('nav', { class: 'tree', 'aria-label': '業務の階層' },
    el('a', { class: 'leaf top' + (key == null ? ' sel' : ''), href: '#areas' }, '業務の一覧', span('count', d.areas.length + ' 業務')),
    d.areas.map((a) => {
      const open = a.key === key;
      const details = el('details', open ? { open: true } : null,
        el('summary', { class: open && sub == null && !fid ? 'sel' : '' },
          el('a', { href: areaHref(a.key) }, a.name), span('count', a.review ? badge('serious', '!', a.review) : null, ' ' + num(a.features))),
        open
          ? a.subs.map((s) => {
              const fs = d.features.filter((f) => f.area === a.key && (f.sub || '') === s.key);
              const here = sub === s.key;
              return el('details', here || a.subs.length === 1 || fid ? { open: true } : null,
                el('summary', { class: here && !fid ? 'sel' : '' }, el('a', { href: areaHref(a.key, s.key) }, s.key || '（中分類なし）'), span('count', num(s.features))),
                fs.slice(0, 200).map((f) => el('a', { class: 'leaf' + (f.id === fid ? ' sel' : ''), href: '#feature/' + encodeURIComponent(f.id), title: f.id + ' ' + f.name },
                  span('mono mute', f.id), ' ', f.name)),
                fs.length > 200 ? small('ほか ' + (fs.length - 200) + ' 件（業務機能構成表に一覧）') : null);
            })
          : null);
      return details;
    }));
}
const withTree = (d, key, sub, fid, ...body) => div('split', areaTree(d, key, sub, fid), div('stack', ...body));

function areaSaid() {
  return areaUi.said ? el('div', { class: 'answer' + (areaUi.failed ? ' failed' : ''), role: 'status' }, areaUi.said) : null;
}
// an answer to G2 from the 業務 pages: what the command line takes, with the page's token (ADR 0020)
async function sendArea(op, body, done) {
  if (areaUi.busy) return;
  areaUi.busy = true;
  areaUi.said = '送信しています…';
  areaUi.failed = false;
  render();
  try {
    const r = await fetch('/api/inventory/' + op, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CM-Token': $('stopServer').dataset.token },
      body: JSON.stringify(body),
    });
    const d = JSON.parse(await r.text());
    if (!r.ok || d.error) throw new Error(d.error || String(r.status));
    areaUi.said = done(d);
    areaUi.picked.clear();
    tick();
  } catch (err) {
    areaUi.said = '送れませんでした: ' + err.message;
    areaUi.failed = true;
  } finally {
    areaUi.busy = false;
    render();
  }
}

// ---- 業務の一覧: every 業務 with how its features were placed and how far G2 is
function drawAreas(m) {
  const d = overview();
  if (!d || d.error) return put($('view'), pageHead('業務機能構成表'), d ? unread('業務機能構成表', d) : loading('業務機能構成表'));
  const total = d.features.length;
  const placed = {};
  for (const f of d.features) placed[f.by] = (placed[f.by] || 0) + 1;
  const rows = d.areas.map((a) =>
    el('tr', { class: 'pick', onclick: () => (location.hash = areaHref(a.key)) },
      el('td', null, el('a', { href: areaHref(a.key) }, bold(a.name)), a.name !== a.key ? small('　' + a.key) : null),
      el('td', null, byBadge(a.by)),
      el('td', { class: 'num' }, num(a.features)),
      el('td', { class: 'num' }, a.subs.filter((s) => s.key).length || '—'),
      el('td', { class: 'num' }, a.review ? badge('serious', '!', num(a.review)) : '0'),
      el('td', null, bar(a.confirmed, a.features)),
      el('td', null, a.why.map(([k, n]) => span('whyChip', BY[k] || k, ' ', num(n))))));
  put($('view'),
    pageHead('業務機能構成表', '機能を 大分類（業務）▸ 中分類 ▸ 機能 に分けた一覧です。業務は、機能一覧の列・権限・メニュー・フォルダ・テーブルから推定した案です。業務を開いて、機能の分け方と名前を確かめてください。'),
    withTree(d, null, null, null,
      card('推定のしかた', null,
        el('p', null, `${num(total)} 機能を ${d.areas.length} 業務に分けました: `,
          Object.entries(placed).sort((a, b) => b[1] - a[1]).map(([k, n]) => span('whyChip', byBadge(k), ' ', num(n), ' ')), ),
        el('p', { class: 'why' }, '「手がかりなし」の機能は「未分類」にまとめています（中分類はフォルダ）。3 つ以上の業務から開かれる画面は「共通」です。業務の名前は業務を開いて変えられます（機能一覧の Excel でも直せます）。')),
      card('業務の一覧', d.areas.length + ' 業務',
        div('tableWrap', el('table', { class: 'areas' },
          el('thead', null, el('tr', null, ['業務（大分類）', '推定の根拠', '機能', '中分類', '確認が必要', '確定', '機能ごとの根拠'].map((t) => el('th', null, t)))),
          el('tbody', null, rows))))));
}
const bar = (done, all) =>
  span('progressCell', el('span', { class: 'meter' }, el('i', { style: `width:${all ? Math.round((100 * done) / all) : 0}%` })), ' ' + num(done) + ' / ' + num(all));

// ---- one 業務: its 業務機能構成表 (with the answers), 機能関連図 and CRUD図
function drawArea(m, key, sub) {
  const d = overview();
  if (!d || d.error) return put($('view'), pageHead('業務'), d ? unread('業務', d) : loading('業務'));
  const a = d.areas.find((x) => x.key === key);
  if (!a) return put($('view'), pageHead('業務'), withTree(d, null, null, null, card('業務', null, el('p', null, 'この業務はありません: ' + key))));
  const feats = d.features.filter((f) => f.area === key && (sub == null || (f.sub || '') === sub));
  const open = (fid) => (location.hash = '#feature/' + encodeURIComponent(fid));
  const openArea = (k) => (location.hash = areaHref(k));
  const tabs = [['list', '業務機能構成表'], ['graph', '機能関連図'], ['crud', 'CRUD図']];
  const tabBar = div('tabs', tabs.map(([k, t]) => el('button', { 'aria-pressed': String(areaUi.tab === k), onclick: () => { areaUi.tab = k; render(); } }, t)));
  let body;
  if (areaUi.tab === 'graph') {
    body = cachedDiagram('area:' + key + '|' + (sub ?? '') + '|' + d.version, (host) => DG.areaGraph(host, key, feats, areaData.lookup, open, openArea));
  } else if (areaUi.tab === 'crud') {
    body = DG.areaCrud(key, feats, d.tables, open);
  } else body = structure(d, a, feats, sub);
  const head = pageHead(
    (sub != null ? a.name + ' ▸ ' + (sub || '（中分類なし）') : a.name),
    `${BY[a.by] || a.by}から推定した業務です（${BY_HINT[a.by] || ''}）。機能 ${num(feats.length)} 件` + (a.review ? `、確認が必要 ${a.review} 件` : '') + '。',
    areaUi.renaming ? renameForm(a) : el('button', { onclick: () => { areaUi.renaming = true; render(); } }, '業務の名前を変える'),
  );
  put($('view'), div('crumbs', el('a', { href: '#areas' }, '業務機能構成表'), ' › ', sub != null ? [el('a', { href: areaHref(key) }, a.name), ' › ', sub || '（中分類なし）'] : a.name),
    head, withTree(d, key, sub, null, areaSaid(), tabBar, body));
}
function renameForm(a) {
  const input = el('input', { type: 'text', value: a.name, 'aria-label': '業務の名前' });
  return div('inline',
    input,
    el('button', { class: 'primary', disabled: areaUi.busy || null, onclick: () => {
      const name = input.value.trim();
      if (!name) return;
      areaUi.renaming = false;
      sendArea('areas', { rename: { [a.key]: name } }, () => `業務の名前を「${name}」にしました。`);
    } }, '変更'),
    el('button', { onclick: () => { areaUi.renaming = false; render(); } }, 'やめる'));
}
// the rows as an SI's 業務機能構成表: 中分類 cells merged over their features; pick features to confirm or move
function structure(d, a, feats, sub) {
  const groups = new Map();
  for (const f of feats) (groups.get(f.sub || '') || groups.set(f.sub || '', []).get(f.sub || '')).push(f);
  const order = [...groups.keys()].sort((x, y) => (x === '') - (y === '') || groups.get(y).length - groups.get(x).length || x.localeCompare(y));
  const proposed = feats.filter((f) => f.status === 'proposed');
  const picked = [...areaUi.picked].filter((id) => feats.some((f) => f.id === id));
  const pick = (f) => el('input', { type: 'checkbox', 'aria-label': f.id + ' を選ぶ', checked: areaUi.picked.has(f.id) || null,
    onchange: (e) => { (e.target.checked ? areaUi.picked.add(f.id) : areaUi.picked.delete(f.id)); render(); } });
  const rows = [];
  for (const s of order) {
    const fs = groups.get(s);
    fs.forEach((f, i) => rows.push(el('tr', null,
      i === 0 ? el('td', { class: 'rs', rowspan: fs.length }, s || '（中分類なし）', small(' ' + fs.length)) : null,
      el('td', null, pick(f)),
      el('td', { class: 'mono' }, el('a', { href: '#feature/' + encodeURIComponent(f.id) }, f.id)),
      el('td', null, el('a', { href: '#feature/' + encodeURIComponent(f.id) }, f.name), f.parts ? small(`　＋画面 ${f.parts}`) : null),
      el('td', null, statusDot(f)),
      el('td', null, byBadge(f.by, f.why), f.against ? span('against', ' ', badge('warn', '!', '別の手がかり'), small(' ' + f.against.join('、'))) : null),
      el('td', { class: 'num' }, num(f.entries)),
      el('td', null, Object.entries(f.crud || {}).filter(([, c]) => /[CUDXW]/.test(c)).slice(0, 4).map(([t, c]) => span('tbl', t, ' ', crud(c.replace('R', '') || c))),
        Object.values(f.crud || {}).filter((c) => !/[CUDXW]/.test(c)).length ? small(' 読む ' + Object.values(f.crud).filter((c) => !/[CUDXW]/.test(c)).length) : null))));
  }
  const others = d.areas.filter((x) => x.key !== a.key);
  const target = el('select', { 'aria-label': '移す先の業務', onchange: (e) => (areaUi.moveTo = e.target.value) },
    el('option', { value: '' }, '移す先の業務…'), others.map((x) => el('option', { value: x.key, selected: areaUi.moveTo === x.key || null }, x.name)));
  const typed = el('input', { type: 'text', placeholder: 'または新しい業務の名前', 'aria-label': '新しい業務の名前' });
  const settled = proposed.filter((f) => f.settled);
  return div('stack',
    div('toolbar',
      el('button', { class: 'primary', disabled: !picked.length || areaUi.busy || null,
        onclick: () => sendArea('confirm', { ids: picked }, (r) => `確定しました: ${(r.confirmed || []).length} 件。確認が必要な案は残り ${(r.needsReview || []).length} 件です。`) },
        `選んだ機能を確定（${picked.length} 件）`),
      el('button', { disabled: !proposed.length || areaUi.busy || null, onclick: () => { proposed.forEach((f) => areaUi.picked.add(f.id)); render(); } },
        `この${sub != null ? '中分類' : '業務'}の案をすべて選ぶ（${proposed.length}）`),
      settled.length ? el('button', { onclick: () => { settled.forEach((f) => areaUi.picked.add(f.id)); render(); } }, `根拠がそろった案を選ぶ（${settled.length}）`) : null,
      picked.length ? el('button', { onclick: () => { areaUi.picked.clear(); render(); } }, '選択を外す') : null,
      span('grow', null),
      target, typed,
      el('button', { disabled: !picked.length || areaUi.busy || null, onclick: () => {
        const to = typed.value.trim() || areaUi.moveTo;
        if (!to) return;
        sendArea('areas', { move: [{ ids: picked, area: to }] }, (r) => `${(r.moved || []).length} 件を「${areaData.lookup.name(to)}」へ移しました。`);
      } }, '選んだ機能を移す')),
    div('tableWrap', el('table', { class: 'structure' },
      el('thead', null, el('tr', null, ['中分類', '', '機能ID', '機能（小分類）', '状態', '業務の根拠', '入口', '書くデータ'].map((t) => el('th', null, t)))),
      el('tbody', null, rows))),
    el('p', { class: 'why' }, '「業務の根拠」にマウスを置くと、なぜこの業務にしたかが出ます。「＋画面」はほかの 1 つの機能からだけ開かれる画面で、その機能の一部にしています。'));
}

// a diagram is laid out once per model version and kept: a redraw of the page moves it, never lays it out again
const diagrams = new Map();
function cachedDiagram(key, draw) {
  if (!diagrams.has(key)) {
    if (diagrams.size > 40) diagrams.clear();
    const host = div('diagramHost');
    diagrams.set(key, host);
    draw(host);
  }
  return diagrams.get(key);
}

// ---- the whole system's CRUD図: テーブル × 業務
function drawCrudMap(m) {
  const d = overview();
  if (!d || d.error) return put($('view'), pageHead('CRUD図'), d ? unread('CRUD図', d) : loading('CRUD図'));
  const search = el('input', { type: 'search', placeholder: 'テーブル名で絞り込み', 'aria-label': 'テーブルを絞り込む', value: areaUi.table,
    oninput: (e) => { areaUi.table = e.target.value; put(holder, DG.dataMap(d.tables, d.areas, areaData.lookup, areaUi.table.trim())); } });
  const holder = div('', DG.dataMap(d.tables, d.areas, areaData.lookup, areaUi.table.trim()));
  put($('view'),
    pageHead('CRUD図', 'テーブルを、主に書く業務ごとにまとめ、どの業務が何をするか（C 登録・R 照会・U 更新・D 削除・X 実行・W 書き込み）を示します。緑のセルはそのテーブルを持つ業務です。'),
    div('toolbar', search, d.everyone.length ? small(`どの業務も読むテーブル ${d.everyone.length} 個（${d.everyone.slice(0, 8).join('、')}${d.everyone.length > 8 ? ' ほか' : ''}）は行にありません。`) : null),
    holder,
    m.features?.length ? el('p', { class: 'why' }, '確定した機能ごとのデータは ', el('a', { href: '#data' }, 'データ（確定した機能）'), ' にあります。') : null);
}

// ---- 業務関連図: 業務 × 業務
function drawRelations(m) {
  const d = overview();
  if (!d || d.error) return put($('view'), pageHead('業務関連図'), d ? unread('業務関連図', d) : loading('業務関連図'));
  const kinds = [['遷移', '画面のつながり'], ['データ', 'データのつながり']];
  put($('view'),
    pageHead('業務関連図', '行の業務から列の業務へのつながりの数です。色が濃いほど多く、クリックすると行の業務を開きます。業務の数が多くても読めるよう、線ではなく表で示します。'),
    div('chips', kinds.map(([k, t]) => el('button', { 'aria-pressed': String(areaUi.relation === k), onclick: () => { areaUi.relation = k; render(); } }, t))),
    card(areaUi.relation === '遷移' ? '画面のつながり（リンク・ボタン・転送）' : 'データのつながり（書く業務 → 読む業務）', null,
      DG.areaMatrix(d.relations, d.areas, areaUi.relation, (a) => (location.hash = areaHref(a)))));
}

// ---- 共通部品一覧: what is not one 業務's
function drawCommons(m) {
  const d = overview();
  if (!d || d.error) return put($('view'), pageHead('共通部品一覧'), d ? unread('共通部品一覧', d) : loading('共通部品一覧'));
  const c = d.common;
  const maxA = Math.max(1, ...c.parts.map((p) => p.areas));
  put($('view'),
    pageHead('共通部品一覧', '1 つの業務のものではない画面・プログラム・データです。移行では共通部品として先に作るか、業務ごとの移行で使い回します。'),
    card('共通画面', c.screens.length + ' 件',
      el('p', { class: 'why' }, '3 つ以上の業務から開かれる画面です（業務機能構成表の「共通」）。'),
      c.screens.length
        ? div('tableWrap', el('table', null, el('thead', null, el('tr', null, el('th', null, '機能'), el('th', null, '開く業務'))),
            el('tbody', null, c.screens.slice(0, 100).map((s) => el('tr', null,
              el('td', null, el('a', { href: '#feature/' + encodeURIComponent(s.id) }, span('mono', s.id), ' ', s.name)),
              el('td', null, bold(s.areas.length + ' 業務 '), small(s.areas.map(areaData.lookup.name).join('、'))))))))
        : el('p', { class: 'mute' }, 'ありません。')),
    card('共通部品（プログラム）', num(c.partsTotal) + ' 件',
      el('p', { class: 'why' }, '3 つ以上の業務のコードから呼ばれるファイルです。多くの業務が使うものから並べています。'),
      c.parts.length
        ? div('tableWrap', el('table', null, el('thead', null, el('tr', null, el('th', null, 'ファイル'), el('th', null, '使う業務'))),
            el('tbody', null, c.parts.slice(0, 200).map((p) => el('tr', null, el('td', { class: 'mono' }, breakable(p.path)),
              el('td', { class: 'nowrap' }, el('span', { class: 'partBar', style: `width:${Math.round((80 * p.areas) / maxA)}px` }), ' ' + p.areas))))),
            c.partsTotal > 200 ? small('ほか ' + num(c.partsTotal - 200) + ' 件') : null)
        : el('p', { class: 'mute' }, 'ありません。')),
    card('マスタの候補（データ）', c.masters.length + ' 件',
      el('p', { class: 'why' }, '1 つの業務が書き、ほかの多くの業務が読むテーブルです。', d.everyone.length ? `どの業務も読むテーブル（${d.everyone.join('、')}）は、ログインや権限の確認のためのものが多く、ここには入れていません。` : ''),
      c.masters.length
        ? div('tableWrap', el('table', null, el('thead', null, el('tr', null, el('th', null, 'テーブル'), el('th', null, '書く業務'), el('th', null, '読む業務'))),
            el('tbody', null, c.masters.slice(0, 100).map((t) => el('tr', null, el('td', { class: 'mono' }, t.id, t.label ? small('　' + t.label) : null),
              el('td', null, areaData.lookup.name(t.owner)), el('td', null, bold(t.readers + ' 業務')))))))
        : el('p', { class: 'mute' }, 'ありません。')),
    m.features?.length ? el('p', { class: 'why' }, '確定した機能が共有するファイルは ', el('a', { href: '#map' }, '共有ファイル（確定した機能）'), ' にあります。') : null);
}

// ---- in a feature's page: where it is in the 業務 tree, its 画面遷移図 and プログラム構成図
function placeCard(f) {
  if (!f.area) return null;
  const d = overview();
  const others = d && !d.error ? d.areas.filter((x) => x.key !== f.area.key) : [];
  const target = el('select', { 'aria-label': '移す先の業務' }, el('option', { value: '' }, 'ほかの業務へ移す…'), others.map((x) => el('option', { value: x.key }, x.name)));
  return card('業務での位置', null,
    el('p', null, el('a', { href: areaHref(f.area.key) }, bold(f.areaName || f.area.key)), ' ▸ ',
      f.sub?.key ? el('a', { href: areaHref(f.area.key, f.sub.key) }, f.sub.key) : span('mute', '（中分類なし）'), ' ▸ ', f.name,
      '　', byBadge(f.area.by, f.area.why), f.area.why ? small('　' + f.area.why) : null),
    f.area.agree?.length ? el('p', null, badge('good', '✓', (f.area.agree.map((k) => BY[k] || k)).join('・') + ' も同じ業務を指しています')) : null,
    f.area.against?.length ? el('p', null, badge('warn', '!', '別の業務を指す手がかり: ' + f.area.against.join('、'))) : null,
    f.parts?.length ? el('p', null, 'この機能の一部にした画面（ほかの 1 つの機能からだけ開かれる）: ', f.parts.map((x) => span('tbl', x.name))) : null,
    f.status === 'proposed' && others.length
      ? div('inline', target, el('button', { onclick: () => target.value && sendArea('areas', { move: [{ ids: [f.id], area: target.value }] },
          () => `「${areaData.lookup.name(target.value)}」へ移しました。`) }, '移す'), areaSaid())
      : null);
}
function diagramsCards(f) {
  if (!f.flow && !f.code) return null;
  const open = (fid) => (location.hash = '#feature/' + encodeURIComponent(fid));
  const openArea = (k) => (location.hash = areaHref(k));
  return [
    card('画面遷移図', '画面と、画面から呼ぶ操作・行き先',
      cachedDiagram('flow:' + f.id + '|' + f.version, (host) => DG.flow(host, f, open, openArea))),
    card('プログラム構成図', '入口 → この機能の処理 → 共通部品 → テーブル',
      cachedDiagram('code:' + f.id + '|' + f.version, (host) => DG.code(host, f))),
  ];
}
