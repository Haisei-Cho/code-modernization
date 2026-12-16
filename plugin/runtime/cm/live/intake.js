// The setup (gate G1): one question at a time, the answers suggested by what is in the folder.
let IN = null,
  FORM = null,
  RESULT = null,
  STEP = 0,
  DRAFT = null,
  QUESTIONS = null,
  QPACKS = [],
  QFOR = '',
  QERR = '';
let revision = 0,
  saving = false;
const SEEN = new Set([0]);
const DRAFT_KEY = 'cm-intake-draft',
  NL = '\n',
  PACKS = 8,
  LAST = 9;
const CHECK_LEVEL = { ok: 'OK', warn: '注意', fail: '要対応', info: '情報' };
const sideOf = (side) => FORM.components.filter((c) => c.side === side);
const STEPS = [
  {
    t: 'システム',
    h: '名前と移行の目的',
    q: 'このシステムの名前と、移行の目的を教えてください',
    ok: (f) => f.system && f.goal,
    body: stepSystem,
  },
  {
    t: '旧コード',
    h: '場所と技術',
    q: '旧システムのコードはどこにありますか',
    ok: () => sideOf('legacy').length && sideOf('legacy').every((c) => c.id && c.path),
    body: stepLegacy,
  },
  { t: '設計書', h: '任意', q: '設計書や資料はありますか', ok: (f, seen) => seen || f.documents, body: stepDocs },
  {
    t: '旧システムの URL',
    h: '稼働中の画面',
    q: '稼働中の旧システムの URL を教えてください',
    ok: () => sideOf('legacy').every((c) => c.url),
    body: stepUrl,
  },
  {
    t: 'データ',
    h: '変更してよいか・接続先',
    q: 'この旧システムのデータを、比較のために変更してもよいですか',
    ok: (f, seen) => seen,
    body: stepData,
  },
  { t: 'ログイン', h: 'テスト用の利用者', q: '画面を使うのにログインが必要ですか', ok: (f, seen) => seen, body: stepLogin },
  {
    t: '新コード',
    h: '場所と技術',
    q: '新しいコードはどこに、どの技術で作りますか',
    ok: () => sideOf('target').length && sideOf('target').every((c) => c.id && c.path && c.stack),
    body: stepTarget,
  },
  {
    t: 'ルール・注意事項',
    h: '任意',
    q: '移行作業の間、守るルールや注意することはありますか',
    ok: (f, seen) => seen || f.constraints,
    body: stepRules,
  },
  { t: 'パックの質問', h: '技術ごとの確認', q: '技術ごとの質問に答えてください', ok: (f, seen) => seen, body: stepPacks },
  {
    t: '確認と保存',
    h: 'チェックと AGENTS.md',
    q: '内容を確認して保存します',
    ok: () => RESULT?.system,
    body: stepSave,
  },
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
  STEP = Math.max(0, Math.min(LAST, n));
  SEEN.add(STEP);
  drawStep();
  drawStepper();
  globalThis.scrollTo?.(0, 0);
  if (STEP === PACKS && (QUESTIONS === null || QFOR !== packKey())) askPacks();
  if (STEP === LAST && !saving && !RESULT) verify();
}
function drawStepper() {
  $('progress').textContent = 'ステップ ' + (STEP + 1) + ' / ' + STEPS.length;
  $('stepper').replaceChildren(
    ...STEPS.map((s, i) => {
      const done = s.ok(FORM, SEEN.has(i) && i !== STEP);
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
    if (key === 'path') $('scan').replaceChildren(scanHits(obj.side));
  };
  return el('label', { class: 'fld' }, el('span', null, label), i, help ? el('small', null, help) : null);
}
function chk(obj, key, label, help) {
  const i = el('input', { type: 'checkbox' });
  i.checked = !!obj[key];
  i.onchange = () => {
    obj[key] = i.checked;
    touch();
    drawStep();
  };
  return el('label', { class: 'fld chk' }, i, el('span', null, label), help ? el('small', null, help) : null);
}
function newComp(side) {
  const prefix = side === 'legacy' ? 'old-' : 'new-';
  let n = sideOf(side).length + 1;
  while (FORM.components.some((c) => c.id === prefix + n)) n++;
  return side === 'legacy'
    ? {
        id: prefix + n,
        side,
        path: '',
        stack: '',
        artifacts: '',
        url: '',
        entryPaths: '',
        start: '',
        testOnly: false,
        reset: '',
      }
    : { id: prefix + n, side, path: '', stack: '' };
}
function fillSide(path, side) {
  if (FORM.components.some((c) => c.path === path)) return;
  const c =
    sideOf(side).find((x) => !x.path) ||
    (() => {
      const n = newComp(side);
      FORM.components.push(n);
      return n;
    })();
  c.path = path;
  touch();
  drawStep();
}
function removeComp(c) {
  return el(
    'button',
    {
      class: 'ghost',
      title: 'この場所を削除',
      onclick: () => {
        FORM.components = FORM.components.filter((x) => x !== c);
        touch();
        drawStep();
      },
    },
    '削除',
  );
}
function addComp(side, label) {
  return el(
    'button',
    {
      onclick: () => {
        FORM.components.push(newComp(side));
        touch();
        drawStep();
      },
    },
    label,
  );
}
function scanHits(side) {
  const repos = IN.scan.repos,
    hits = el('div', { class: 'hits' });
  for (const r of repos) {
    const used = FORM.components.find((c) => c.path === r.path);
    hits.append(
      el(
        'div',
        { class: 'hit' },
        el('code', null, r.path),
        el('span', { class: 'mute' }, (r.git ? 'Git ' : '') + r.markers.join(' ')),
        used
          ? span('pass', (used.side === 'legacy' ? '旧コード' : '新コード') + 'に設定済み')
          : el(
              'button',
              { onclick: () => fillSide(r.path, side) },
              side === 'legacy' ? '旧コードに設定' : '新コードに設定',
            ),
      ),
    );
  }
  return repos.length
    ? el('div', { class: 'panel' }, el('h3', null, '作業フォルダ内で見つかったリポジトリ'), hits)
    : el('div', { class: 'mute' }, '作業フォルダ内にリポジトリは見つかりませんでした。場所を直接入力してください。');
}

function stepSystem() {
  return [
    inp(FORM, 'system', 'システム名', '例: 受注管理', false, '日本語でも構いません（1 行）。'),
    inp(FORM, 'goal', '移行の目的', '例: 旧技術から新技術へ移行する。画面の動作は変えない', true),
  ];
}
function stepLegacy() {
  const rows = sideOf('legacy').map((c) =>
    el(
      'div',
      { class: 'panel' },
      el(
        'div',
        { class: 'line' },
        inp(c, 'id', '名前', 'old-web'),
        inp(c, 'path', '場所（作業フォルダからの相対パス）', 'legacy/web'),
        sideOf('legacy').length > 1 ? removeComp(c) : null,
      ),
      inp(
        c,
        'stack',
        '技術とバージョン（任意）',
        '例: 使用している言語・フレームワークとバージョン',
        false,
        '空欄の場合は、ファイルの内容からパックが判定します。',
      ),
      inp(
        c,
        'artifacts',
        'ビルド済みのファイルの場所（任意・1 行に 1 件）',
        '',
        true,
        'ソースにない部品（ビルド済みのライブラリなど）があれば、その場所を書きます。',
      ),
    ),
  );
  return [
    div('mute', '旧コードは読むだけで、変更しません。'),
    el('div', { id: 'scan' }, scanHits('legacy')),
    rows,
    addComp('legacy', '＋ 旧コードの場所を追加'),
  ];
}
function stepDocs() {
  const docs = IN.scan.documents;
  return [
    docs.length
      ? el(
          'div',
          { class: 'panel' },
          el('h3', null, '作業フォルダ内で見つかった資料'),
          el(
            'div',
            { class: 'hits' },
            docs.map((d) =>
              el(
                'div',
                { class: 'hit' },
                el('code', null, d.path),
                el('span', { class: 'mute' }, '資料 ' + d.count + ' 件'),
                FORM.documents.split(NL).includes(d.path)
                  ? span('pass', '追加済み')
                  : el(
                      'button',
                      {
                        onclick: () => {
                          FORM.documents = FORM.documents.split(NL).filter(Boolean).concat(d.path).join(NL);
                          touch();
                          drawStep();
                        },
                      },
                      '設計書に追加',
                    ),
              ),
            ),
          ),
        )
      : null,
    inp(
      FORM,
      'documents',
      '設計書・資料の場所（1 行に 1 件）',
      'documents/基本設計書',
      true,
      'なければ空欄のままで構いません。その場合は、コードと実際の動作から機能を推定します。',
    ),
  ];
}
function stepUrl() {
  return [
    div('mute', '稼働中の旧システムと新システムに同じ操作を流して、結果を比べます。'),
    sideOf('legacy').map((c) =>
      el(
        'div',
        { class: 'panel' },
        el('h3', null, c.id),
        inp(c, 'url', '稼働中の旧システムの URL（ベース URL のみ）', 'http://localhost:8080'),
        inp(c, 'entryPaths', '巡回を始めるパス（任意・1 行に 1 件）', '/ で始まるパス', true),
      ),
    ),
  ];
}
function stepData() {
  const db = FORM.database;
  return [
    sideOf('legacy').map((c) =>
      el(
        'div',
        { class: 'panel' },
        el('h3', null, c.id + (c.url ? '　' + c.url : '')),
        chk(
          c,
          'testOnly',
          'はい。テスト環境なので、比較のためにデータを変更してよい',
          'いいえの場合、データを変更する機能は自動では比較せず、画面の表示だけを比べます。',
        ),
        c.testOnly
          ? inp(
              c,
              'reset',
              'データを元に戻すコマンド（任意）',
              'コマンドと引数（空白を含む引数は "" で囲む）',
              false,
              'あれば、データを変更する機能を比べる前に毎回実行します。なければ、その機能は自動で比較できません。',
            )
          : null,
      ),
    ),
    el(
      'div',
      { class: 'panel' },
      el('h3', null, 'データベース（任意）'),
      small(
        '値（パスワードなど）はここに入力しません。環境変数の名前だけを入力し、値は作業フォルダの .env に「名前=値」の形で書きます（.env は Git に登録されません）。',
      ),
      inp(db, 'kind', '種類', '製品名とバージョン'),
      el(
        'div',
        { class: 'two' },
        inp(db, 'url', '接続 URL の環境変数名', 'DB_URL'),
        inp(db, 'user', 'ユーザー名の環境変数名', 'DB_USER'),
      ),
      inp(db, 'password', 'パスワードの環境変数名', 'DB_PASSWORD'),
    ),
  ];
}
function stepLogin() {
  return [
    div('mute', 'ログインが必要な場合は、テスト用の利用者の環境変数名を入力します。不要なら空欄のまま次へ進みます。'),
    el(
      'div',
      { class: 'two' },
      inp(FORM.login, 'user', 'ログイン ID の環境変数名', 'APP_USER'),
      inp(FORM.login, 'password', 'パスワードの環境変数名', 'APP_PASSWORD'),
    ),
    small('値は作業フォルダの .env に書きます。'),
  ];
}
function stepTarget() {
  const rows = sideOf('target').map((c) =>
    el(
      'div',
      { class: 'panel' },
      el(
        'div',
        { class: 'line' },
        inp(c, 'id', '名前', 'new-web'),
        inp(c, 'path', '場所（作業フォルダからの相対パス）', 'modernized/web'),
        sideOf('target').length > 1 ? removeComp(c) : null,
      ),
      inp(
        c,
        'stack',
        '技術とバージョン',
        '例: 新側の言語・フレームワークとバージョン',
        false,
        '未定の場合は「未定」と入力し、調査の後で決めることもできます。',
      ),
    ),
  );
  return [
    div(
      'info',
      'まだない場所で構いません。新しいプロジェクトは modernize-migrate で作ります。起動やテストのコマンドも、そのとき agent が登録するので、ここでは入力しません。',
    ),
    el('div', { id: 'scan' }, scanHits('target')),
    rows,
    addComp('target', '＋ 新コードの場所を追加'),
  ];
}
function stepRules() {
  return [
    div('mute', '1 行に 1 件ずつ入力します。AGENTS.md の「ルール・注意事項」に書き込み、agent が作業のたびに読みます。'),
    el(
      'div',
      { class: 'chips' },
      NORMS.map((n) =>
        el(
          'button',
          {
            onclick: () => {
              FORM.constraints = (FORM.constraints ? FORM.constraints + NL : '') + n;
              touch();
              drawStep();
            },
          },
          '＋ ' + n.replace(': ', ''),
        ),
      ),
    ),
    el('div', { class: 'rules' }, inp(FORM, 'constraints', 'ルール・注意事項（1 行に 1 件）', '', true)),
  ];
}
function stepPacks() {
  return [el('div', { id: 'packQs' })];
}
function stepSave() {
  return [
    small('「再チェック」だけではファイルを書き込みません。'),
    el('div', { id: 'intakeOut', 'aria-live': 'polite' }),
    div(
      'actions',
      el('button', { id: 'recheck', onclick: verify }, '再チェック'),
      el('button', { id: 'save', class: 'primary', onclick: () => run('apply') }, '保存して AGENTS.md を作成'),
    ),
    el('h3', null, 'AGENTS.md に書き込む内容'),
    el('pre', { id: 'pv' }),
    small('AGENTS.md に手で書いた文章は、そのまま残ります。'),
  ];
}

function drawStep() {
  const s = STEPS[STEP];
  $('stepCard').replaceChildren(
    small('ステップ ' + (STEP + 1) + '　' + s.t),
    heading(s.q),
    el('div', { class: 'stepBody' }, [s.body()].flat(Infinity)),
    div(
      'stepNav',
      STEP > 0 ? el('button', { onclick: () => goStep(STEP - 1) }, '← 前へ') : null,
      STEP < LAST ? el('button', { class: 'primary', onclick: () => goStep(STEP + 1) }, '次へ →') : null,
    ),
  );
  if (STEP === PACKS) drawQuestions();
  if (STEP === LAST) drawResult();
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
  head.push(
    small(
      IN.exists
        ? '設定は保存済みです。内容を変更して保存し直せます。'
        : '作業フォルダの中身から推定した値を入れてあります。違っていれば直してください。',
    ),
  );
  $('intakeView').replaceChildren(
    div(
      'wizard',
      el(
        'nav',
        null,
        el('small', { id: 'progress' }),
        el('div', { id: 'stepper' }),
        small('パスワードなどの値は入力しません。環境変数の名前だけを入力し、値は .env に書きます。'),
      ),
      div('form', ...head, el('section', { id: 'stepCard', class: 'card' })),
    ),
  );
  drawStep();
  drawStepper();
}

// The packs that the answers so far turn on, and their questions (answers go to AGENTS.md).
const packKey = () => JSON.stringify({ ...FORM, packAnswers: [] });
async function askPacks() {
  const token = ++revision;
  QUESTIONS = null;
  QERR = '';
  QFOR = packKey();
  drawQuestions();
  try {
    const p = await post('preview', JSON.stringify(FORM));
    if (token !== revision) return;
    if (p.error) QERR = p.error;
    else {
      QUESTIONS = p.questions || [];
      const asked = new Set(QUESTIONS.map((q) => q.pack + NL + q.question));
      FORM.packAnswers = (FORM.packAnswers || []).filter((a) => asked.has(a.pack + NL + a.question));
      QPACKS = p.activePacks || [];
    }
  } catch {
    if (token === revision) QERR = failed.error;
  }
  drawQuestions();
  drawStepper();
}
function answerOf(q) {
  FORM.packAnswers ??= [];
  let a = FORM.packAnswers.find((x) => x.pack === q.pack && x.question === q.question);
  if (!a) {
    a = { pack: q.pack, question: q.question, answer: '' };
    FORM.packAnswers.push(a);
  }
  return a;
}
function drawQuestions() {
  if (STEP !== PACKS) return;
  const box = $('packQs');
  if (QERR) return box.replaceChildren(div('fail', 'パックを判定できません: ' + QERR), small('前のステップの入力を確認してください。'));
  if (QUESTIONS === null) return box.replaceChildren(div('mute', '入力内容から、使うパックを判定しています…'));
  box.replaceChildren(
    div('info', '有効なパック　' + (QPACKS.join('、') || 'なし')),
    QUESTIONS.length
      ? small('わからない質問は空欄のままで構いません。後で agent が確認します。')
      : div('mute', 'この構成で有効なパックからの質問はありません。次へ進んでください。'),
    ...QUESTIONS.map((q) => inp(answerOf(q), 'answer', [span('qPack', q.pack), q.question], '', true)),
  );
}

function drawResult() {
  if (STEP !== LAST) return;
  const out = $('intakeOut');
  out.replaceChildren();
  $('save').disabled = saving || RESULT?.busy || false;
  $('recheck').disabled = saving;
  $('pv').textContent = RESULT?.preview || '「再チェック」でプレビューを表示します。';
  if (!RESULT) return;
  const rows = (list) => list.map((k) => div('check', span(k.level, CHECK_LEVEL[k.level]), k.text));
  if (RESULT.error) out.append(div('fail', RESULT.error));
  if (!RESULT.system) return out.append(...rows(RESULT.checks || []));
  const doctor = RESULT.doctor || { ok: true, checks: [] };
  const fine = doctor.checks.filter((k) => k.level === 'ok').length;
  const cmd = '/code-modernization:modernize-discover';
  out.append(
    div('pass', '保存しました　' + RESULT.files.join('、')),
    heading(doctor.ok ? '保存後の確認' : '保存後の確認　要対応の項目があります'),
    ...rows(doctor.checks.filter((k) => k.level !== 'ok')),
    fine ? small('ほかに OK が ' + fine + ' 件あります。') : null,
    div('', doctor.ok ? '次の操作　' : '直してから次へ　', el('code', null, cmd), ' ', copyBtn(cmd)),
  );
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
  drawStepper();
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
