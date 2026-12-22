// One feature: where it stands, what differs, what the proof still lacks, and what it depends on.
function stepper(f) {
  const d = f.detail_ext,
    at = STAGES.indexOf(f.stage);
  const state = (i) => (f.stage === 'done' || i < at ? 'done' : i === at ? 'current' : '');
  const diffs = d.differenceCount || 0;
  const proof = f.proof?.verdict,
    hard = f.hardening?.state;
  const steps = [
    ['ベースライン', state(0), d.steps != null ? d.steps + ' ステップ · 揺れ ' + (d.drift ?? 0) : '未取得'],
    ['実装', state(1), d.files?.length ? d.files.length + ' ファイルを登録' : '未登録'],
    ['比較', state(2), d.time ? (diffs ? '差異 ' + diffs + ' 件' : '一致') + ' · ' + time(d.time) : '未実行'],
    [
      '差異の判断',
      f.stage === 'decide' ? 'attention' : state(3),
      f.stage === 'decide' ? diffs + ' 件の判断待ち' : d.accepted ? '受け入れ済み' : diffs || at < 3 ? '—' : '差異なし',
    ],
    [
      '証明',
      proof === 'PROVEN' ? 'done' : proof === 'NOT PROVEN' ? 'failed' : proof ? 'warn' : '',
      proof ? (f.proof.checks || []).filter((k) => k.status === 'pass').length + ' / 7 項目' : '未計算',
    ],
    [
      'セキュリティ強化',
      hard === 'clean' ? 'done' : hard === 'open' ? 'current' : hard === 'stale' ? 'warn' : '',
      { clean: '済み', open: '指摘あり', stale: '再確認が必要' }[hard] || (hard ? '未着手' : '—'),
    ],
  ];
  const mark = { done: ['good', '✓'], current: ['info', '●'], attention: ['serious', '!'], warn: ['warn', '!'], failed: ['critical', '✕'] };
  return el(
    'ol',
    { class: 'stepper' },
    steps.map(([title, s, note], i) => {
      const [kind, m] = mark[s] || ['', String(i + 1)];
      return el('li', { class: 'step ' + s }, icon(kind, m), bold(title), small(note));
    }),
  );
}
function differencesCard(f) {
  const d = f.detail_ext,
    pending = f.stage === 'decide';
  if (!d.differences?.length && !pending) return null;
  return el(
    'section',
    { class: 'card' + (pending ? ' attention' : '') },
    div(
      'cardHead',
      heading('差異 ' + (d.differenceCount ?? d.differences.length) + ' 件'),
      small(pending ? '差異ごとに「直す」か「理由を書いて受け入れる」かを決めます（G3）' : d.accepted ? '受け入れ済み' : ''),
    ),
    d.differences.map((x, i) =>
      div(
        'difference',
        div('', bold(i + 1 + '　'), span('mono', x.path)),
        div(
          'mute',
          x.kind === 'missing'
            ? '新側にありません'
            : x.kind === 'extra'
              ? '新側にだけあります'
              : span('', '旧 ', span('old mono', x.old ?? '—'), ' → 新 ', span('new mono', x.new ?? '—')),
        ),
        x.excerpt?.length ? el('pre', null, x.excerpt.join('\n')) : null,
        x.reason ? div('accepted', '受け入れた理由　' + x.reason) : null,
      ),
    ),
  );
}
function proofCard(f) {
  const d = f.detail_ext;
  const todo = [...(f.todo || [])];
  const advice = (k) => {
    const t = k.status === 'pass' ? null : todo.shift();
    return t && t.startsWith(k.name + ': ') ? t.slice(k.name.length + 2) : t || k.hint;
  };
  return card(
    '証明',
    'ディスク上の証拠から計算した 7 項目',
    f.proof
      ? [
          div('proofHead', verdict(f), dots(f)),
          el(
            'ul',
            { class: 'checks' },
            f.proof.checks.map((k, i) => {
              const [kind, mark, text] = CHECK[k.status] || ['', '?', k.status];
              const todo = advice(k);
              return el(
                'li',
                null,
                icon(kind, mark),
                div('', bold(i + 1 + '. ' + k.name), div('mute', text + '　' + k.detail), todo ? div('hint', '→ ' + todo) : null),
              );
            }),
          ),
        ]
      : el('p', { class: 'mute' }, '比較を実行すると計算されます。'),
    d.probe ? div('note', 'probe　' + d.probe.steps + ' ステップ · 差異 ' + d.probe.differences + ' 件') : null,
    Object.entries(d.tests || {}).map(([id, v]) =>
      div('note', id + '　テスト ' + (v?.tests ?? '—') + ' 件 · canary ' + (v?.canary === 'detected' ? '検出済み' : '未登録')),
    ),
    f.hardening ? div('note', f.hardening.detail) : null,
  );
}
function rulesCard(f) {
  const rules = f.detail_ext.rules || [];
  return card(
    '業務ルールとシナリオ',
    rules.length ? rules.length + ' 件' : null,
    rules.length
      ? div(
          'tableWrap flat',
          el(
            'table',
            null,
            el('thead', null, el('tr', null, ['ID', 'ルール', '根拠', 'シナリオ', '状態'].map((t) => el('th', null, t)))),
            el(
              'tbody',
              null,
              rules.map((r) => {
                const states = r.scenarios.map((s) => s.state);
                return el(
                  'tr',
                  null,
                  el('td', { class: 'mono' }, r.id),
                  el('td', null, r.text),
                  el('td', { class: 'mono mute' }, r.path + ':' + r.line),
                  el('td', null, r.scenarios.map((s) => (s.probe ? 'probe · ' : '') + s.id).join('、') || 'なし'),
                  el(
                    'td',
                    null,
                    !states.length
                      ? badge('warn', '!', '未確認')
                      : states.includes('different')
                        ? badge('serious', '!', '差異')
                        : states.includes('pending')
                          ? badge('', '○', '未比較')
                          : badge('good', '✓', '一致'),
                  ),
                );
              }),
            ),
          ),
        )
      : el('p', { class: 'mute' }, 'この機能の業務ルールは検出されていません。'),
  );
}
function registeredCard(f) {
  const files = f.detail_ext.files || [];
  return card(
    '登録した新側のファイル',
    files.length + ' 件',
    files.length
      ? el('ul', { class: 'paths mono' }, files.map((p) => el('li', null, p)))
      : el('p', { class: 'mute' }, '`cm migrate` で登録すると表示されます。'),
    small('登録した内容から変更があると、登録し直して比較し直します。'),
  );
}
function warningsCard(f) {
  const warnings = f.detail_ext.warnings || [];
  return warnings.length
    ? card('比較の注意', warnings.length + ' 件', el('ul', { class: 'tasks' }, warnings.map((t) => el('li', null, t))))
    : null;
}
function drawDetail(m) {
  const row = m.features.find((r) => r.id === featureId);
  const proposal = !row && m.proposals?.find((p) => p.id === featureId);  // before G2: a proposed feature
  if (proposal) return drawProposal(m, proposal);
  if (!row) {
    put($('view'),
      div('crumbs', el('a', { href: '#features' }, '機能'), ' › ', featureId || ''),
      card('この機能は一覧にありません', null, el('p', { class: 'mute' }, '機能一覧が変わった可能性があります。')),
    );
    return;
  }
  const full = part('/api/feature/' + encodeURIComponent(row.id));
  if (!full || full.error) {
    put($('view'),
      div('crumbs', el('a', { href: '#features' }, '機能'), ' › ', row.id),
      div('pageHead', div('', el('h1', null, span('mono id', row.id), row.name)), div('', verdict(row))),
      full ? unread('機能の詳細', full) : loading('機能の詳細'),
    );
    return;
  }
  // what it is made of and its diagrams, as at G2: they are what the person confirmed
  const about = part('/api/proposal/' + encodeURIComponent(row.id));
  const made = about && !about.error ? { ...about, status: 'confirmed' } : null;
  // the summary's row is the newest state; the details (and the reasons of each proof check) come with the feature
  const f = { ...full, ...row, detail_ext: full.detail_ext, entries: full.entries, proof: full.proof };
  const d = f.detail_ext;
  put($('view'),
    made?.area
      ? div('crumbs', el('a', { href: '#areas' }, '業務機能構成表'), ' › ', el('a', { href: areaHref(made.area.key) }, made.areaName || made.area.key), ' › ', f.id)
      : div('crumbs', el('a', { href: '#features' }, '機能'), ' › ', f.id),
    div(
      'pageHead',
      div(
        '',
        el('h1', null, span('mono id', f.id), f.name),
        el(
          'p',
          null,
          '入口 ',
          // a feature made of a screen's operations has many entries: the first few, and how many more
          span('mono', f.entries.slice(0, 6).map((e) => e.name).join('　')),
          f.entries.length > 6 ? small('　ほか ' + (f.entries.length - 6)) : null,
          '　·　証拠 ',
          LEVEL[f.evidence] || '—',
          '　·　業務ルール ' + (d.rules?.length || 0) + '　·　シナリオ ' + (d.scenarioCount || 0),
        ),
      ),
      div('', verdict(f)),
    ),
    stepper(f),
    f.command
      ? el(
          'section',
          { class: 'next' + (f.stage === 'decide' ? ' human' : '') },
          div('nextHead', span('eyebrow', 'この機能の次の操作'), f.stage === 'decide' ? badge('serious', '!', '確認ポイント G3') : null),
          el('p', { class: 'reason' }, f.detail),
          div('command', el('code', null, f.command), copyBtn(f.command)),
        )
      : null,
    ...(made ? [placeCard(made), partsCard(made)] : []),
    ...(['baseline', 'migrate'].includes(f.stage) ? [made && diagramsCards(made), dependencyCard(f), detailBody(f)] : [detailBody(f), made && diagramsCards(made), dependencyCard(f)]).flat(),
  );
}
function detailBody(f) {
  return div('cols detail', div('stack', differencesCard(f), rulesCard(f)), div('stack', proofCard(f), warningsCard(f), registeredCard(f)));
}
