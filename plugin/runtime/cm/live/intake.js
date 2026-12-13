let IN = null,
  FORM = null,
  RESULT = null,
  STEP = 0,
  DRAFT = null;
let revision = 0,
  saving = false;
const DRAFT_KEY = 'cm-intake-draft',
  NL = '\n';
const STEPS = [
  { t: '範囲', h: '旧側と新側の場所', ok: (f) => f.system && f.components.every((c) => c.id && c.path) },
  { t: '技術', h: '技術とバージョン', ok: (f) => f.components.every((c) => c.stack) },
  { t: '実行環境', h: '起動方法・接続先', ok: (f) => f.components.some((c) => c.side === 'legacy' && c.url) },
  { t: '制約・ルール', h: '任意', ok: (f) => f.constraints },
  { t: '確認と保存', h: 'AGENTS.md のプレビュー', ok: () => RESULT?.system },
];
const NORMS = [
  '文字コード: ',
  '日付・時刻の形式とタイムゾーン: ',
  '金額の精度と端数処理: ',
  '変更してはいけない範囲: ',
  '使用禁止の技術: ',
  '画面デザインの変更可否: ',
  '命名規則・コメントの言語: ',
  'テストの網羅率の目標: ',
];

async function loadIntake() {
  try {
    const r = await fetch('/api/intake', { cache: 'no-store' });
    IN = await r.json();
    FORM = IN.form;
    try {
      const draft = localStorage.getItem(DRAFT_KEY);
      DRAFT = !IN.exists && draft ? JSON.parse(draft) : null;
    } catch {
      DRAFT = null;
    }
    drawIntake();
  } catch {
    IN = null;
    $('intakeView').replaceChildren('設定を読み込めませんでした。', el('button', { onclick: loadIntake }, '再試行'));
  }
}
function touch() {
  revision++;
  if (!IN.exists) {
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify(FORM));
    } catch {}
  }
  RESULT = null;
  drawResult();
  drawStepper();
}
function goStep(n) {
  STEP = n;
  drawStepper();
  $('step' + n).scrollIntoView?.({ block: 'start' });
  if (n === 4 && !saving && !RESULT?.system) verify();
}
function drawStepper() {
  $('progress').textContent = 'ステップ ' + (STEP + 1) + ' / 5';
  $('stepper').replaceChildren(
    ...STEPS.map((s, i) => {
      const done = s.ok(FORM);
      return el(
        'button',
        { class: (i === STEP ? 'current ' : '') + (done ? 'done' : ''), onclick: () => goStep(i) },
        bold(done ? '✓' : String(i + 1)),
        span('', s.t, small(s.h)),
      );
    }),
  );
}
function inp(obj, key, label, ph, area, help) {
  const i = el(area ? 'textarea' : 'input', { placeholder: ph || '', rows: area ? '4' : '1' });
  i.value = obj[key] || '';
  i.oninput = () => {
    obj[key] = i.value;
    touch();
    if (key === 'id' || key === 'path') drawComponents();
    if (key === 'path') $('scan').replaceChildren(scanHits());
    if (key === 'test') i.parentElement.querySelector('small').hidden = !!i.value.trim();
  };
  i.onfocus = () => {
    STEP = Number(i.closest('section').id.slice(4));
    drawStepper();
  };
  const note =
    key === 'test' ? small(span('warn', 'テストコマンドが未入力です。新側のテストと canary を確認できません。')) : null;
  if (note) note.hidden = !!i.value.trim();
  return el('label', { class: 'fld' }, el('span', null, label), i, note, help ? el('small', null, help) : null);
}
function chk(obj, key, label, help) {
  const i = el('input', { type: 'checkbox' });
  i.checked = !!obj[key];
  i.onchange = () => {
    obj[key] = i.checked;
    touch();
  };
  return el('label', { class: 'fld chk' }, i, el('span', null, label), help ? el('small', null, help) : null);
}
function newComp(side) {
  const prefix = side === 'legacy' ? 'old-' : 'new-';
  let n = FORM.components.filter((x) => x.side === side).length + 1;
  while (FORM.components.some((c) => c.id === prefix + n)) n++;
  return {
    id: prefix + n,
    side,
    path: '',
    stack: '',
    url: '',
    testOnly: false,
    start: '',
    reset: '',
    test: '',
    testReports: '',
    entryPaths: '',
  };
}
function fillSide(path, side) {
  if (FORM.components.some((c) => c.path === path)) return;
  const c =
    FORM.components.find((x) => x.side === side && !x.path) ||
    (() => {
      const n = newComp(side);
      FORM.components.push(n);
      return n;
    })();
  c.path = path;
  touch();
  drawIntake();
}
function sideName(s) {
  return s === 'legacy' ? '旧システム' : '新システム';
}
function scanHits() {
  const sc = IN.scan,
    hits = el('div', { class: 'hits' });
  for (const r of sc.repos)
    hits.append(
      el(
        'div',
        { class: 'hit' },
        el('code', null, r.path),
        el('span', { class: 'mute' }, (r.git ? 'Git ' : '') + r.markers.join(' ')),
        FORM.components.some((c) => c.path === r.path)
          ? span('pass', sideName(FORM.components.find((c) => c.path === r.path).side) + 'に設定済み')
          : [
              el('button', { onclick: () => fillSide(r.path, 'legacy') }, '旧システムに設定'),
              el('button', { onclick: () => fillSide(r.path, 'target') }, '新システムに設定'),
            ],
      ),
    );
  for (const d of sc.documents)
    hits.append(
      el(
        'div',
        { class: 'hit' },
        el('code', null, d.path),
        el('span', { class: 'mute' }, '資料 ' + d.count + ' 件'),
        el(
          'button',
          {
            onclick: () => {
              const a = FORM.documents.split(NL).filter(Boolean);
              if (!a.includes(d.path)) a.push(d.path);
              FORM.documents = a.join(NL);
              touch();
              drawIntake();
            },
          },
          '設計資料に追加',
        ),
      ),
    );
  return sc.repos.length || sc.documents.length
    ? el('div', { class: 'panel' }, el('h3', null, '作業フォルダ内で見つかったリポジトリ・資料'), hits)
    : el(
        'div',
        { class: 'mute' },
        '作業フォルダ内にリポジトリや資料は見つかりませんでした。場所を直接入力してください。',
      );
}
function stepScope() {
  const f = FORM,
    box = el('div');
  box.append(
    el('div', { id: 'scan' }, scanHits()),
    el(
      'div',
      { class: 'two' },
      inp(f, 'system', 'システム名（英数字・ハイフン）', 'my-system'),
      inp(f, 'goal', '移行の目的', '例: 旧技術から新技術へ移行する。画面の動作は変えない'),
    ),
  );
  for (const side of ['legacy', 'target']) {
    const sec = el(
      'div',
      { class: 'panel' },
      el('h3', null, side === 'legacy' ? '旧システム（読み取り専用。変更しません）' : '新システム（新側）'),
    );
    for (const c of f.components.filter((x) => x.side === side))
      sec.append(
        el(
          'div',
          { class: 'line' },
          inp(c, 'id', '名前', 'old-web'),
          inp(c, 'path', '場所（作業フォルダからの相対パス）', 'legacy/old-web'),
          el(
            'button',
            {
              class: 'ghost',
              title: 'この行を削除',
              onclick: () => {
                FORM.components = FORM.components.filter((x) => x !== c);
                touch();
                drawIntake();
              },
            },
            '削除',
          ),
        ),
      );
    sec.append(
      el(
        'button',
        {
          onclick: () => {
            f.components.push(newComp(side));
            touch();
            drawIntake();
          },
        },
        '＋ ' + sideName(side) + 'の場所を追加',
      ),
    );
    box.append(sec);
  }
  box.append(
    inp(
      f,
      'documents',
      '設計書・資料の場所（1 行に 1 件）',
      'documents/基本設計書',
      true,
      'なければ空欄のままで構いません。その場合は、コードと実際の動作から機能を推定します。',
    ),
  );
  return box;
}
function stepStack() {
  const box = el('div');
  box.append(
    el(
      'div',
      { class: 'mute' },
      '言語・フレームワークとそのバージョンを入力してください。新システムの技術が未定の場合は「未定」と入力し、調査後に決めることもできます。',
    ),
  );
  for (const c of FORM.components)
    box.append(
      el(
        'div',
        { class: 'stackRow' },
        div('', bold(c.id), small(c.path || '場所未入力')),
        inp(
          c,
          'stack',
          '技術とバージョン',
          c.side === 'legacy'
            ? '例: 使用している言語・フレームワークとバージョン'
            : '例: 新側の言語・フレームワークとバージョン',
        ),
      ),
    );
  return box;
}
function stepRun() {
  const f = FORM,
    box = el('div');
  for (const c of f.components) {
    const legacy = c.side === 'legacy';
    box.append(
      el(
        'div',
        { class: 'panel' },
        el('h3', null, c.id + '（' + sideName(c.side) + '）'),
        el(
          'div',
          { class: 'two' },
          inp(
            c,
            'url',
            legacy ? '稼働中の旧システムの URL（ベース URL のみ）' : '新システムの URL',
            'http://localhost:8080',
          ),
          inp(c, 'start', '起動コマンド（任意）', 'コマンドと引数（空白を含む引数は "" で囲む）'),
        ),
        chk(
          c,
          'testOnly',
          'この URL はテスト環境で、データを更新してもよい',
          '更新を伴うシナリオを実行するには、新旧両方で指定が必要です。',
        ),
        legacy
          ? el(
              'div',
              { class: 'two' },
              inp(c, 'reset', 'データのリセットコマンド（テスト環境のみ）', ''),
              inp(c, 'entryPaths', '巡回を始めるパス（任意・1 行に 1 件）', '/ で始まるパス', true),
            )
          : el(
              'div',
              { class: 'two' },
              inp(c, 'test', 'テストコマンド', 'コマンドと引数'),
              inp(c, 'reset', 'データのリセットコマンド（テスト用）', ''),
            ),
        legacy
          ? null
          : inp(c, 'testReports', 'テストレポートのファイル（glob、1 行に 1 件）', 'reports/**/*.xml', true),
      ),
    );
  }
  box.append(
    el(
      'div',
      { class: 'panel' },
      el('h3', null, 'データベース（環境変数名のみ。値は入力しません）'),
      el(
        'div',
        { class: 'two' },
        inp(f.database, 'kind', '種類', '製品名・バージョン'),
        inp(f.database, 'url', '接続 URL の環境変数名', 'DB_URL'),
      ),
      el(
        'div',
        { class: 'two' },
        inp(f.database, 'user', 'ユーザー名の環境変数名', 'DB_USER'),
        inp(f.database, 'password', 'パスワードの環境変数名', 'DB_PASSWORD'),
      ),
    ),
    el(
      'div',
      { class: 'panel' },
      el('h3', null, 'テスト用ログイン（環境変数名のみ）'),
      el(
        'div',
        { class: 'two' },
        inp(f.login, 'user', 'ログイン ID の環境変数名', 'APP_USER'),
        inp(f.login, 'password', 'パスワードの環境変数名', 'APP_PASSWORD'),
      ),
    ),
  );
  return box;
}
function stepNorms() {
  const f = FORM,
    box = el('div');
  box.append(
    el(
      'div',
      { class: 'mute' },
      '移行作業の間ずっと守るルールを、1 行に 1 件ずつ入力してください。下のボタンを押すと、その項目が追加されます。',
    ),
    el(
      'div',
      { class: 'chips' },
      NORMS.map((n) =>
        el(
          'button',
          {
            onclick: () => {
              f.constraints = (f.constraints ? f.constraints + NL : '') + n;
              touch();
              drawIntake();
            },
          },
          '＋ ' + n.replace(': ', ''),
        ),
      ),
    ),
    inp(f, 'constraints', '制約・ルール（1 行に 1 件）', '', true),
  );
  return box;
}

function drawComponents() {
  $('techFields').replaceChildren(stepStack());
  $('runFields').replaceChildren(stepRun());
}
function drawIntake() {
  const head = [];
  if (DRAFT)
    head.push(
      div(
        'panel',
        '前回保存されなかった入力内容があります。 ',
        el(
          'button',
          {
            onclick: () => {
              FORM = DRAFT;
              DRAFT = null;
              touch();
              drawIntake();
            },
          },
          '復元',
        ),
        el(
          'button',
          {
            onclick: () => {
              DRAFT = null;
              try {
                localStorage.removeItem(DRAFT_KEY);
              } catch {}
              drawIntake();
            },
          },
          '破棄',
        ),
      ),
    );
  if (IN.exists) head.push(small('設定は保存済みです。内容を変更して保存し直せます。'));
  const section = (n, ...kids) =>
    el('section', { id: 'step' + n, class: 'card' }, heading(n + 1 + '　' + STEPS[n].t), ...kids);
  $('intakeView').replaceChildren(
    div(
      'wizard',
      el(
        'nav',
        null,
        el('small', { id: 'progress' }, 'ステップ ' + (STEP + 1) + ' / 5'),
        el('div', { id: 'stepper' }),
        small('パスワードや秘密鍵は入力しないでください。データベースとログインは、環境変数名のみを入力します。'),
      ),
      div(
        'form',
        ...head,
        section(0, div('mute', '移行する旧システムと、新しく作るシステムの場所を指定します。'), stepScope()),
        section(1, el('div', { id: 'techFields' }, stepStack()), el('div', { id: 'packs', class: 'info' })),
        section(
          2,
          div('mute', '稼働中の旧システムと新システムに同じシナリオを流して比較します。'),
          el('div', { id: 'runFields' }, stepRun()),
        ),
        section(3, stepNorms(), el('button', { onclick: () => goStep(4) }, '確認と保存へ →')),
      ),
      el(
        'aside',
        null,
        section(
          4,
          small('チェックだけではファイルを書き込みません。'),
          el('div', { id: 'intakeOut', 'aria-live': 'polite' }),
          div(
            'actions',
            el('button', { id: 'recheck', onclick: verify }, '再チェック'),
            el('button', { id: 'save', class: 'primary', onclick: () => run('apply') }, '保存して AGENTS.md を作成'),
          ),
        ),
        div(
          'card',
          heading('AGENTS.md に書き込む内容　', small('プレビュー')),
          el('pre', { id: 'pv' }),
          small('AGENTS.md に手で書いた文章は、そのまま残ります。'),
        ),
      ),
    ),
  );
  drawStepper();
  drawResult();
}

function drawResult() {
  const out = $('intakeOut');
  out.replaceChildren();
  $('save').disabled = saving || RESULT?.busy || false;
  $('recheck').disabled = saving;
  $('pv').textContent = RESULT?.preview || '「再チェック」でプレビューを表示します。';
  $('packs').textContent = RESULT?.activePacks ? '有効なパック　' + (RESULT.activePacks.join('、') || 'なし') : '';
  if (!RESULT) return;
  if (RESULT.error) out.append(div('fail', RESULT.error));
  for (const k of RESULT.checks || []) {
    out.append(div('check', span(k.level, { ok: 'OK', warn: '注意', fail: '要対応', info: '情報' }[k.level]), k.text));
  }
  if (RESULT.system) {
    const cmd = '/code-modernization:modernize-discover';
    out.append(
      div('pass', '保存しました　' + RESULT.files.join('、')),
      div('', '次の操作　', el('code', null, cmd), ' ', copyBtn(cmd)),
    );
    for (const [id, qs] of Object.entries(RESULT.morePacksQuestions || {})) {
      if (qs.length)
        out.append(
          div(
            '',
            bold(id + ' パックからの追加質問'),
            el(
              'ul',
              null,
              qs.map((q) => el('li', null, q)),
            ),
          ),
        );
    }
  }
}
async function post(kind, body) {
  const response = await fetch('/api/intake/' + kind, {
    method: 'POST',
    body,
    headers: { 'Content-Type': 'application/json', 'X-CM-Token': IN.token },
  });
  return response.json();
}
const failed = { error: '送信できませんでした。cm serve の起動を確認し、ページを再読み込みしてください。' };
async function verify() {
  const token = ++revision,
    body = JSON.stringify(FORM);
  RESULT = { busy: true, checks: [{ level: 'info', text: 'チェック中…' }] };
  drawResult();
  try {
    const checks = await post('check', body);
    if (token !== revision) return;
    const p = await post('preview', body);
    if (token !== revision) return;
    RESULT = { ...checks, preview: p.agents || p.error, activePacks: p.activePacks };
  } catch {
    if (token === revision) RESULT = failed;
  }
  drawResult();
}
async function run(kind) {
  if (saving || stopping) return;
  const token = ++revision,
    body = JSON.stringify(FORM);
  saving = true;
  $('stopServer').disabled = true;
  $('intakeView').inert = true;
  drawResult();
  try {
    const result = await post(kind, body);
    if (token === revision) RESULT = { ...result, preview: RESULT?.preview };
    if (result.system) {
      IN.exists = true;
      DRAFT = null;
      try {
        localStorage.removeItem(DRAFT_KEY);
      } catch {}
      tick();
    }
  } catch {
    RESULT = failed;
  } finally {
    saving = false;
    $('stopServer').disabled = false;
    $('intakeView').inert = false;
    drawResult();
    drawStepper();
  }
}
