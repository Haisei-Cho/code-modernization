const moduleName = (path) => (path.includes('#') ? path.slice(path.indexOf('#') + 1) : path.split('/').pop());
const lines = (path) => (model.modules[path].lines == null ? '行数不明' : num(model.modules[path].lines) + ' 行');
const isShared = (path) => model.modules[path].users.length > 1;
const own = (f) => (f.modules || []).filter((p) => !isShared(p));
const selected = () => model.features.find((f) => f.id === selection);
const recent = () => (pausedEvents || model.events).slice(0, 5);

// cm logs completed commands, not reads or writes by an editor.
function highlight(node, f) {
  if (pausedEvents) return node;
  const event = recent().find((e) => e.id === f.id);
  const age = event && Date.now() - Date.parse(event.time);
  if (event && age >= 0 && age < 8000) {
    node.className += event.cmd === 'migrate' && event.code === 0 ? ' registered' : ' recent';
    node.style.animationDelay = -age + 'ms';
  }
  return node;
}

function pick(f) {
  selection = selection === f.id ? null : f.id;
  if (page === 'map') drawRelations();
  else drawTiles();
  const root = page === 'map' ? 'graph' : 'tiles';
  $(root).querySelectorAll?.('button')[model.features.indexOf(f)]?.focus({ preventScroll: true });
}
function featureButton(f, cls, ...content) {
  return highlight(
    el(
      'button',
      {
        class: 'feature ' + cls,
        'aria-pressed': String(selection === f.id),
        title: f.id + ' ' + f.name + '　' + f.detail,
        onclick: () => pick(f),
      },
      ...content,
    ),
    f,
  );
}
function tone(f) {
  if (f.stage === 'decide') return 'decide';
  if (f.stage === 'baseline') return 'todo';
  if (f.proof?.verdict === 'PROVEN') return 'proven';
  if (f.proof?.verdict === 'PARTLY PROVEN') return 'partly';
  if (f.proof?.verdict === 'NOT PROVEN') return 'failed';
  return 'working';
}
function statusText(f) {
  if (f.stage === 'decide') return 'G3 差異 ' + (f.detail_ext.differenceCount ?? '—') + ' 件';
  return f.proof?.verdict || LABEL[f.stage];
}

function selectionBox(paths) {
  const f = selected();
  if (!f)
    return div(
      'panel',
      bold('機能を選んでください'),
      div('mute', '機能を押すと、その機能が使うモジュールを明るく表示します。'),
    );
  const shared = paths.filter((p) => model.modules[p].users.includes(f.id));
  const peers = new Set(shared.flatMap((p) => model.modules[p].users));
  peers.delete(f.id);
  return div(
    'panel',
    bold(f.id + '　' + f.name),
    div('mute', 'もう一度押すと選択を外します'),
    page === 'map' ? div('', small('共有モジュール'), div('', shared.map(moduleName).join('、') || 'なし')) : null,
    div(
      'impact',
      peers.size
        ? '同じモジュールを使う機能　' +
            [...peers].join('、') +
            '。共通の実装ファイルを変更した場合は再比較が必要です。'
        : '表示中の共有モジュールを通じた影響はありません。',
    ),
    link(f, '機能の詳細を開く →'),
  );
}
function sessionBox() {
  const feed = recent();
  return div(
    'panel',
    div(
      'heading',
      bold('セッション　', small(pausedEvents ? '一時停止中' : '最近の操作')),
      el(
        'button',
        {
          onclick: () => {
            pausedEvents = pausedEvents ? null : model.events;
            if (page === 'map') drawRelations();
            else drawTiles();
          },
        },
        pausedEvents ? '再開' : '一時停止',
      ),
    ),
    feed.length
      ? feed.map((e) =>
          el(
            'div',
            { class: 'event', title: eventNote(e) },
            span(e.code ? 'fail' : e.cmd === 'migrate' ? 'warn' : 'info', '●'),
            div('', small(time(e.time) + '　' + eventText(e)), div('', eventNote(e))),
          ),
        )
      : small('操作履歴はまだありません。'),
  );
}
function tile(path, f) {
  const m = model.modules[path];
  const shared = !f;
  const users = shared ? model.features.filter((row) => m.users.includes(row.id)) : [];
  const done = users.filter((row) => row.stage === 'done').length;
  const progress = users.every((row) => tone(row) === 'proven')
    ? 'proven'
    : users.some((row) => row.stage !== 'baseline')
      ? 'working'
      : 'todo';
  const cls = shared ? 'shared ' + progress + (selection && !m.users.includes(selection) ? ' dim' : '') : tone(f);
  return el(
    'div',
    {
      class: 'tile ' + cls,
      style: 'flex-grow:' + Math.max(1, m.lines || 1),
      title: path + ' · ' + lines(path) + (shared ? '　' + m.users.join(' ') : ''),
    },
    bold(moduleName(path) + (shared ? ' ×' + m.users.length : '')),
    small(shared ? '検収 ' + done + '/' + m.users.length + ' · ' + lines(path) : lines(path) + ' · ' + path),
    shared ? small(m.users.join(' ')) : null,
  );
}
function drawTiles() {
  $('session').className = model.features.length < 5 ? 'compact' : '';
  const paths = Object.keys(model.modules || {}),
    shared = paths.filter(isShared);
  const files = new Map(paths.map((p) => [p.split('#')[0], model.modules[p].lines]));
  const total = [...files.values()].reduce((n, v) => n + (v || 0), 0);
  const unknown = [...files.values()].filter((n) => n == null).length;
  $('size').textContent =
    `旧側 ${paths.length} モジュール · ${num(total)} 行（ファイル単位${unknown ? '、未計測 ' + unknown + ' 件' : ''}）`;
  const rows = model.features.map((f) => {
    const n = f.detail_ext.files?.length;
    const mods = own(f);
    return div(
      'tileRow' + (selection && selection !== f.id ? ' dim' : ''),
      featureButton(f, '', span('mono', f.id), '　', bold(f.name), div('state ' + tone(f), statusText(f))),
      div(
        'tileList',
        mods.length ? mods.map((p) => tile(p, f)) : div('empty', '専用モジュールなし'),
        div('target', small('新側'), div('mono', n ? n + ' ファイル' : '—')),
      ),
    );
  });
  $('tiles').replaceChildren(
    ...(rows.length
      ? [
          ...rows,
          div(
            'tileRow last',
            div('', bold('共有モジュール'), div('mute', '複数の機能から利用')),
            div('tileList', shared.length ? shared.map((p) => tile(p)) : small('なし')),
          ),
          div(
            'legend',
            [
              ['todo', '未着手'],
              ['working', '③〜⑤ 作業中'],
              ['decide', 'G3 判断待ち'],
              ['partly', 'PARTLY'],
              ['proven', 'PROVEN'],
              ['failed', 'NOT PROVEN'],
            ].map(([cls, text]) => span('', span('swatch ' + cls), text)),
            span('info', '青い枠 = 最近の操作'),
            span('warn', '黄色い枠 = 実装の登録'),
          ),
        ]
      : [small('機能一覧を確定するとコードマップが表示されます。')]),
  );
  $('session').replaceChildren(sessionBox(), selectionBox(shared));
}

// Use the same layout for the global graph and a feature's entry-to-resource graph.
// Edges use model identifiers only as Map keys; all geometry is calculated here.
function diagram(columns, edges) {
  const width = columns.at(-1).x + columns.at(-1).w;
  const height = Math.max(120, ...columns.map((c) => c.nodes.length * 86));
  const canvas = div('diagram');
  canvas.style.width = width + 'px';
  canvas.style.height = height + 34 + 'px';
  const points = new Map();
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('width', width);
  svg.setAttribute('height', height + 34);
  svg.setAttribute('aria-hidden', 'true');
  canvas.append(svg);
  let reported = false; // anything here that only an agent reported: then the legend says what the marking means
  for (const { title, nodes, x, w } of columns) {
    canvas.append(el('b', { style: 'left:' + x + 'px' }, title));
    if (!nodes.length) canvas.append(el('small', { style: 'left:' + x + 'px;top:52px' }, 'なし'));
    nodes.forEach(({ id, node }, i) => {
      const y = 32 + (height * (i + 0.5)) / nodes.length;
      points.set(id, { x, y, w });
      node.style.left = x + 'px';
      node.style.top = y + 'px';
      node.style.width = w + 'px';
      reported ||= node.className.split(' ').includes('agent');
      canvas.append(node);
    });
  }
  for (const [from, to, on, agent] of edges.sort((a, b) => Number(a[2]) - Number(b[2]))) {
    const a = points.get(from),
      b = points.get(to);
    if (!a || !b || a === b) continue;
    const path = document.createElementNS(ns, 'path');
    const start = a.x + (b.x >= a.x ? a.w : 0),
      end = b.x + (b.x > a.x ? 0 : b.w);
    const mid = a.x === b.x ? start + 38 : (start + end) / 2;
    path.setAttribute('d', `M${start} ${a.y} C${mid} ${a.y},${mid} ${b.y},${end} ${b.y}`);
    path.setAttribute('class', (on ? 'active' : selection && page === 'map' ? 'faded' : '') + (agent ? ' agent' : ''));
    reported ||= !!agent;
    svg.append(path);
  }
  if (reported) {
    canvas.style.height = height + 58 + 'px';
    canvas.append(el('small', { class: 'legend', style: 'left:0;top:' + (height + 38) + 'px' }, AGENT_NOTE));
  }
  return canvas;
}
const AGENT_NOTE = '橙色の点線・枠: agent の報告だけによる依存関係（パックの検出スクリプトでは確かめられていない）';
function moduleNode(p, active = false, dim = false, agent = false) {
  const m = model.modules[p];
  return {
    id: p,
    node: el(
      'div',
      {
        class: 'node ' + (isShared(p) ? 'pill ' : '') + (active ? 'active' : dim ? 'dim' : '') + (agent ? ' agent' : ''),
        title: p + ' · ' + lines(p) + (agent ? ' · agent の報告だけでこの機能に含まれています' : ''),
      },
      bold(moduleName(p) + (isShared(p) ? '　×' + m.users.length : '')),
      small(lines(p) + ' · ' + p),
    ),
  };
}
function resourceNodes(paths, active, agent) {
  return [...new Set(paths)].map((p) => ({
    id: p,
    node: el(
      'div',
      {
        title: p + (agent?.has(p) ? ' · agent の報告だけでこの機能に含まれています' : ''),
        class: 'node data mono ' + (active?.has(p) ? 'active' : active ? 'dim' : '') + (agent?.has(p) ? ' agent' : ''),
      },
      p,
    ),
  }));
}
function drawRelations() {
  const fs = model.features,
    modules = model.modules || {};
  const shared = Object.keys(modules).filter(
    (p) => isShared(p) && (!$('common').checked || modules[p].users.length < fs.length),
  );
  const related = shared.filter((p) => modules[p].users.includes(selection));
  const peers = new Set(related.flatMap((p) => modules[p].users));
  const edges = [],
    resources = [],
    active = new Set();
  for (const p of shared) {
    for (const id of modules[p].users) edges.push(['feature:' + id, p, id === selection]);
  }
  for (const e of model.edges || []) {
    if (!['read', 'write'].includes(e.kind)) continue;
    const m = modules[e.from];
    if (isShared(e.from) && !shared.includes(e.from)) continue;
    const on = m.users.includes(selection);
    if (on) active.add(e.to);
    resources.push(e.to);
    edges.push([isShared(e.from) ? e.from : 'feature:' + m.users[0], e.to, on, !!e.agent]);
  }
  const nodes = fs.map((f) => ({
    id: 'feature:' + f.id,
    node: featureButton(
      f,
      selection && selection !== f.id && !peers.has(f.id) ? 'dim' : '',
      div('', span('mono', f.id), '　', bold(f.name), '　', span('state ' + tone(f), statusText(f))),
      small(own(f).map(moduleName).join('、') || '専用モジュールなし'),
    ),
  }));
  $('graph').replaceChildren(
    fs.length
      ? diagram(
          [
            { title: '機能（専用モジュールを含む）', x: 0, w: 320, nodes },
            {
              title: '共有モジュール',
              x: 460,
              w: 230,
              nodes: shared.map((p) => moduleNode(p, related.includes(p), !!selection)),
            },
            { title: 'データ・外部', x: 800, w: 190, nodes: resourceNodes(resources, selection ? active : null) },
          ],
          edges,
        )
      : small('機能一覧を確定すると関連マップが表示されます。'),
  );
  $('mapInfo').replaceChildren(selectionBox(shared), sessionBox());
}
function featureDiagram(f) {
  const entries = f.entries || [],
    paths = f.modules || [];
  const edges = entries.map((e, i) => ['entry:' + i, e.module, false]);
  const resources = [],
    agentModules = new Set(f.agentOnly?.modules || []),
    agentResources = new Set(f.agentOnly?.resources || []);
  for (const e of model.edges || []) {
    if (!paths.includes(e.from)) continue;
    edges.push([e.from, e.to, false, !!e.agent]);
    if (['read', 'write'].includes(e.kind)) resources.push(e.to);
  }
  return diagram(
    [
      {
        title: '入口',
        x: 0,
        w: 180,
        nodes: entries.map((e, i) => ({
          id: 'entry:' + i,
          node: el('div', { class: 'node mono', title: e.name }, e.name),
        })),
      },
      { title: f.id + ' 専用のモジュール', x: 228, w: 200, nodes: own(f).map((p) => moduleNode(p, false, false, agentModules.has(p))) },
      {
        title: '共有モジュール',
        x: 524,
        w: 210,
        nodes: paths.filter(isShared).map((p) => moduleNode(p, false, false, agentModules.has(p))),
      },
      { title: 'データ', x: 830, w: 180, nodes: resourceNodes(resources, null, agentResources) },
    ],
    edges,
  );
}
