const $ = (id) => document.getElementById(id);
const STAGES = ['baseline', 'migrate', 'verify', 'decide', 'done'];
const LABEL = { baseline: 'ベースライン待ち', migrate: '実装待ち', verify: '比較待ち', decide: '差異の判断待ち', done: '検収済み' };
const LEVEL = { triple: '3 つが一致', document: '資料とコード', runtime: '動作とコード', code: 'コードのみ（G2 確認済）' };
// the evidence of a proposed feature, strongest first: only "triple" needs no person's look at G2
const EVIDENCE = ['triple', 'document', 'runtime', 'code'];
const PROPOSED = { triple: '3 つが一致', document: '資料とコード', runtime: '動作とコード', code: 'コードのみ' };
const STATUS = { proposed: '未確定', confirmed: '確定', excluded: '除外' };
const VERDICT = { PROVEN: ['good', '✓'], 'PARTLY PROVEN': ['warn', '!'], 'NOT PROVEN': ['critical', '✕'] };
const CHECK = { pass: ['good', '✓', 'OK'], gap: ['warn', '!', '不足'], fail: ['critical', '✕', '失敗'] };
const TITLE = { home: 'ホーム', features: '機能', detail: '機能', map: '共有ファイル', data: 'データ', history: '操作履歴', settings: '初期設定' };
const time = (t) =>
  t
    ? new Date(t).toLocaleTimeString('ja-JP', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
    : '';
let model,
  page = 'home',
  featureId,
  autoShown = false,
  polling,
  built = '';
// What the person typed or picked stays across the 2-second refreshes.
const ui = { stage: 'all', query: '', files: '', common: false, data: '', writes: false, proposal: 'all' };
// A long list is drawn a page at a time (a large system has hundreds of features and thousands of shared files); how far
// the person opened it stays across the refreshes, and a new filter starts again from the first page.
const PAGE_ROWS = 100;
const limit = { features: PAGE_ROWS, files: PAGE_ROWS, data: PAGE_ROWS };
function pager(key, total, refill) {
  if (total <= limit[key]) return null;
  const grow = (n) => () => {
    limit[key] = n;
    refill(model);
  };
  return div(
    'pager',
    small(num(total) + ' 件のうち ' + num(limit[key]) + ' 件を表示'),
    el('button', { onclick: grow(limit[key] + PAGE_ROWS) }, 'さらに ' + Math.min(PAGE_ROWS, total - limit[key]) + ' 件'),
    el('button', { onclick: grow(total) }, 'すべて表示'),
  );
}

// The model is a summary. A view that shows more (one feature's details and map, the files and data features share)
// asks for it when drawn, once per model version; until it comes, the last one (or nothing) is shown.
const parts = new Map();
function part(url) {
  const have = parts.get(url);
  if (have && (have.version === model.version || have.loading)) return have.data;
  const asked = model.version;
  parts.set(url, { version: have?.version, data: have?.data ?? null, loading: true });
  fetch(url, { cache: 'no-store' })
    .then(async (r) => {
      const d = JSON.parse(await r.text());
      if (!r.ok || d.error) throw new Error(d.error || String(r.status));
      return d;
    })
    .catch((err) => ({ error: err.message }))
    .then((d) => {
      parts.set(url, { version: asked, data: d });
      if (model && !stopping) render();
    });
  return have?.data ?? null;
}
const loading = (title) => card(title, null, el('p', { class: 'mute' }, '読み込んでいます…'));
const unread = (title, d) => card(title, null, el('p', { class: 'mute' }, '読み込めませんでした: ' + d.error));

function el(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const x of kids.flat()) {
    if (x != null && x !== false) e.append(x.nodeType ? x : document.createTextNode(String(x)));
  }
  return e;
}
// replaceChildren would draw a null or false as the text "null" / "false": the parts a view leaves out are dropped
const put = (node, ...kids) => node.replaceChildren(...kids.flat().filter((x) => x != null && x !== false));
const div = (cls, ...kids) => el('div', { class: cls }, ...kids);
const span = (cls, ...kids) => el('span', { class: cls }, ...kids);
const small = (...kids) => el('small', null, ...kids);
const bold = (...kids) => el('b', null, ...kids);
const heading = (...kids) => el('h2', null, ...kids);
const link = (f, text = f.id) => el('a', { href: '#feature/' + encodeURIComponent(f.id) }, text);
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

function copyBtn(cmd, label = 'コピー') {
  return el(
    'button',
    {
      class: 'copy',
      title: cmd,
      onclick: async (e) => {
        e.stopPropagation?.();
        const button = e.currentTarget;
        try {
          await navigator.clipboard.writeText(cmd);
          button.textContent = 'コピーしました';
        } catch {
          button.textContent = '手動でコピーしてください';
        }
        setTimeout(() => (button.textContent = label), 2000);
      },
    },
    label,
  );
}
function verdict(f) {
  const v = f.proof?.verdict;
  return v ? badge(VERDICT[v][0], VERDICT[v][1], v) : span('mute', '証明 未計算');
}
function dots(f) {
  return span(
    'dots',
    Array.from({ length: 7 }, (_, i) => {
      const k = f.proof?.checks[i];
      return el('i', { class: k?.status || '', title: k ? i + 1 + ' ' + k.name + ' · ' + (k.detail || CHECK[k.status]?.[2] || k.status) : '未計算' });
    }),
  );
}
function stageChip(f) {
  const kind = { decide: 'serious', done: 'good', baseline: '' }[f.stage] ?? 'info';
  const mark = { decide: '!', done: '✓', baseline: '○' }[f.stage] ?? '●';
  return badge(kind, mark, LABEL[f.stage] || f.stage);
}
function progressSteps(f) {
  const at = STAGES.indexOf(f.stage);
  return span(
    'steps',
    STAGES.map((s, i) =>
      el('i', { class: i < at || f.stage === 'done' ? 'on' : i === at ? (s === 'decide' ? 'now attention' : 'now') : '' }),
    ),
  );
}

function route() {
  const hash = globalThis.location?.hash || '';
  featureId = hash.startsWith('#feature/') ? decodeURIComponent(hash.slice(9)) : null;
  page = featureId
    ? 'detail'
    : { '#features': 'features', '#map': 'map', '#data': 'data', '#history': 'history', '#settings': 'settings' }[hash] ||
      'home';
  built = '';
  if (model) render();
  globalThis.scrollTo?.(0, 0);
}
globalThis.addEventListener?.('hashchange', route);
route();

function render() {
  const m = model,
    settings = page === 'settings';
  $('view').hidden = settings;
  $('intakeView').style.display = settings ? '' : 'none';
  for (const p of ['home', 'features', 'map', 'data', 'history', 'settings'])
    $('nav-' + p).className = page === p || (p === 'features' && page === 'detail') ? 'active' : '';
  $('sys').textContent = m.system || '初期設定がまだです';
  $('goal').textContent = m.goal || '';
  const listed = m.features.length || m.proposals?.length;
  $('navCount').textContent = listed ? num(listed) : '';
  $('navCount').title = m.features.length ? '' : '機能の案';
  drawMonitor(m);
  document.title = 'cm ▸ ' + (m.system ? m.system + ' ▸ ' : '') + (featureId || TITLE[page]);
  if (settings) {
    if (!IN) loadIntake();
    return;
  }
  ({ home: drawHome, features: drawFeatures, detail: drawDetail, map: drawFiles, data: drawData, history: drawHistory })[
    page
  ](m);
}

function drawMonitor(m) {
  const systems = m.systems || [];
  put($('systems'),
    ...(systems.length
      ? systems.map((s) =>
          el(
            'div',
            { class: 'sysrow', title: s.url },
            span('dot ' + (s.up ? 'up' : s.up === false ? 'down' : '')),
            span('mono', (s.side === 'legacy' ? '旧 ' : '新 ') + s.id),
            small(s.up ? '応答中' : s.up === false ? '停止中' : '確認中…'),
          ),
        )
      : [small('URL が登録されたシステムはありません')]),
  );
  const seal = {
    intact: ['up', '旧コード: 記録時から変更なし'],
    changed: ['down', '旧コードが変更されています'],
    checking: ['', '旧コード: 確認中…'],
  }[m.seal] || ['', '旧コード: 未記録（cm doctor）'];
  put($('seal'), div('sysrow', span('dot ' + seal[0]), span('', seal[1])));
}

function eventText(e) {
  return 'cm ' + e.cmd + (e.id ? ' ' + e.id : '');
}
function eventNote(e) {
  return e.note || e.error || (e.code ? '終了コード ' + e.code : '');
}
// starting the live page itself is not work on the migration: the home's short list leaves it out
const worked = (events) => events.filter((e) => e.cmd !== 'serve');
function eventRow(e) {
  return div(
    'event',
    span('dot ' + (e.code ? 'down' : e.code === 0 ? 'up' : '')),
    small(time(e.time)),
    div('', span('mono', eventText(e)), div('mute', eventNote(e))),
  );
}

// ---- home: what to do now ----------------------------------------------------------------------------------------
function gateOf(m) {
  const nx = m.next || {};
  if (!m.system) return 'G1';
  if ((m.review || []).length) return 'G2';
  return m.features.some((f) => f.stage === 'decide' && f.command === nx.command) ? 'G3' : '';
}
function nextCard(m) {
  const nx = m.next || {},
    gate = gateOf(m);
  return el(
    'section',
    { class: 'next' + (gate ? ' human' : '') },
    div(
      'nextHead',
      span('eyebrow', '次の操作'),
      gate ? badge('serious', '!', '確認ポイント ' + gate + '　人の判断が必要です') : null,
    ),
    nx.reason ? el('p', { class: 'reason' }, nx.reason) : null,
    nx.command
      ? div('command', el('code', null, nx.command), copyBtn(nx.command))
      : small('Copilot CLI でプラグインを使い始めてください。'),
  );
}
function progressCard(m) {
  const fs = m.features,
    c = m.counts || { total: fs.length, done: 0, proven: 0 };
  if (!fs.length)
    return card('進捗', null, el('p', { class: 'mute' }, '機能一覧を確定すると、機能ごとの進捗がここに表示されます。'));
  const count = Object.fromEntries(STAGES.map((s) => [s, fs.filter((f) => f.stage === s).length]));
  const hardened = fs.filter((f) => f.stage === 'done' && f.hardening?.state === 'clean').length;
  const lacking = fs.filter((f) => f.stage === 'done' && (f.todo || []).length).length;
  return card(
    '進捗',
    'cm が提案した順に 1 機能ずつ',
    div('hero', bold(num(c.done)), span('', '/ ' + num(c.total) + ' 機能が検収済み')),
    el(
      'div',
      { class: 'bar', role: 'img', 'aria-label': STAGES.map((s) => LABEL[s] + ' ' + count[s]).join('、') },
      STAGES.filter((s) => count[s]).map((s) =>
        el('span', { class: 's-' + s, style: 'flex:' + count[s] + ' 1 0', title: LABEL[s] + '　' + count[s] + ' 機能' }),
      ),
    ),
    div(
      'legend',
      STAGES.map((s) =>
        span('', span('sw s-' + s), s === 'decide' ? '! ' : '', LABEL[s], bold(count[s])),
      ),
    ),
    div(
      'kpis',
      div('kpi', small('PROVEN'), bold(num(c.proven)), small('検収済み ' + num(c.done) + ' のうち')),
      div('kpi', small('証明に不足あり'), bold(num(lacking)), small('検収済みのうち、証拠を補う機能')),
      div('kpi', small('セキュリティ強化'), bold(num(hardened)), small('検収済み ' + num(c.done) + ' のうち')),
    ),
  );
}
// ---- before G2: the inventory being made ---------------------------------------------------------------------------
const evidenceBadge = (level) =>
  level === 'triple' ? badge('good', '✓', PROPOSED.triple) : badge(level === 'code' ? 'warn' : 'info', level === 'code' ? '!' : '●', PROPOSED[level] || level || '—');
function inventoryCard(m) {
  const ps = m.proposals || [],
    inv = m.inventory || {},
    kept = ps.filter((p) => p.status !== 'excluded');
  if (!ps.length)
    return card('機能一覧の作成', null, el('p', { class: 'mute' }, '旧コードの入口を調べています。機能の案ができると、ここに表示されます。'));
  const count = Object.fromEntries(EVIDENCE.map((k) => [k, kept.filter((p) => p.evidence === k).length]));
  const open = inv.unreached?.openFiles;
  const docs = Object.entries(m.documents?.files || {});
  return card(
    '機能一覧の作成',
    '確認ポイント G2 の準備',
    div('hero', bold(num(kept.length)), span('', '機能の案（確定 ' + num(kept.filter((p) => p.status === 'confirmed').length) + '）')),
    el(
      'div',
      { class: 'bar', role: 'img', 'aria-label': EVIDENCE.map((k) => PROPOSED[k] + ' ' + count[k]).join('、') },
      EVIDENCE.filter((k) => count[k]).map((k) =>
        el('span', { class: 'e-' + k, style: 'flex:' + count[k] + ' 1 0', title: PROPOSED[k] + '　' + count[k] + ' 件' }),
      ),
    ),
    div(
      'legend',
      small('証拠'),
      EVIDENCE.map((k) => span('', span('sw e-' + k), PROPOSED[k], bold(num(count[k])))),
    ),
    div(
      'kpis',
      div('kpi', small('人の確認が必要な案'), bold(num(inv.review ?? (m.review || []).length)), small('3 つが一致していない案')),
      div('kpi', small('機能一覧の問題'), bold(num(inv.problems ?? (m.problems || []).length)), small('cm features check')),
      open != null
        ? div('kpi', small('どの入口からも届かないファイル'), bold(num(open)), small('漏れた入口の候補（cm features roots）'))
        : null,
      div('kpi', small('調査で分からなかったこと'), bold(num(inv.gaps ?? (m.gaps || []).length)), small('cm gaps')),
    ),
    docs.length
      ? div(
          'fits',
          div('fitsHead', bold('資料との対応'), m.documents.discrepancies ? small('食い違い ' + num(m.documents.discrepancies) + ' 件') : null),
          docs.map(([file, d]) => {
            const rows = d.rows - (d.folders || 0);
            return div(
              'fit',
              span('mono', file),
              el('span', { class: 'meter', title: d.matched + ' / ' + rows + ' 行' }, el('i', { style: 'width:' + Math.round((d.rate || 0) * 100) + '%' })),
              span('', bold(Math.round((d.rate || 0) * 100) + '%'), small('　' + num(d.matched) + ' / ' + num(rows) + ' 行')),
              small(
                [
                  ...Object.entries(d.by || {}).map(([k, v]) => ({ url: 'URL', name: '名前', title: '画面のタイトル', code: 'コード' })[k] + ' ' + v),
                  d.rowsToSeveral ? '1 行が複数の案に対応 ' + d.rowsToSeveral : '',
                  d.folders ? 'メニューの階層 ' + d.folders : '',
                ]
                  .filter(Boolean)
                  .join(' · '),
              ),
            );
          }),
        )
      : null,
  );
}
function proposalsCard(m) {
  const ps = m.proposals || [];
  const waiting = ps.filter((p) => p.review);
  const shown = waiting.slice(0, 8);
  return card(
    '確認が必要な案',
    waiting.length ? num(waiting.length) + ' 件 · 名前とまとまりを確かめて確定します' : null,
    shown.length
      ? div(
          'queue',
          shown.map((p) =>
            div(
              'qrow',
              evidenceBadge(p.evidence),
              div('', div('qtitle', span('mono', p.id), bold(breakable(p.name))), div('mute', '入口 ' + p.entries)),
              span(),
            ),
          ),
        )
      : el('p', { class: 'mute' }, ps.length ? '確認が必要な案はありません。' : '機能の案はまだありません。'),
    waiting.length > shown.length ? el('a', { href: '#features', class: 'more' }, 'すべての案を見る（' + num(ps.length) + ' 件）→') : null,
  );
}

function gatesCard(m) {
  const fs = m.features,
    review = m.review || [],
    waiting = fs.filter((f) => f.stage === 'decide');
  const diffs = waiting.reduce((n, f) => n + (f.detail_ext.differenceCount || 0), 0);
  const triple = fs.filter((f) => f.evidence === 'triple').length;
  const gate = (kind, mark, title, note, href) =>
    div('gate', icon(kind, mark), div('', href ? el('a', { href }, bold(title)) : bold(title), div('mute', note)));
  return card(
    '確認ポイント',
    '人が判断するのはこの 3 つだけ',
    m.system
      ? gate('good', '✓', 'G1 初期設定', '保存済み · 有効なパック ' + (m.active || []).length + ' 件', '#settings')
      : gate('serious', '!', 'G1 初期設定', 'まだ保存されていません', '#settings'),
    m.counts
      ? gate('good', '✓', 'G2 機能一覧', '確定済み · ' + num(m.counts.total) + ' 機能（3 つが一致 ' + triple + '）', '#features')
      : review.length
        ? gate('serious', '!', 'G2 機能一覧', '確認待ち ' + num(review.length) + ' 件' + (m.proposals ? ' / 案 ' + num(m.proposals.length) + ' 件' : ''), '#features')
        : gate('', '○', 'G2 機能一覧', m.system ? '機能の調査中です' : '初期設定のあとに行います'),
    waiting.length
      ? gate('serious', '!', 'G3 差異の判断', waiting.length + ' 機能 · 差異 ' + diffs + ' 件: ' + waiting.map((f) => f.id).join('、'))
      : gate('', '○', 'G3 差異の判断', '判断を待っている差異はありません'),
  );
}
function queueCard(m) {
  const open = m.features.filter((f) => f.stage !== 'done');
  const shown = open.slice(0, 8);
  return card(
    '作業キュー',
    open.length ? '未完了 ' + num(open.length) + ' 機能 · cm が提案した順' : null,
    shown.length
      ? div(
          'queue',
          shown.map((f) =>
            div(
              'qrow' + (f.stage === 'decide' ? ' attention' : ''),
              stageChip(f),
              div('', div('qtitle', span('mono', link(f)), bold(breakable(f.name))), div('mute', f.detail)),
              f.command ? copyBtn(f.command, 'コマンドをコピー') : span(),
            ),
          ),
        )
      : el('p', { class: 'mute' }, m.features.length ? 'すべての機能が検収済みです。' : '機能一覧はまだありません。'),
    open.length > shown.length ? el('a', { href: '#features', class: 'more' }, 'ほか ' + (open.length - shown.length) + ' 機能 →') : null,
  );
}
function attentionCard(m) {
  const groups = [
    [
      '旧コードと環境',
      [
        ...(m.seal === 'changed' ? [['critical', '✕', '旧コードが変更されています。`cm doctor` で確認してください。']] : []),
        ...(m.doctor?.checks || [])
          .filter((k) => k.level !== 'ok')
          .map((k) => [k.level === 'fail' ? 'critical' : 'warn', k.level === 'fail' ? '✕' : '!', k.text]),
      ],
    ],
    ['機能一覧の問題', (m.problems || []).map((t) => ['critical', '✕', t])],
    ['機能ごとの不足', m.features.flatMap((f) => (f.todo || []).map((t) => ['warn', '!', [link(f), '　', t]]))],
    ['調査で分からなかったこと', (m.gaps || []).map((g) => ['info', 'i', g])],
  ].filter(([, items]) => items.length);
  return card(
    '要確認',
    null,
    groups.length
      ? groups.map(([title, items], i) =>
          el(
            'details',
            { class: 'group', open: i === 0 || title === '機能一覧の問題' },  // the problems are what G2 waits for
            el('summary', null, title, span('count', items.length)),
            div('items', items.map(([kind, mark, text]) => div('item', icon(kind, mark), div('', text)))),
          ),
        )
      : el('p', { class: 'mute' }, '確認が必要なことはありません。'),
  );
}
function recentCard(m) {
  const events = worked(m.events).slice(0, 6);
  return card(
    '最近の操作',
    null,
    events.length ? div('events', events.map(eventRow)) : el('p', { class: 'mute' }, '操作履歴はまだありません。'),
    el('a', { href: '#history', class: 'more' }, 'すべての操作履歴 →'),
  );
}
function drawHome(m) {
  put($('view'),
    pageHead('今やること', m.goal || null),
    nextCard(m),
    // one grid for both rows: the right column's cards line up
    div(
      'cols home',
      m.features.length ? progressCard(m) : inventoryCard(m),
      gatesCard(m),
      m.features.length || !m.proposals ? queueCard(m) : proposalsCard(m),
      div('stack', attentionCard(m), recentCard(m)),
    ),
  );
}

// ---- features: all of them, filtered ------------------------------------------------------------------------------
let featureChips, featureRows;
function drawFeatures(m) {
  const proposed = !m.features.length && !!m.proposals?.length;  // before G2: the proposed inventory
  const kind = proposed ? 'proposals' : 'features';
  if (built !== kind) {
    built = kind;
    const search = el('input', {
      type: 'search',
      placeholder: 'ID・機能名・URL で絞り込み',
      'aria-label': '機能を絞り込む',
      oninput: () => {
        ui.query = search.value;
        limit.features = PAGE_ROWS;
        (proposed ? fillProposals : fillFeatures)(model);
      },
    });
    search.value = ui.query;
    featureChips = div('chips');
    featureRows = div('');
    put($('view'),
      proposed
        ? pageHead(
            '機能一覧（案）',
            '入口から作った機能の案です。名前とまとまりを確かめて確定すると（確認ポイント G2）、機能ごとの移行が始まります。証拠が「3 つが一致」の案は、確認なしで確定できます。',
          )
        : pageHead('機能', '入口を 1 つの機能にまとめた単位で、ベースライン → 実装 → 比較 → 差異の判断 → 検収の順に進めます。'),
      div('toolbar', featureChips, search),
      featureRows,
    );
  }
  (proposed ? fillProposals : fillFeatures)(m);
}
function fillProposals(m) {
  const ps = m.proposals;
  const q = ui.query.trim().toLowerCase();
  const chips = [
    ['all', 'すべて', (p) => true],
    ['review', '確認が必要', (p) => p.review],
    ...EVIDENCE.map((k) => [k, PROPOSED[k], (p) => p.evidence === k && p.status !== 'excluded']),
    ['excluded', '除外', (p) => p.status === 'excluded'],
  ];
  if (!chips.some(([k]) => k === ui.proposal)) ui.proposal = 'all';
  put(featureChips,
    ...chips
      .filter(([k, , test]) => k === 'all' || ps.some(test))
      .map(([key, text, test]) =>
        el(
          'button',
          {
            'aria-pressed': String(ui.proposal === key),
            onclick: () => {
              ui.proposal = key;
              limit.features = PAGE_ROWS;
              fillProposals(model);
            },
          },
          text,
          span('count', num(ps.filter(test).length)),
        ),
      ),
  );
  const test = chips.find(([k]) => k === ui.proposal)[2];
  const rows = ps.filter((p) => test(p) && (!q || [p.id, p.name].some((t) => String(t).toLowerCase().includes(q))));
  put(featureRows,
    div(
      'tableWrap',
      el(
        'table',
        { class: 'proposals' },
        el('thead', null, el('tr', null, ['ID', '機能の案', '証拠', '入口', '状態'].map((t) => el('th', null, t)))),
        el(
          'tbody',
          null,
          rows.length
            ? rows.slice(0, limit.features).map((p) =>
                el(
                  'tr',
                  { class: p.status === 'excluded' ? 'excluded' : '' },
                  el('td', { class: 'mono' }, p.id),
                  el('td', null, bold(breakable(p.name)), p.reason ? div('mute', '除外の理由: ' + p.reason) : null),
                  el('td', null, evidenceBadge(p.evidence)),
                  el('td', { class: 'num' }, num(p.entries)),
                  el('td', null, p.review ? badge('serious', '!', '確認が必要') : span(p.status === 'confirmed' ? 'ok' : 'mute', STATUS[p.status] || p.status)),
                ),
              )
            : el('tr', null, el('td', { colspan: 5, class: 'mute' }, '条件に合う案はありません。')),
        ),
      ),
    ),
    pager('features', rows.length, fillProposals),
  );
}
function fillFeatures(m) {
  const fs = m.features;
  const q = ui.query.trim().toLowerCase();
  put(featureChips,
    ...[['all', 'すべて', fs.length], ...STAGES.map((s) => [s, LABEL[s], fs.filter((f) => f.stage === s).length])].map(
      ([key, text, n]) =>
        el(
          'button',
          {
            'aria-pressed': String(ui.stage === key),
            onclick: () => {
              ui.stage = key;
              limit.features = PAGE_ROWS;
              fillFeatures(model);
            },
          },
          text,
          span('count', n),
        ),
    ),
  );
  const rows = fs
    .map((f, i) => [f, i + 1])
    .filter(
      ([f]) =>
        (ui.stage === 'all' || f.stage === ui.stage) &&
        (!q || [f.id, f.name, ...(f.entries || []).map((e) => e.name)].some((t) => String(t).toLowerCase().includes(q))),
    );
  if (!fs.length) {
    put(featureRows, card('機能一覧はまだありません', null, el('p', { class: 'mute' }, '「ホーム」の次の操作から始めてください。')));
    return;
  }
  put(featureRows,
    div(
      'tableWrap',
      el(
        'table',
        { class: 'features' },
        el(
          'thead',
          null,
          el('tr', null, ['順', 'ID', '機能', '段階', '証明', '依存', ''].map((t) => el('th', null, t))),
        ),
        el(
          'tbody',
          null,
          rows.length
            ? rows.slice(0, limit.features).map(([f, n]) => {
                const size = f.size || { files: 0, shared: 0, data: 0 };
                const first = (f.entries || [])[0];
                const more = f.entries?.length > 1 ? '　ほか ' + (f.entries.length - 1) : '';
                return el(
                  'tr',
                  { class: f.stage === 'decide' ? 'attention' : '' },
                  el('td', { class: 'num mute' }, n),
                  el('td', { class: 'mono' }, link(f)),
                  el(
                    'td',
                    null,
                    bold(breakable(f.name)),
                    // the entry under the name, unless the name is the entry itself
                    first && (first.name !== f.name || more) ? div('mute mono', first.name + more) : null,
                  ),
                  el('td', null, div('stage', progressSteps(f), span('', LABEL[f.stage])), div('mute', f.detail)),
                  el('td', null, div('proofCell', verdict(f), dots(f))),
                  el(
                    'td',
                    { class: 'mute nowrap' },
                    div('', num(size.files) + ' ファイル'),
                    div('', '共有 ' + num(size.shared) + ' · データ ' + num(size.data)),
                  ),
                  el('td', { class: 'actions' }, f.command ? copyBtn(f.command) : null),
                );
              })
            : el('tr', null, el('td', { colspan: 7, class: 'mute' }, '条件に合う機能はありません。')),
        ),
      ),
    ),
    pager('features', rows.length, fillFeatures),
  );
}

// ---- history ------------------------------------------------------------------------------------------------------
function drawHistory(m) {
  put($('view'),
    pageHead('操作履歴', 'cm のコマンドの記録（新しい順、直近 ' + m.events.length + ' 件）'),
    m.events.length
      ? div(
          'tableWrap',
          el(
            'table',
            null,
            el('thead', null, el('tr', null, ['時刻', 'コマンド', '結果', '内容'].map((t) => el('th', null, t)))),
            el(
              'tbody',
              null,
              m.events.map((e) =>
                el(
                  'tr',
                  null,
                  el('td', { class: 'mono mute' }, time(e.time)),
                  el('td', { class: 'mono' }, eventText(e)),
                  el(
                    'td',
                    null,
                    e.code == null
                      ? span('mute', '—')
                      : e.code
                        ? badge(e.code === 1 ? 'warn' : 'critical', e.code === 1 ? '!' : '✕', '終了コード ' + e.code)
                        : badge('good', '✓', '成功'),
                  ),
                  el('td', null, eventNote(e)),
                ),
              ),
            ),
          ),
        )
      : card('操作履歴はまだありません', null),
  );
}

// ---- the live server ----------------------------------------------------------------------------------------------
let stopping = false;
$('stopServer').onclick = async () => {
  const button = $('stopServer');
  if (saving || stopping) return;
  stopping = true;
  button.disabled = true;
  button.textContent = '停止中…';
  $('intakeView').inert = true;
  const status = $('stopStatus');
  try {
    const response = await fetch('/api/stop', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CM-Token': button.dataset.token },
      body: '{}',
    });
    if (!response.ok || !(await response.json()).stopping) throw new Error();
    clearInterval(pollTimer);
    live.stream?.close();
    button.textContent = '停止済み';
    $('banner').hidden = true;
    $('stamp').textContent = '自動更新を停止しました';
    status.textContent = 'ライブ画面のサーバーを停止しました。このタブは閉じて構いません。移行作業には影響しません。';
  } catch {
    stopping = false;
    button.disabled = false;
    button.textContent = 'サーバーを停止';
    $('intakeView').inert = false;
    status.textContent = '停止を確認できませんでした。サーバーの状態を確認し、ページを再読み込みしてください。';
  }
  status.hidden = false;
};

// ---- runs: what a long command is doing now -------------------------------------------------------------------------
// Each step comes as a server-sent event, without the model being built again; a page without the stream asks /api/runs.
const live = { runs: [], steps: new Map(), activity: null, stream: null, open: false };
function clockOf(seconds) {
  const s = Math.max(0, Math.floor(seconds)),
    ss = String(s % 60).padStart(2, '0');
  return s >= 3600 ? Math.floor(s / 3600) + ':' + String(Math.floor(s / 60) % 60).padStart(2, '0') + ':' + ss : Math.floor(s / 60) + ':' + ss;
}
function runRow(r) {
  const at = live.steps.get(r.run) || {};
  const note = at.note ?? r.note ?? '',
    i = at.i ?? r.i,
    n = at.n ?? r.n;
  const where = note + (n ? ' ' + i + '/' + n : '');
  const head = span('mono', 'cm ' + r.cmd + (r.feature ? ' ' + r.feature : ''));
  if (r.status === 'running') {
    const since = Date.parse(r.started);
    return div(
      'run running',
      span('dot busy'),
      bold('実行中'),
      head,
      span('', where),
      n ? el('progress', { max: n, value: i }) : null,
      Number.isNaN(since) ? null : small('経過 ' + clockOf((Date.now() - since) / 1000)),
    );
  }
  if (r.status === 'interrupted')
    return div(
      'run interrupted',
      span('dot down'),
      bold('中断'),
      head,
      span('', (where ? where + ' で' : '') + '止まりました（プロセスが終了したか、応答がありません）。もう一度実行してください。'),
    );
  return div(
    'run ended',
    span('dot ' + (r.code ? 'down' : 'up')),
    bold('終了'),
    head,
    span('', r.summary || '終了コード ' + r.code),
    r.ms != null ? small(clockOf(r.ms / 1000)) : null,
  );
}
// what the agent did last (the hooks write it): a shell command, an edit, a session that started or ended
function activityText(a) {
  if (a.kind === 'shell') return 'シェル: ' + a.text;
  if (a.kind === 'edit') return '編集: ' + (a.paths || []).join('、') + (a.more ? ' ほか ' + a.more : '');
  return a.what === 'start' ? 'セッションを開始しました' : 'セッションを終了しました';
}
function drawRuns() {
  // what runs or was cut off, and what ended in the last 10 minutes
  const shown = live.runs.filter((r) => r.status !== 'ended' || Date.now() - Date.parse(r.ended) < 600000).slice(0, 3);
  const a = live.activity && Date.now() - Date.parse(live.activity.time) < 120000 ? live.activity : null;
  $('runs').hidden = !shown.length && !a;
  put($('runs'),
    ...shown.map(runRow),
    ...(a ? [div('run activity', span('dot'), bold('agent'), span('mono', activityText(a)), small(time(a.time)))] : []),
  );
}
function setPoll(ms) {
  clearInterval(pollTimer);
  pollTimer = setInterval(tick, ms);
}
function listen() {
  if (!globalThis.EventSource) return;
  const s = (live.stream = new EventSource('/api/events'));
  // while the stream is open it says when the model changed; the polling is only a fallback then
  s.addEventListener('open', () => {
    live.open = true;
    setPoll(15000);
  });
  // the browser connects again by itself and sends the last id: nothing in between is lost
  s.addEventListener('error', () => {
    live.open = false;
    if (!stopping) setPoll(2000);
  });
  s.addEventListener('runs', (e) => {
    live.runs = JSON.parse(e.data);
    drawRuns();
  });
  s.addEventListener('activity', (e) => {
    live.activity = JSON.parse(e.data);
    drawRuns();
  });
  s.addEventListener('progress', (e) => {
    const r = JSON.parse(e.data);
    if (r.phase !== 'end') live.steps.set(r.run, r);
    drawRuns();
  });
  s.addEventListener('model', (e) => {
    if (!model || JSON.parse(e.data).version !== model.version) tick();
  });
}
async function refreshRuns() {
  if (live.open) return;
  try {
    const r = await fetch('/api/runs', { cache: 'no-store' });
    if (r.ok) {
      live.runs = JSON.parse(await r.text());
      drawRuns();
    }
  } catch {
    // the model's request says what is wrong
  }
}

function tick() {
  if (stopping) return;
  refreshRuns();
  return (polling ??= refresh().finally(() => (polling = null)));
}
function showPreparing(text) {
  $('sys').textContent = '準備中…';
  put($('view'),
    el(
      'section',
      { class: 'card waiting', role: 'status' },
      div('cardHead', heading(span('dot busy'), '画面を準備しています')),
      el('p', null, text || '作業フォルダの状態を読み込んでいます。'),
      el('p', { class: 'mute' }, '大きなシステムでは、最初の表示に数分かかることがあります。準備ができると自動で表示されます。移行作業はこの間も続けられます。'),
    ),
  );
}
async function refresh() {
  try {
    // The server answers 304 while the model is the one this page already has: nothing is sent or parsed.
    const r = await fetch('/api/model', {
      cache: 'no-store',
      headers: model ? { 'If-None-Match': '"' + model.version + '"' } : {},
    });
    if (stopping) return;
    if (r.status === 503) {
      // the first model is still being built (a large system's takes minutes): say so, it is not an error
      const d = JSON.parse(await r.text());
      if (!model) showPreparing(d.error);
      $('stamp').textContent = '準備中 ' + time(Date.now());
      $('banner').hidden = true;
      return;
    }
    if (r.status === 304) {
      $('stamp').textContent = '更新 ' + time(Date.now());
      $('banner').hidden = true;
      return;
    }
    const m = JSON.parse(await r.text());
    if (m.error) throw new Error(m.error);
    if (!m.system && !autoShown && !globalThis.location?.hash) {
      autoShown = true;
      page = 'settings';
      globalThis.history?.replaceState(null, '', '#settings');
    }
    if (!model || model.version !== m.version) {
      model = m;
      render();
    }
    $('stamp').textContent = '更新 ' + time(Date.now());
    $('banner').hidden = true;
  } catch (err) {
    if (stopping) return;
    $('banner').hidden = false;
    $('banner').textContent = '更新できません。cm serve の起動と設定を確認してください。 ' + err.message;
  }
}
