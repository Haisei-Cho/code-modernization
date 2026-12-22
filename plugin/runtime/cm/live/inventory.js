// ---- G2 on the page: each proposed feature with what a person needs to judge it, and the answers (ADR 0020) ----------
// An answer goes to the server as `cm features confirm --ids` and `cm features group` take it, and is checked the same.
const g2 = { picked: new Set(), drafts: new Map(), busy: false, said: '', failed: false };
limit.entries = PAGE_ROWS;
let entriesFor = null; // the proposal whose entries are paged
const WHY = {
  triple: '資料・コード・稼働中の旧システムの 3 つが一致しています。確認なしで確定できます。',
  document: '資料とコードは一致していますが、稼働中の旧システムでは画面を確かめられていません（巡回で到達していません）。',
  runtime: 'コードと稼働中の旧システムの画面は一致していますが、資料にはありません。',
  code: '資料の行にも、巡回で到達した画面にも対応するものがなく、コードだけから推定した案です。',
};
const AGREED = '機能一覧の 2 つの列（ID・名前・URL）が同じ入口を指していて、同じ資料のほかの行とも食い違いません。確認なしで確定できます。';
const ASK =
  '入口のまとまりが利用者の 1 つの目的になっているか、名前がその目的を表しているかを確かめてください。' +
  '違う場合は、名前を直すか、入口をほかの案へ移すか、移行しないものを除外します。確定した案は変更できません。';

// what the person typed for one proposal: the page is drawn again whenever the model changes
function draftOf(f) {
  if (!g2.drafts.has(f.id)) g2.drafts.set(f.id, { name: f.name || '', reason: '', into: '', target: '', newName: '', moving: new Set() });
  return g2.drafts.get(f.id);
}
const typed = (props, draft, key) => {
  const input = el('input', { type: 'text', ...props });
  input.value = draft[key];
  input.oninput = () => (draft[key] = input.value);
  return input;
};
function chooser(label, draft, key, options) {
  const select = el(
    'select',
    { 'aria-label': label },
    el('option', { value: '' }, '選んでください…'),
    options.map(([value, text]) => el('option', { value, selected: draft[key] === value }, text)),
  );
  select.value = draft[key];
  select.onchange = () => {
    draft[key] = select.value;
    drawDetail(model);
  };
  return select;
}
const said = () => (g2.said ? el('div', { class: 'answer' + (g2.failed ? ' failed' : ''), role: 'status' }, g2.said) : null);
function warn(text) {
  Object.assign(g2, { said: text, failed: true });
  render();
}
async function fetchJson(url, options) {
  const r = await fetch(url, { cache: 'no-store', ...options });
  const text = await r.text();
  let d;
  try {
    d = JSON.parse(text);
  } catch {
    d = { error: text || String(r.status) };
  }
  if (!r.ok || d.error) throw new Error(d.error || String(r.status));
  return d;
}
// body: what to send, or a function that works it out (it may ask the server for another proposal's entries)
async function decide(kind, body, after) {
  if (g2.busy) return;
  Object.assign(g2, { busy: true, said: '保存しています…', failed: false });
  render();
  try {
    const d = await fetchJson('/api/inventory/' + kind, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CM-Token': $('stopServer').dataset.token },
      body: JSON.stringify(typeof body === 'function' ? await body() : body),
    });
    g2.said = kind === 'confirm' ? confirmedText(d) : groupedText(d);
    after?.(d);
  } catch (err) {
    Object.assign(g2, { said: '保存できませんでした: ' + err.message, failed: true });
  }
  g2.busy = false;
  await tick();
  render();
}
function confirmedText(d) {
  const done = d.confirmed || [],
    left = (d.needsReview || []).length;
  return (
    (done.length ? '確定しました: ' + done.join('、') + '。' : '確定した案はありません（すでに確定か除外されています）。') +
    (left ? '確認が必要な案は残り ' + num(left) + ' 件です。' : '確認が必要な案はなくなりました。')
  );
}
function groupedText(d) {
  return (
    '保存しました' + (d.made?.length ? '（' + d.made.join('、') + '）' : '') + '。' +
    (d.problems ? '機能一覧の問題が ' + num(d.problems) + ' 件あります: ' + (d.firstProblems?.[0] || '') : '')
  );
}
// entries of this proposal to another one (or to a new feature): when none is left, the page follows them
function moveTo(f, ids, target, name) {
  return decide(
    'group',
    async () => {
      if (target === 'new') return { features: [{ name, entries: ids }] };
      const t = await fetchJson('/api/proposal/' + encodeURIComponent(target));
      return { features: [{ name: t.name, entries: [...t.entries.map((e) => e.id), ...ids] }] };
    },
    (d) => {
      draftOf(f).moving.clear();
      if ((d.removed || []).includes(f.id) && d.made?.length) globalThis.location.hash = '#feature/' + encodeURIComponent(d.made[0]);
    },
  );
}

// ---- the list ------------------------------------------------------------------------------------------------------
function fillProposals(m) {
  const ps = m.proposals;
  const q = ui.query.trim().toLowerCase();
  const chips = [
    ['all', 'すべて', (p) => !p.unused],
    ['review', '確認が必要', (p) => p.review && !p.unused],
    ['settled', '根拠がそろった', (p) => p.settled && p.status === 'proposed'],
    ['conflict', '一覧の行が食い違う', (p) => (p.asks || []).includes('conflict')],
    ['unlisted', '一覧にない', (p) => (p.asks || []).includes('unlisted')],
    ['unused', '未使用の候補', (p) => p.unused],
    ...EVIDENCE.map((k) => [k, PROPOSED[k], (p) => p.evidence === k && p.status !== 'excluded' && !p.unused]),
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
  for (const id of [...g2.picked]) if (!ps.some((p) => p.id === id && p.status === 'proposed')) g2.picked.delete(id);
  const open = rows.slice(0, limit.features).filter((p) => p.status === 'proposed');
  const all = el('input', {
    type: 'checkbox',
    'aria-label': '表示中の未確定の案をすべて選ぶ',
    checked: open.length > 0 && open.every((p) => g2.picked.has(p.id)),
  });
  all.onchange = () => {
    for (const p of open) all.checked ? g2.picked.add(p.id) : g2.picked.delete(p.id);
    fillProposals(model);
  };
  const pick = (p) => {
    const box = el('input', { type: 'checkbox', 'aria-label': p.id + ' を選ぶ', checked: g2.picked.has(p.id) });
    box.onchange = () => {
      box.checked ? g2.picked.add(p.id) : g2.picked.delete(p.id);
      fillProposals(model);
    };
    return box;
  };
  put(featureRows,
    div(
      'decideBar',
      el(
        'button',
        {
          class: 'primary',
          disabled: !g2.picked.size || g2.busy,
          onclick: () => decide('confirm', { ids: [...g2.picked] }, () => g2.picked.clear()),
        },
        '選んだ案を確定（' + num(g2.picked.size) + ' 件）',
      ),
      small('案を押すと、画面・操作・データを見て、名前の変更、入口の移動、除外ができます。表計算ソフトで答えるときは cm features export で書き出します。'),
    ),
    said(),
    div(
      'tableWrap',
      el(
        'table',
        { class: 'proposals' },
        el('thead', null, el('tr', null, el('th', { class: 'pick' }, open.length ? all : null), ['ID', '機能の案', '名前の出典', '証拠', '入口', '状態'].map((t) => el('th', null, t)))),
        el(
          'tbody',
          null,
          rows.length
            ? rows.slice(0, limit.features).map((p) =>
                el(
                  'tr',
                  { class: p.status === 'excluded' ? 'excluded' : '' },
                  el('td', { class: 'pick' }, p.status === 'proposed' ? pick(p) : null),
                  el('td', { class: 'mono' }, link(p)),
                  el('td', null, link(p, bold(breakable(p.name))), p.parts ? el('small', { title: 'この機能に含まれる操作と画面' }, '　＋' + num(p.parts)) : null, p.reason ? div('mute', '除外の理由: ' + p.reason) : null),
                  el('td', { class: 'mute' }, NAMED[p.named] || '—'),
                  el('td', null, evidenceBadge(p.evidence)),
                  el('td', { class: 'num' }, num(p.entries)),
                  el('td', null, p.unused ? badge('warn', '?', '未使用の候補') : p.review ? badge('serious', '!', '確認が必要') : span(p.status === 'confirmed' ? 'ok' : 'mute', STATUS[p.status] || p.status)),
                ),
              )
            : el('tr', null, el('td', { colspan: 7, class: 'mute' }, '条件に合う案はありません。')),
        ),
      ),
    ),
    pager('features', rows.length, fillProposals),
  );
}

// ---- one proposal ----------------------------------------------------------------------------------------------------
// in the order a person reads it: what it is, what is asked of them, what it shows and does; the code's details last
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
const CLUE = { id: 'ID', url: 'URL', name: '名前', title: '画面のタイトル' };
const LETTER = { C: '登録', R: '照会', U: '更新', D: '削除', X: '実行', W: '書き込み' };
const crud = (letters, agent) =>
  span('crud' + (agent ? ' agent' : ''), [...letters].map((c) => el('i', { class: 'c-' + c, title: LETTER[c] || c }, c)));
const writes = (table) => Object.entries(table || {}).filter(([, c]) => /[CUDXW]/.test(c));
function drawProposal(m, p) {
  if (entriesFor !== p.id) {
    entriesFor = p.id;
    limit.entries = PAGE_ROWS;
  }
  const crumbs = div('crumbs', el('a', { href: '#features' }, '機能（案）'), ' › ', p.id);
  const state = p.unused ? badge('warn', '?', '未使用の候補') : p.review ? badge('serious', '!', '確認が必要') : span(p.status === 'confirmed' ? 'ok' : 'mute', STATUS[p.status] || p.status);
  const head = (named) =>
    div(
      'pageHead',
      div(
        '',
        el('h1', null, span('mono id', p.id), p.name),
        el('p', null, badge('info', '名', NAMED[named?.by || p.named] || '—'), '　', evidenceBadge(p.evidence), '　', state, '　入口 ' + num(p.entries)),
      ),
    );
  const full = part('/api/proposal/' + encodeURIComponent(p.id));
  if (!full || full.error) {
    put($('view'), crumbs, head(), full ? unread('案の詳細', full) : loading('案の詳細'));
    return;
  }
  // the summary's row is the newest state; what the entries reach comes with the proposal
  const f = { ...full, name: p.name, status: p.status, evidence: p.evidence, review: p.review };
  // a feature is found through its 業務, as in the 業務機能構成表
  const path = f.area
    ? div('crumbs', el('a', { href: '#areas' }, '業務機能構成表'), ' › ', el('a', { href: areaHref(f.area.key) }, f.areaName || f.area.key),
        f.sub?.key ? [' › ', el('a', { href: areaHref(f.area.key, f.sub.key) }, f.sub.key)] : [], ' › ', p.id)
    : crumbs;
  put($('view'),
    path,
    head(f.named),
    placeCard(f),
    aboutCard(f),
    partsCard(f),
    asksCard(f, m),
    decisionCard(f, m),
    diagramsCards(f),
    div('cols detail', div('stack', screensCard(f), proposalEntries(f, m)), div('stack', cluesCard(f), tablesCard(f))),
    el(
      'details',
      { class: 'group technical' },
      el('summary', null, '技術的な詳細（ファイル・遷移・業務ルール・調査で分からなかったこと）'),
      div('cols detail', div('stack', proposalFiles(f), proposalRules(f)), div('stack', proposalData(f), proposalMoves(f), proposalGaps(f))),
    ),
  );
}
const at = (where) => small('　' + where);
function aboutCard(f) {
  const n = f.named || {};
  const agree = (n.agree || []).map((k) => NAMED[k] || k);
  const summaries = f.notes?.summary || [];
  const proposed = (f.notes?.name || []).filter((x) => x.text !== f.name);
  return card(
    'この機能は何か',
    null,
    el(
      'p',
      null,
      '名前の出典: ',
      bold(NAMED[n.by] || '—'),
      n.where ? at(n.where) : null,
      agree.length ? span('', '　', badge('good', '✓', agree.join('・') + ' と一致')) : null,
    ),
    summaries.length
      ? el('ul', { class: 'tasks' }, summaries.map((x) => el('li', null, x.text, badge('agent', 'AI', '説明'), at(x.where))))
      : el('p', { class: 'mute' }, 'まだ説明がありません（discover の調査担当の agent が、コードを読んで書きます）。'),
    proposed.length
      ? el('p', null, 'AI が提案する名前: ', proposed.map((x) => span('', bold(x.text), at(x.where), ' '))) : null,
  );
}
function asksCard(f, m) {
  if (f.status !== 'proposed') return null;
  const asks = [...(f.unused ? [{ kind: 'unused', text: f.unused + '。', entries: [] }] : []), ...(f.asks || [])];
  const questions = f.notes?.question || [];
  const names = Object.fromEntries((m.proposals || []).map((x) => [x.id, x.name]));
  if (!asks.length && !questions.length)
    return card(
      '確認してほしいこと',
      null,
      el('p', { class: f.settled ? '' : 'mute' }, f.settled ? '根拠がそろっているため、確認は不要です（自動で確定できます）。' : ASK),
    );
  const item = (a) => {
    const ids = a.entries || [];
    const act =
      a.kind === 'single'
        ? el('button', { disabled: g2.busy, onclick: () => decide('confirm', { ids: [f.id] }) }, 'この内容で確定する')
        : a.kind === 'unlisted' && a.suggest && names[a.suggest]
          ? el('button', { disabled: g2.busy, onclick: () => moveTo(f, ids, a.suggest) }, a.suggest + '『' + names[a.suggest] + '』にまとめる')
          : null;
    const hint =
      a.kind === 'conflict'
        ? '正しい行の案へ、下の「操作」で入口を選んで移してください。'
        : a.kind === 'unlisted'
          ? (a.why ? '近い機能: ' + a.why + '。' : '') + '一覧に入れるなら近い案へまとめ、使っていないなら除外してください。'
          : a.kind === 'unused'
            ? '使っていなければ、下の「操作」で除外してください。ブックマークや外部のシステムから開く画面なら、確定してください。'
            : '';
    return el('li', null, div('', a.text), hint ? small(hint) : null, act ? div('decide', act) : null);
  };
  return el(
    'section',
    { class: 'card attention' },
    div('cardHead', heading('確認してほしいこと'), small(num(asks.length + questions.length) + ' 件')),
    el(
      'ul',
      { class: 'tasks asks' },
      asks.map(item),
      questions.map((q) => el('li', null, div('', q.text, badge('agent', 'AI', '質問')), at(q.where))),
    ),
  );
}
function cluesCard(f) {
  const clues = f.clues || [];
  const docs = f.sources?.document || [],
    pages = f.sources?.runtime || [];
  const list = (xs, none) => (xs.length ? el('ul', { class: 'paths mono' }, xs.map((x) => el('li', null, breakable(x)))) : div('mute', none));
  return card(
    '根拠',
    'まとめ方と名前を支えるもの',
    clues.length
      ? el(
          'ul',
          { class: 'tasks' },
          clues.map((c) =>
            el('li', null, bold(c.row), Object.entries(c.how).map(([k, w]) => div('', badge('good', '✓', CLUE[k] || k), '　', breakable(w)))),
          ),
        )
      : null,
    div('sources', bold('資料'), list(docs, '対応する行はありません。')),
    div('sources', bold('稼働中の旧システム'), list(pages, '巡回で到達した画面のうち、対応するものはありません。')),
  );
}
function screensCard(f) {
  const ss = f.screens || [];
  const openOf = Object.fromEntries((f.entries || []).filter((e) => e.open).map((e) => [e.id, e.open]));
  return card(
    '画面',
    num(ss.length) + ' 件 · コードから読んだタイトル・入力項目・ボタン',
    ss.length
      ? ss.map((s) =>
          div(
            'screen',
            div('', bold(s.title || fileName(s.module)), s.where ? at(s.where) : null,
              openOf[s.entry] ? span('', '　', el('a', { href: openOf[s.entry], target: '_blank', rel: 'noopener' }, '旧システムで開く ↗')) : null),
            s.fields.length ? div('', small('入力: '), s.fields.join('、')) : null,
            s.buttons.length ? div('', small('ボタン: '), s.buttons.join('、')) : null,
            small(breakable(s.module)),
          ),
        )
      : el('p', { class: 'mute' }, 'コードから画面のタイトルや入力項目を読み取れませんでした。'),
    small('「旧システムで開く」は、データを書き換えない入口にだけ付けています。'),
  );
}
function tablesCard(f) {
  const ts = f.tables || [];
  const changed = ts.filter((t) => t.crud !== 'R'),
    read = ts.filter((t) => t.crud === 'R');
  const row = (t) => el('li', null, crud(t.crud, t.agent), '　', t.label ? bold(t.label) : null, t.label ? '　' : null, span('mono', t.id));
  return card(
    'データ',
    num(changed.length) + ' 件を書き換え · ' + num(read.length) + ' 件を読むだけ',
    changed.length
      ? el('ul', { class: 'paths' }, changed.map(row))
      : el('p', { class: 'mute' }, 'この案の入口からたどれる書き換えはありません（SQL の文字列を使わない読み書き、例えば ORM によるものは、ここに出ません）。'),
    read.length
      ? el('details', { class: 'group' }, el('summary', null, '読むだけのデータ', span('count', read.length)), el('ul', { class: 'paths' }, read.map(row)))
      : null,
    small('C 登録・R 照会・U 更新・D 削除・X ストアドの実行・W 書き込み（SQL が分からないもの）'),
  );
}
const othersOf = (m, f) => (m.proposals || []).filter((x) => x.status === 'proposed' && x.id !== f.id).map((x) => [x.id, x.id + '　' + x.name]);
function decisionCard(f, m) {
  if (f.status !== 'proposed')
    return card(
      '確認の結果',
      null,
      el('p', null, f.status === 'confirmed' ? badge('good', '✓', '確定') : badge('', '–', '除外'), f.reason ? '　理由: ' + f.reason : ''),
      small('確定か除外をした案は変更できません（コマンドでも同じです）。'),
      said(),
    );
  const draft = draftOf(f);
  const ids = f.entries.map((e) => e.id);
  const others = othersOf(m, f);
  const busy = g2.busy;
  return el(
    'section',
    { class: 'card' + (f.review ? ' attention' : '') },
    div('cardHead', heading('この案の確認'), small('確認ポイント G2')),
    el('p', null, f.settled && f.evidence !== 'triple' ? AGREED : WHY[f.evidence] || ''),
    div('decide', el('button', { class: 'primary', disabled: busy, onclick: () => decide('confirm', { ids: [f.id] }) }, 'この案を確定する')),
    div(
      'decideRow',
      el('label', { class: 'fld' }, '機能名', typed({ 'aria-label': '機能名' }, draft, 'name')),
      el(
        'button',
        {
          disabled: busy,
          onclick: () => {
            const name = draft.name.trim();
            if (!name) return warn('機能名を入力してください。');
            decide('group', { features: [{ name, entries: ids }] });
          },
        },
        '名前を変更',
      ),
    ),
    others.length
      ? div(
          'decideRow',
          el('label', { class: 'fld' }, 'ほかの案にまとめる（この案の入口をすべて移します）', chooser('まとめる先の案', draft, 'into', others)),
          el(
            'button',
            { disabled: busy, onclick: () => (draft.into ? moveTo(f, ids, draft.into) : warn('まとめる先の案を選んでください。')) },
            'この案をまとめる',
          ),
        )
      : null,
    div(
      'decideRow',
      el('label', { class: 'fld' }, '除外する（移行しない）', typed({ 'aria-label': '除外の理由', placeholder: '理由（必須）。例: 本番では使っていない管理用の画面' }, draft, 'reason')),
      el(
        'button',
        {
          disabled: busy,
          onclick: () => {
            const reason = draft.reason.trim();
            if (!reason) return warn('除外の理由を入力してください。');
            decide('group', { exclude: [{ entries: ids, reason }] });
          },
        },
        '除外する',
      ),
    ),
    said(),
  );
}
function proposalEntries(f, m) {
  const open = f.status === 'proposed' && f.entries.length > 1;
  const draft = draftOf(f);
  for (const id of [...draft.moving]) if (!f.entries.some((e) => e.id === id)) draft.moving.delete(id);
  const box = (e) => {
    const b = el('input', { type: 'checkbox', 'aria-label': e.name + ' を選ぶ', checked: draft.moving.has(e.id) });
    b.onchange = () => {
      b.checked ? draft.moving.add(e.id) : draft.moving.delete(e.id);
      drawDetail(model);
    };
    return b;
  };
  const n = draft.moving.size;
  const move = () => {
    if (!draft.target) return warn('移し先を選んでください。');
    const ids = f.entries.filter((e) => draft.moving.has(e.id)).map((e) => e.id);
    const name = (draft.newName || '').trim() || f.entries.find((e) => draft.moving.has(e.id)).name;
    moveTo(f, ids, draft.target, name);
  };
  const does = (e) => {
    const w = writes(e.crud);
    return w.length
      ? w.map(([t, c]) => div('', crud(c), '　', span('mono', t.replace(/^db:/, ''))))
      : e.crud
        ? small('読むだけ')
        : f.manyEntries
          ? small('—')
          : small('データなし');
  };
  return card(
    '操作',
    num(f.entries.length) + ' 件 · 入口ごとの画面の文字と、書き換えるデータ',
    div(
      'tableWrap flat',
      el(
        'table',
        null,
        el('thead', null, el('tr', null, open ? el('th', { class: 'pick' }) : null, ['入口', '画面の文字', 'データ'].map((t) => el('th', null, t)))),
        el(
          'tbody',
          null,
          f.entries.slice(0, limit.entries).map((e) =>
            el(
              'tr',
              null,
              open ? el('td', { class: 'pick' }, box(e)) : null,
              el(
                'td',
                { class: 'mono' },
                breakable(e.name),
                e.missing ? div('mute', '証拠にありません') : e.path ? div('mute', breakable(e.path + ':' + e.line)) : null,
              ),
              el('td', null, (e.words || []).join('、') || small('—'), e.open ? div('', el('a', { href: e.open, target: '_blank', rel: 'noopener' }, '開く ↗')) : null),
              el('td', { class: 'does' }, does(e)),
            ),
          ),
        ),
      ),
    ),
    pager('entries', f.entries.length, drawDetail),
    f.manyEntries ? small('入口が多いため、入口ごとのデータは省いています（案全体のデータは右の「データ」）。') : null,
    open
      ? div(
          'decideRow',
          el(
            'label',
            { class: 'fld' },
            '選んだ入口（' + num(n) + ' 件）の移し先',
            chooser('入口の移し先', draft, 'target', [['new', '新しい機能に分ける'], ...othersOf(m, f)]),
          ),
          draft.target === 'new'
            ? el('label', { class: 'fld' }, '新しい機能の名前', typed({ 'aria-label': '新しい機能の名前', placeholder: '空なら最初の入口の名前' }, draft, 'newName'))
            : null,
          el('button', { disabled: !n || g2.busy, onclick: move }, '選んだ入口を移す'),
        )
      : null,
  );
}
function proposalData(f) {
  return card(
    'データ',
    num(f.data.length) + ' 件 · 入口からたどれる読み書き',
    f.data.length
      ? el('ul', { class: 'paths' }, f.data.map((d) => el('li', null, span('mode ' + d.mode + (d.agent ? ' agent' : ''), d.mode), '　', span('mono', d.id))))
      : el('p', { class: 'mute' }, 'この案の入口からたどれるデータはありません。'),
    f.agentOnly?.resources ? small('点線の枠: agent の報告だけでつながるデータ（' + num(f.agentOnly.resources) + ' 件）') : null,
  );
}
function proposalFiles(f) {
  const by = new Map();
  for (const x of f.files) push(by, x.layer, x);
  const layers = [...by.keys()].sort((a, b) => (a ?? 99) - (b ?? 99));
  const parts = (x) => (x.parts.length ? small('　' + x.parts.slice(0, 4).join(', ') + (x.parts.length > 4 ? ' ほか ' + (x.parts.length - 4) : '')) : null);
  return card(
    'ファイル',
    num(f.fileCount) + ' ファイル · 入口からの段数ごと',
    f.files.length
      ? layers.map((k) =>
          div(
            'layerGroup',
            small(k === 0 ? '入口' : k == null ? 'そのほか' : k + ' 段先'),
            el('ul', { class: 'paths mono' }, by.get(k).map((x) => el('li', null, breakable(x.path), parts(x)))),
          ),
        )
      : el('p', { class: 'mute' }, 'この案の入口からたどれる旧側のファイルはありません。'),
    f.fileCount > f.files.length ? small('ほか ' + num(f.fileCount - f.files.length) + ' ファイル（すべて: cm features show --id ' + f.id + ' --json）') : null,
  );
}
function proposalMoves(f) {
  const ts = f.transitions || [];
  return ts.length
    ? card(
        '遷移先',
        num(ts.length) + ' 件 · リクエストが移る先の入口',
        el('ul', { class: 'paths' }, ts.map((t) => el('li', null, span('mono', t.name), '　', t.feature ? link({ id: t.feature }) : small('どの案にも属していません')))),
      )
    : null;
}
function proposalRules(f) {
  const rs = f.rules || [];
  return rs.length
    ? card('業務ルール', num(rs.length) + ' 件', el('ul', { class: 'tasks' }, rs.map((r) => el('li', null, r.text, small('　' + r.path + ':' + r.line)))))
    : null;
}
function proposalGaps(f) {
  return f.gapCount
    ? card(
        '調査で分からなかったこと',
        num(f.gapCount) + ' 件 · この案のファイルについて',
        el('ul', { class: 'tasks' }, f.gaps.map((t) => el('li', null, t))),
        f.gapCount > f.gaps.length ? small('すべて: cm gaps --feature ' + f.id) : null,
      )
    : null;
}
