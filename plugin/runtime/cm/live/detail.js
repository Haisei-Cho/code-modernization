function differences(f) {
  const d = f.detail_ext;
  const pending = f.stage === 'decide';
  const box = div(
    'card ' + (pending ? 'attention' : ''),
    div(
      'heading',
      heading('G3 差異 ' + (d.differenceCount ?? '—') + ' 件'),
      small(pending ? '差異ごとに「直す」か「理由を書いて受け入れる」か' : d.accepted ? '受け入れ済み' : ''),
    ),
    div('', f.detail),
    f.command ? div('command', el('code', null, f.command), copyBtn(f.command)) : null,
  );
  for (const [i, x] of d.differences.entries()) {
    box.append(
      div(
        'difference',
        bold(i + 1 + '　', span('mono', x.path)),
        div(
          '',
          x.kind === 'missing'
            ? '新側にありません'
            : x.kind === 'extra'
              ? '新側のみにあります'
              : span('', '旧 ', span('old mono', x.old ?? '—'), ' → 新 ', span('new mono', x.new ?? '—')),
        ),
        x.excerpt?.length ? el('pre', null, x.excerpt.join('\n')) : null,
        x.reason ? div('pass', '受け入れ理由　' + x.reason) : null,
      ),
    );
  }
  return box;
}
function proofPanel(f) {
  const d = f.detail_ext;
  const box = div('card', div('heading', heading('証明の 7 項目'), small('ディスク上の証拠から計算')));
  if (f.proof) {
    box.append(proofView(f));
    f.proof.checks.forEach((k, i) =>
      box.append(
        div(
          'check',
          bold(span(k.status, { pass: 'OK', fail: '失敗', gap: '不足' }[k.status])),
          div('', i + 1 + ' ' + k.name, div('mute', k.detail)),
        ),
      ),
    );
  } else box.append(small('有効な証明はまだありません。'));
  if (d.probe) box.append(div('', 'probe　' + d.probe.steps + ' ステップ · 差異 ' + d.probe.differences + ' 件'));
  for (const [id, v] of Object.entries(d.tests)) {
    box.append(
      div(
        '',
        id + '　テスト ' + (v?.tests ?? '—') + ' 件 · canary ' + (v?.canary === 'detected' ? '検出済み' : '未登録'),
      ),
    );
  }
  if (f.hardening) box.append(div('mute', f.hardening.detail));
  return box;
}
function ruleTable(rules) {
  const body = el('tbody');
  for (const r of rules) {
    const states = r.scenarios.map((s) => s.state);
    const status = !states.length
      ? span('gap', '不足')
      : states.includes('different')
        ? span('warn', '差異')
        : states.includes('pending')
          ? '未比較'
          : span('pass', '一致');
    body.append(
      el(
        'tr',
        null,
        [
          r.id,
          r.text,
          span('mono', r.path + ':' + r.line),
          r.scenarios.map((s) => (s.probe ? 'probe · ' : '') + s.id).join('、') || 'なし',
          status,
        ].map((x) => el('td', null, x)),
      ),
    );
  }
  return div(
    'card',
    heading('業務ルールとシナリオ'),
    rules.length
      ? div(
          'scroll',
          el(
            'table',
            null,
            el(
              'thead',
              null,
              el(
                'tr',
                null,
                ['ID', 'ルール', '根拠', 'シナリオ', '状態'].map((t) => el('th', null, t)),
              ),
            ),
            body,
          ),
        )
      : small('この機能の業務ルールは検出されていません。'),
  );
}
function drawDetail(f) {
  if (!f) {
    $('detail').replaceChildren(div('card', '指定された機能は一覧にありません。'));
    return;
  }
  const d = f.detail_ext,
    checks = f.proof?.checks || [];
  const [baseline, impl, comparison, gate, probe, , hard] = metrics(f);
  const shared = (f.modules || []).filter(isShared);
  const peers = model.features.filter(
    (row) => row !== f && shared.some((p) => model.modules[p].users.includes(row.id)),
  );
  const graphLink = el('a', { href: '#map', onclick: () => (selection = f.id) }, '全体の関連マップ →');
  const tasks = [...(f.todo || []), ...(d.warnings || [])];
  $('detail').replaceChildren(
    div(
      '',
      el('h1', null, span('mono', f.id), '　', f.name),
      div(
        'meta',
        '証拠レベル ',
        bold(LEVEL[f.evidence]),
        '　入口 ',
        span('mono', f.entries.map((e) => e.name).join('　')),
        '　業務ルール ',
        bold(d.rules.length),
        '　シナリオ ',
        bold(d.scenarioCount),
      ),
    ),
    div(
      'strip',
      stageCard('③ ベースライン', d.drift != null ? span('', baseline, ' · 揺れ ' + d.drift) : baseline),
      stageCard('④ 実装', impl),
      stageCard('⑤ 比較', span('', comparison, d.time ? ' · ' + time(d.time) : '')),
      stageCard('G3 差異の判断', gate, f.stage === 'decide' ? 'attention' : ''),
      stageCard('⑤′ probe', probe),
      stageCard('証明', checks.filter((k) => k.status === 'pass').length + ' / 7 満たす'),
      stageCard('⑥ 強化', hard),
    ),
    div('detailGrid', differences(f), proofPanel(f)),
    div(
      'card',
      div('heading', heading('関連マップ　', small('入口から依存関係をたどって計算')), graphLink),
      div(
        'mapGrid',
        div('scroll', featureDiagram(f)),
        div(
          'peers',
          bold('共有モジュールでつながる機能'),
          peers.length
            ? peers.map((row) =>
                div(
                  '',
                  link(row),
                  '　',
                  shared
                    .filter((p) => model.modules[p].users.includes(row.id))
                    .map(moduleName)
                    .join('、'),
                  small('　' + statusText(row)),
                ),
              )
            : small('なし'),
        ),
      ),
    ),
    div(
      'detailGrid',
      ruleTable(d.rules),
      div(
        'card',
        heading('④ 登録した変更ファイル　', small(d.files.length + ' 件')),
        div(
          'files mono',
          d.files.map((p) => div('', p)),
        ),
        small('登録内容から変更があると、再登録と再比較が必要になります。'),
      ),
    ),
    ...(tasks.length
      ? [
          div(
            'card',
            heading('次の作業・注意事項'),
            tasks.map((t) => div('', t)),
          ),
        ]
      : []),
  );
}
