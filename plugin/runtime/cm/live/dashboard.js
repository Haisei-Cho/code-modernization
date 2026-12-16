const $ = (id) => document.getElementById(id);
const LABEL = { baseline: 'ベースライン', migrate: '実装', verify: '比較', decide: '差異の判断', done: '検収済み' };
const LEVEL = {
  triple: '3 つが一致',
  document: '資料とコード',
  runtime: '動作とコード',
  code: 'コードのみ（G2 確認済）',
};
const time = (t) =>
  t
    ? new Date(t).toLocaleTimeString('ja-JP', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
    : '';
let model,
  page = 'home',
  featureId,
  autoShown = false,
  selection,
  pausedEvents = null;
let polling;

function el(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === 'class') e.className = v;
    else if (k === 'onclick') e.onclick = v;
    else e.setAttribute(k, v);
  }
  for (const x of kids.flat()) {
    if (x != null) e.append(x.nodeType ? x : document.createTextNode(String(x)));
  }
  return e;
}
const div = (cls, ...kids) => el('div', { class: cls }, ...kids);
const span = (cls, ...kids) => el('span', { class: cls }, ...kids);
const small = (...kids) => el('small', null, ...kids);
const bold = (...kids) => el('b', null, ...kids);
const heading = (...kids) => el('h2', null, ...kids);
const link = (f, text = f.id) => el('a', { href: '#feature/' + encodeURIComponent(f.id) }, text);
const num = (n) => n.toLocaleString('ja-JP');

function copyBtn(cmd) {
  return el(
    'button',
    {
      title: cmd,
      onclick: async (e) => {
        const button = e.currentTarget;
        try {
          await navigator.clipboard.writeText(cmd);
          button.textContent = 'コピーしました';
        } catch {
          button.textContent = '手動でコピーしてください';
        }
        setTimeout(() => (button.textContent = 'コピー'), 2000);
      },
    },
    'コピー',
  );
}

function route() {
  const hash = globalThis.location?.hash || '';
  featureId = hash.startsWith('#feature/') ? hash.slice(9) : null;
  page = featureId ? 'detail' : hash === '#map' ? 'map' : hash === '#settings' ? 'settings' : 'home';
  if (model) render();
  globalThis.scrollTo?.(0, 0);
}
globalThis.addEventListener?.('hashchange', route);
$('common').onchange = () => drawRelations();
route();

function render() {
  const m = model,
    home = page === 'home',
    settings = page === 'settings',
    map = page === 'map';
  const f = m.features.find((row) => encodeURIComponent(row.id) === featureId);
  $('back').hidden = home;
  $('dash').hidden = !home;
  $('detail').hidden = page !== 'detail';
  $('relations').hidden = !map;
  $('filter').hidden = !map;
  $('intakeView').style.display = settings ? '' : 'none';
  $('seal').hidden = $('settings').hidden = !home;
  $('monitor').hidden = map || settings;
  $('sys').textContent = settings
    ? '初期設定'
    : (m.system || '未設定') + (map ? ' ▸ 関連マップ' : featureId ? ' ▸ ' + (f?.id || '機能の詳細') : '');
  document.title = 'cm ▸ ' + $('sys').textContent;
  $('goal').textContent = settings
    ? '① 確認ポイント G1 · ここで答えた内容から config と AGENTS.md を作ります'
    : map
      ? '機能 ⇄ 共有モジュール ⇄ データ　·　入口から依存関係をたどって計算'
      : home
        ? m.goal || ''
        : '';
  $('systems').replaceChildren(
    ...(m.systems || []).map((s) =>
      el(
        'span',
        { title: s.url },
        (s.side === 'legacy' ? '旧 ' : '新 ') + s.id + ' ',
        span(s.up ? 'pass' : '', s.up ? '● 応答中' : s.up === false ? '○ 停止中' : '… 確認中'),
      ),
    ),
  );
  if (selection === undefined) selection = m.features.find((r) => r.stage === 'decide')?.id || null;
  if (!m.features.some((r) => r.id === selection)) selection = null;
  if (settings) {
    if (!IN) loadIntake();
  } else if (home) drawHome(m);
  else if (map) drawRelations();
  else drawDetail(f);
}

function stageCard(title, note, cls = '') {
  return div('stage ' + cls, bold(title), div('mute', note));
}
function drawFlow(m) {
  const fs = m.features,
    c = m.counts || { done: 0, total: 0, proven: 0 };
  const waiting = fs.filter((f) => f.stage === 'decide'),
    review = m.review || [];
  const diffs = waiting.reduce((n, f) => n + (f.detail_ext.differenceCount || 0), 0);
  const triple = fs.filter((f) => f.evidence === 'triple').length;
  const completed = fs.filter((f) => f.hardening?.state === 'clean' && f.stage === 'done').length;
  const count = (predicate) => fs.filter(predicate).length + ' / ' + c.total;
  const stat = (title, value, cls = '') => div(cls, bold(title), div('mono', value));
  $('flow').replaceChildren(
    stageCard(
      (m.system ? '✓ ' : '') + '① 初期設定',
      m.system ? 'G1 済み · パック ' + (m.active || []).length + ' 件' : 'G1 未設定',
      m.system ? 'pass' : 'current',
    ),
    stageCard(
      (m.counts ? '✓ ' : '') + '② 機能一覧',
      m.counts
        ? `機能の調査 · G2 済み · ${c.total} 機能（3 出典一致 ${triple}）· 網羅性 OK`
        : '機能の調査 · ' + (review.length ? 'G2 確認待ち ' + review.length + ' 件' : '一覧は未確定'),
      m.counts ? 'pass' : m.system ? 'current' : '',
    ),
    div(
      'stage loop',
      bold('③〜⑤ 機能ごとに繰り返す（順序は cm が提案）'),
      div(
        'stats',
        stat(
          '③ ベースライン',
          count((f) => f.stage !== 'baseline'),
        ),
        stat(
          '④ 実装',
          count((f) => !['baseline', 'migrate'].includes(f.stage)),
        ),
        stat('⑤ 比較・証明', span('', c.done + ' / ' + c.total, span('pass', ' PROVEN ' + c.proven))),
        stat('G3 差異', waiting.length + ' 機能 · ' + diffs + ' 件', waiting.length ? 'warn' : ''),
      ),
    ),
    stageCard('⑥ セキュリティ強化', `完了 ${completed} / 検収済み ${c.done}`),
  );
  $('prog').textContent = m.counts ? c.done + ' / ' + c.total + ' 機能' : '機能一覧は未確定';
  const nx = m.next || {},
    gate = waiting.some((f) => f.command === nx.command) ? ' · G3' : review.length ? ' · G2' : !m.system ? ' · G1' : '';
  $('next').className = gate ? 'attention' : 'current';
  $('next').replaceChildren(
    bold('次の操作' + gate),
    nx.command ? el('code', null, nx.command) : null,
    span('reason', nx.reason),
    nx.command ? copyBtn(nx.command) : null,
  );
  $('waiting').textContent = waiting.length + review.length + ' 件';
  $('waitingNote').textContent = waiting.length
    ? '差異の判断　' + waiting.map((f) => f.id).join('、')
    : '機能一覧の確認　' + review.join('、');
  return waiting.length + review.length;
}

function proofView(f) {
  const p = f.proof,
    marks = Array.from({ length: 7 }, (_, i) => {
      const k = p?.checks[i];
      return el(
        'span',
        { class: k?.status || 'pending', title: k ? k.name + ' · ' + k.detail : '未計算' },
        k ? '■' : '□',
      );
    });
  return div(
    'proof',
    span(p?.verdict === 'PROVEN' ? 'pass' : p?.verdict === 'NOT PROVEN' ? 'fail' : 'gap', p?.verdict),
    span('marks', marks),
  );
}
function metrics(f) {
  const d = f.detail_ext,
    stage = f.stage,
    ok = (t) => span('pass', '✓ ' + t),
    now = (t) => span('info', '● ' + t);
  const hard = f.hardening?.state,
    fresh = f.proof?.checks.find((k) => k.id === 'fresh');
  return [
    stage === 'baseline' ? (d.steps != null ? span('warn', '再取得') : '未着手') : ok((d.steps ?? '—') + ' ステップ'),
    stage === 'baseline'
      ? '—'
      : stage === 'migrate'
        ? now(d.files?.length ? '再登録' : '実装')
        : ok((d.files?.length ?? 0) + ' ファイル'),
    stage === 'verify'
      ? now('次に実行')
      : d.differenceCount
        ? span('warn', '! 差異 ' + d.differenceCount)
        : stage === 'done'
          ? ok('一致')
          : '—',
    stage === 'decide' ? span('warn', '● 差異の判断待ち') : d.accepted ? '受入済み' : '—',
    d.probe ? span(fresh?.status || 'mute', d.probe.steps + ' ステップ') : f.hardening ? '未実行' : '—',
    proofView(f),
    el(
      'span',
      { title: f.hardening?.detail || '' },
      hard === 'clean'
        ? ok('済み')
        : hard === 'open'
          ? now('指摘あり')
          : hard === 'stale'
            ? '再確認'
            : hard
              ? '未着手'
              : '—',
    ),
  ];
}
function eventText(e) {
  return 'cm ' + e.cmd + (e.id ? ' ' + e.id : '');
}
function eventNote(e) {
  return e.note || e.error || (e.code != null ? '終了 ' + e.code : '');
}

function drawHome(m) {
  $('seal').replaceChildren(
    m.seal === 'intact'
      ? span('badge pass', '旧コード: 記録時から変更なし')
      : m.seal === 'changed'
        ? span('badge fail', '旧コードが変更されています')
        : m.seal === 'checking'
          ? span('badge', '旧コード: 確認中…')
          : span('badge gap', '旧コード未記録（cm doctor）'),
  );
  const waiting = drawFlow(m);
  const rows = m.features.map((f) =>
    el(
      'tr',
      { class: f.stage === 'decide' ? 'highlight' : '', title: f.detail },
      [span('mono', link(f)), f.name, span('mute', LEVEL[f.evidence] || '—'), ...metrics(f)].map((x) =>
        el('td', null, x),
      ),
    ),
  );
  $('rows').replaceChildren(
    ...(rows.length
      ? rows
      : [el('tr', null, el('td', { colspan: 10 }, '機能一覧はまだありません。「次の操作」から始めてください。'))]),
  );
  drawTiles();
  $('events').replaceChildren(
    ...(m.events.length
      ? m.events.map((e) =>
          div(
            '',
            small(time(e.time)),
            '　',
            e.code != null ? span(e.code ? 'warn' : 'pass', '終了 ' + e.code + '　') : null,
            eventText(e),
            '　',
            e.note || e.error,
          ),
        )
      : ['操作履歴はまだありません。']),
  );
  const notes = [
    ...(m.gaps || []).map((g) => div('', span('gap', '確認　'), g)),
    ...(m.doctor?.checks || [])
      .filter((k) => k.level !== 'ok')
      .map((k) => div('', span(k.level, k.level === 'fail' ? '要対応　' : '注意　'), k.text)),
    ...m.features.flatMap((f) => (f.todo || []).map((t) => div('', link(f), '　', t))),
  ];
  $('notes').replaceChildren(...(notes.length ? notes : waiting ? [] : ['なし']));
  $('pending').hidden = !waiting;
  const a = m.assessment;
  $('assess').replaceChildren(
    ...(a
      ? [
          ...a.components.map((k) =>
            div(
              '',
              bold(k.id),
              '　',
              `${num(k.files)} ファイル / ${num(k.lines)} 行　`,
              k.languages.map((l) => l.ext + ' ' + num(l.lines)).join('、'),
            ),
          ),
          div('', `入口 ${a.entries}　モジュール ${a.modules}　依存関係 ${a.edges}　業務ルール ${a.rules}`),
          ...a.hotspots.map((h) => div('', h.module + ' × ' + h.dependents)),
        ]
      : ['cm assess を実行すると、ここにシステムの概要が表示されます。']),
  );
}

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
    button.textContent = '停止済み';
    $('banner').hidden = true;
    $('stamp').textContent = '自動更新を停止しました';
    $('settings').hidden = true;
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

function tick() {
  if (stopping) return;
  return (polling ??= refresh().finally(() => (polling = null)));
}
async function refresh() {
  try {
    const r = await fetch('/api/model', { cache: 'no-store' });
    const m = JSON.parse(await r.text());
    if (stopping) return;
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
    $('stamp').textContent = time(m.generatedAt);
    $('banner').hidden = true;
  } catch (err) {
    if (stopping) return;
    $('banner').hidden = false;
    $('banner').textContent = '更新できません。cm serve の起動と設定を確認してください。 ' + err.message;
  }
}
