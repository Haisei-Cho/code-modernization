// The map at the grain a person reads it: files (not every method in them) and the data they read and write.
const AGENT_NOTE = '橙色の点線・枠: agent の報告だけによる依存関係（パックの検出スクリプトでは確かめられていない）';
// f is a feature as /api/feature/<ID> sends it: with its map, its file edges and who else uses each of its files
const usersOf = (f, path) => f.fileInfo?.[path]?.users || [];
const linesOf = (f, path) => f.fileInfo?.[path]?.lines;
const kindOf = (path) => {
  const name = fileName(path),
    dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : '—';
};
// A feature's code at the grain a person reads it. Files are told apart by how widely they are used: by this feature
// only, by some features, or by many (the common code most features run). A feature that reaches many files is drawn
// as its own part, the common files it calls, and one box for the rest; a column with too many boxes puts its files
// together by folder. A box opens on a click.
const MANY = 12; // boxes in a column before its files are put together by folder
const SMALL = 30; // a feature with at most this many files is drawn file by file
const DATA_BOXES = 8; // data drawn one by one; more is one box
const BAND = { own: 'この機能だけ', few: '一部の機能と共有', common: '多くの機能が使う' };
const BANDS = ['own', 'few', 'common'];
const opened = new Set(); // boxes opened by a click: '<feature>|<folder>', '<feature>|common', '<feature>|data'
let focusNode = null;
let depsFor = null; // the feature whose file list is paged

// used by this many features or more: the common code (a quarter of all features, and at least 3)
const commonFrom = () => Math.ceil(Math.max(3, (model.features?.length || 0) / 4));
const bandOf = (n) => (n <= 1 ? 'own' : n >= commonFrom() ? 'common' : 'few');
const sumLines = (xs) => xs.reduce((n, x) => n + (x.lines || 0), 0);
const shortFolder = (path) => path.split('/').slice(-2).join('/') + '/';
const push = (m, k, v) => (m.get(k) || m.set(k, []).get(k)).push(v);

// Columns of nodes, left to right and centred, with curves between them. Positions are computed here; ids are only
// Map keys. An edge is [from, to, agent, kind].
function diagram(columns, edges) {
  // as wide as the page allows, so that a usual depth fits without scrolling; names cut short keep their full path in a title
  const screen = globalThis.innerWidth || 1440;
  const room = Math.min(screen - (screen > 900 ? 240 : 0), 1360) - 116;
  // many columns: narrower boxes and gaps, so that a deep feature still fits the card
  const gap = columns.length > 6 ? 26 : 36,
    row = 60,
    top = 30;
  const w = Math.max(120, Math.min(196, Math.floor((room + gap) / Math.max(columns.length, 1) - gap)));
  const tallest = Math.max(...columns.map((c) => c.nodes.length), 1);
  const height = tallest * row + top;
  const width = columns.length * (w + gap) - gap;
  const canvas = div('diagram');
  canvas.style.width = width + 'px';
  canvas.style.height = height + 'px';
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('width', width);
  svg.setAttribute('height', height);
  svg.setAttribute('aria-hidden', 'true');
  canvas.append(svg);
  const points = new Map();
  let reported = false;
  columns.forEach(({ title, nodes }, c) => {
    const x = c * (w + gap);
    const shift = ((tallest - nodes.length) * row) / 2;
    canvas.append(el('b', { style: 'left:' + x + 'px;top:0' }, title));
    nodes.forEach(({ id, node }, i) => {
      const y = top + shift + i * row;
      points.set(id, { x, y: y + 24 });
      node.style.left = x + 'px';
      node.style.top = y + 'px';
      node.style.width = w + 'px';
      reported ||= node.className.split(' ').includes('agent');
      canvas.append(node);
    });
  });
  for (const [from, to, agent, kind] of edges) {
    const a = points.get(from),
      b = points.get(to);
    if (!a || !b) continue;
    const on = focusNode && (from === focusNode || to === focusNode);
    const path = document.createElementNS(ns, 'path');
    const forward = b.x > a.x;
    const start = a.x + w,
      end = forward ? b.x : b.x + w;
    const bend = forward ? (start + end) / 2 : Math.max(start, end) + 34;
    path.setAttribute('d', `M${start} ${a.y} C${bend} ${a.y},${bend} ${b.y},${end} ${b.y}`);
    path.setAttribute('class', [on ? 'active' : focusNode ? 'faded' : '', agent ? 'agent' : '', kind || ''].filter(Boolean).join(' '));
    reported ||= !!agent;
    svg.append(path);
  }
  return { canvas, reported };
}

// The boxes to draw: files, folders, the common rest and the data, each in a column (steps from the entries).
function dependencyGraph(f) {
  const map = f.map;
  const files = map.files.map((x) => {
    const n = usersOf(f, x.path).length;
    return { ...x, n, band: bandOf(n), lines: linesOf(f, x.path) || 0 };
  });
  const byPath = new Map(files.map((x) => [x.path, x]));
  const dataIds = new Set(map.data.map((d) => d.id));
  const out = new Map(); // file -> [[to, agent]]
  for (const [a, b, agent] of f.fileEdges || []) if (byPath.has(a) && (byPath.has(b) || dataIds.has(b))) push(out, a, [b, agent]);
  // a feature that reaches many files: its own part, and the common files it calls (where it enters the common code)
  const big = files.length > SMALL && !opened.has(f.id + '|common');
  const shown = new Set(files.filter((x) => !big || x.layer === 0 || x.band !== 'common').map((x) => x.path));
  if (big) for (const p of [...shown]) for (const [b] of out.get(p) || []) if (byPath.has(b)) shown.add(b);
  const rest = files.filter((x) => !shown.has(x.path));
  const nodes = new Map();
  const unit = new Map(); // file path or data id -> its box
  const add = (u) => {
    nodes.set(u.id, u);
    for (const x of u.files || []) unit.set(x.path, u.id);
    for (const d of u.data || []) unit.set(d.id, u.id);
  };
  const cols = new Map();
  for (const x of files) if (shown.has(x.path)) push(cols, x.layer ?? -1, x);
  for (const [c, xs] of cols) {
    let units = xs.map((x) => ({ id: x.path, col: c, kind: 'file', files: [x] }));
    if (units.length > MANY) {
      const groups = new Map();
      for (const x of xs) push(groups, opened.has(f.id + '|' + folder(x.path)) ? x.path : 'dir:' + c + ':' + folder(x.path), x);
      units = [...groups].map(([id, fs]) =>
        fs.length === 1 ? { id: fs[0].path, col: c, kind: 'file', files: fs } : { id, col: c, kind: 'dir', folder: folder(fs[0].path), files: fs },
      );
    }
    if (units.length > MANY) {
      units.sort((a, b) => sumLines(b.files) - sumLines(a.files));
      const more = units.splice(MANY - 1);
      units.push({ id: 'more:' + c, col: c, kind: 'more', files: more.flatMap((u) => u.files) });
    }
    units.forEach(add);
  }
  const last = Math.max(0, ...cols.keys());
  if (rest.length) add({ id: 'rest', col: last + 1, kind: 'rest', files: rest });
  const dataCol = last + (rest.length ? 2 : 1);
  if (map.data.length > DATA_BOXES && !opened.has(f.id + '|data')) add({ id: 'data:', col: dataCol, kind: 'datas', data: map.data });
  else for (const d of map.data) add({ id: d.id, col: dataCol, kind: 'data', data: [d] });
  // file edges joined by box; one is the agent's only if every edge behind it is
  const edges = new Map();
  for (const [a, list] of out)
    for (const [b, agent] of list) {
      const u = unit.get(a),
        v = unit.get(b);
      if (!u || !v || u === v) continue;
      const had = edges.get(u + '>' + v);
      edges.set(u + '>' + v, [u, v, had ? had[2] && agent : agent, u === 'rest' || v === 'rest' ? 'fan' : '']);
    }
  return { files, nodes, edges: [...edges.values()], big, rest };
}

// Each column in an order that keeps the curves short: entries and the feature's own files first, then a few sweeps
// placing every box at the mean height of the boxes it is joined to (the barycenter heuristic).
function ordered(nodes, edges) {
  const keys = [...new Set([...nodes.values()].map((n) => n.col))].sort((a, b) => (a < 0) - (b < 0) || a - b);
  const rank = (n) =>
    n.kind === 'more' ? 9 : n.files?.some((x) => x.layer === 0) ? 0 : 1 + Math.min(...(n.files || [{ band: 'common' }]).map((x) => BANDS.indexOf(x.band)));
  const columns = keys.map((c) =>
    [...nodes.values()].filter((n) => n.col === c).sort((a, b) => rank(a) - rank(b) || String(a.id).localeCompare(String(b.id))),
  );
  const tallest = Math.max(...columns.map((c) => c.length), 1);
  const pos = new Map();
  const place = () => columns.forEach((col) => col.forEach((n, i) => pos.set(n.id, (tallest - col.length) / 2 + i)));
  const before = new Map(),
    after = new Map();
  for (const [u, v] of edges) {
    push(before, v, u);
    push(after, u, v);
  }
  place();
  for (let sweep = 0; sweep < 4; sweep++) {
    const near = sweep % 2 ? after : before;
    for (const col of sweep % 2 ? [...columns].reverse() : columns) {
      const keyed = col.map((n, i) => {
        const ys = (near.get(n.id) || []).map((id) => pos.get(id));
        const mean = ys.length ? ys.reduce((s, y) => s + y, 0) / ys.length : (tallest - col.length) / 2 + i;
        return [n.kind === 'more' ? Infinity : mean, i, n];
      });
      keyed.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
      col.splice(0, col.length, ...keyed.map((k) => k[2]));
      place();
    }
  }
  return keys.map((c, i) => ({ c, nodes: columns[i] }));
}

function fileNode(f, item) {
  const n = usersOf(f, item.path).length;
  return el(
    'button',
    {
      class: 'node ' + item.band + (item.layer === 0 ? ' entry' : '') + (item.agent ? ' agent' : '') + (focusNode === item.path ? ' focus' : ''),
      title:
        item.path +
        (item.parts.length ? '\n使う部分: ' + item.parts.join('、') : '') +
        (n > 1 ? '\n' + n + ' 機能が使う' : '\nこの機能だけが使う') +
        (item.agent ? '\nagent の報告だけでこの機能に含まれています' : ''),
      onclick: () => {
        focusNode = focusNode === item.path ? null : item.path;
        drawDetail(model);
      },
    },
    bold(fileName(item.path)),
    small(
      (item.layer === 0 ? '入口 · ' : '') +
        (item.parts.length ? item.parts.length + ' か所' : 'ファイル全体') +
        (linesOf(f, item.path) != null ? ' · ' + num(linesOf(f, item.path)) + ' 行' : '') +
        (n > 1 ? ' · ' + n + ' 機能' : ''),
    ),
  );
}
const openBox = (key) => () => {
  opened.add(key);
  drawDetail(model);
};
const listed = (xs) => xs.slice(0, 30).join('\n') + (xs.length > 30 ? '\nほか ' + (xs.length - 30) : '');
function boxNode(f, u) {
  if (u.kind === 'file') return fileNode(f, u.files[0]);
  if (u.kind === 'dir') {
    const band = BANDS.find((b) => u.files.some((x) => x.band === b));
    return el(
      'button',
      {
        class: 'node group ' + band + (u.files.some((x) => x.layer === 0) ? ' entry' : '') + (u.files.every((x) => x.agent) ? ' agent' : ''),
        title: u.folder + '/\n' + listed(u.files.map((x) => fileName(x.path))) + '\n押すと、このフォルダのファイルを 1 つずつ表示します',
        onclick: openBox(f.id + '|' + u.folder),
      },
      bold(shortFolder(u.folder)),
      small(u.files.length + ' ファイル · ' + num(sumLines(u.files)) + ' 行 · 開く'),
    );
  }
  if (u.kind === 'rest')
    return el(
      'button',
      { class: 'node rest', title: listed(u.files.map((x) => x.path)) + '\n押すと、フォルダごとに表示します', onclick: openBox(f.id + '|common') },
      bold('その先 ' + num(u.files.length) + ' ファイル'),
      small(num(sumLines(u.files)) + ' 行 · ' + new Set(u.files.map((x) => folder(x.path))).size + ' フォルダ · 開く'),
    );
  if (u.kind === 'more') return div('node more', small('ほか ' + num(u.files.length) + ' ファイル（下の一覧）'));
  if (u.kind === 'datas')
    return el(
      'button',
      { class: 'node data' + (u.data.every((d) => d.agent) ? ' agent' : ''), title: listed(u.data.map((d) => d.id)), onclick: openBox(f.id + '|data') },
      bold('データ ' + u.data.length + ' 件'),
      small(u.data.slice(0, 2).map((d) => d.id).join(', ') + ' … · 開く'),
    );
  const d = u.data[0];
  return el(
    'div',
    { class: 'node data' + (d.agent ? ' agent' : ''), title: d.id + (d.agent ? '\nagent の報告だけでこの機能に含まれています' : '') },
    bold(d.id),
    small({ R: '読む', W: '書く', RW: '読む・書く' }[d.mode] || d.mode),
  );
}
function columnTitle(c, nodes) {
  if (nodes.every((n) => n.kind === 'rest')) return 'その先';
  if (nodes.every((n) => n.kind === 'data' || n.kind === 'datas')) return 'データ';
  return c === 0 ? '入口' : c < 0 ? '経路不明' : c + ' 段先';
}
function modeBadge(mode, agent) {
  return span('mode ' + mode + (agent ? ' agent' : ''), mode);
}
// where the request moves on after this feature's processing, by the feature that holds each entry
function movesLine(f) {
  const by = new Map();
  for (const t of f.transitions || []) push(by, t.feature || t.name, t);
  if (!by.size) return null;
  const shown = [...by].slice(0, 12).map(([key]) => {
    const row = model.features.find((r) => r.id === key);
    return row ? link(row, row.id + ' ' + row.name) : span('mono', key);
  });
  return div(
    'moves',
    span('eyebrow', '遷移先 ' + by.size),
    ...shown.flatMap((x, i) => (i ? ['　', x] : [x])),
    by.size > 12 ? small('　ほか ' + (by.size - 12)) : null,
    small('この機能の処理のあと、リクエストが移る先です。その先の処理は、移る先の機能に含まれます。'),
  );
}
function fileRow(f, x) {
  const others = usersOf(f, x.path)
    .filter((id) => id !== f.id)
    .map((id) => model.features.find((row) => row.id === id))
    .filter(Boolean);
  return el(
    'tr',
    null,
    el('td', null, bold(fileName(x.path)), x.agent ? badge('agent', '?', 'agent のみ') : null, div('mute mono', folder(x.path))),
    el('td', { class: 'nowrap' }, span('sw ' + x.band), ' ', BAND[x.band]),
    el('td', { class: 'num' }, x.layer ?? '—'),
    el('td', { class: 'mono mute' }, x.parts.join('、') || 'ファイル全体'),
    el('td', { class: 'num' }, linesOf(f, x.path) != null ? num(linesOf(f, x.path)) : '—'),
    el(
      'td',
      null,
      others.length ? [...others.slice(0, 5).flatMap((row, i) => [i ? ' ' : '', link(row)]), others.length > 5 ? small(' ほか ' + (others.length - 5)) : null] : '—',
    ),
  );
}
function dependencyCard(f) {
  const map = f.map || { files: [], data: [] };
  if (depsFor !== f.id) {
    depsFor = f.id;
    limit.deps = PAGE_ROWS;
  }
  const moves = new Set((f.transitions || []).map((t) => t.feature || t.name)).size;
  const note = '入口から ' + num(map.files.length) + ' ファイル · データ ' + map.data.length + (moves ? ' · 遷移先 ' + moves : '');
  if (!map.files.length) return card('依存関係', note, movesLine(f), el('p', { class: 'mute' }, '入口からたどれる旧側のファイルはまだありません。'));
  const g = dependencyGraph(f);
  const drawn = diagram(
    ordered(g.nodes, g.edges).map(({ c, nodes }) => ({ title: columnTitle(c, nodes), nodes: nodes.map((u) => ({ id: u.id, node: boxNode(f, u) })) })),
    g.edges,
  );
  const of = (b) => g.files.filter((x) => x.band === b);
  const mine = [...opened].filter((k) => k.startsWith(f.id + '|'));
  const rows = [...g.files].sort(
    (a, b) =>
      (b.layer === 0) - (a.layer === 0) || BANDS.indexOf(a.band) - BANDS.indexOf(b.band) || (a.layer ?? 99) - (b.layer ?? 99) || a.path.localeCompare(b.path),
  );
  return card(
    '依存関係',
    note,
    div(
      'bands',
      BANDS.map((b) =>
        div(
          'band ' + b,
          small(BAND[b] + (b === 'common' ? '（' + commonFrom() + ' 機能以上）' : b === 'few' ? '（2〜' + (commonFrom() - 1) + ' 機能）' : '')),
          bold(num(of(b).length) + ' ファイル'),
          small(num(sumLines(of(b))) + ' 行'),
        ),
      ),
    ),
    movesLine(f),
    div('diagramWrap', drawn.canvas),
    div(
      'legend',
      span('', span('sw entry'), '入口'),
      BANDS.map((b) => span('', span('sw ' + b), BAND[b])),
      span('', span('sw data'), 'データ'),
      span('', span('sw group'), 'まとめた箱（押すと開く）'),
      mine.length
        ? el(
            'button',
            {
              class: 'reset',
              onclick: () => {
                for (const k of mine) opened.delete(k);
                drawDetail(model);
              },
            },
            '開いた箱をまとめ直す',
          )
        : null,
    ),
    el(
      'p',
      { class: 'depNote' },
      g.big
        ? 'この機能だけ・一部の機能と共有するファイルと、そこから直接使う「' + BAND.common + '」ファイルまでを描き、その先の ' + num(g.rest.length) + ' ファイルは 1 つの箱にまとめています。ファイルを押すと、そのつながりを強調します。'
        : 'ファイルを押すと、そのつながりを強調します。',
    ),
    drawn.reported ? div('agentNote', AGENT_NOTE) : null,
    el(
      'details',
      { class: 'group' },
      el('summary', null, 'ファイルの一覧', span('count', map.files.length)),
      div(
        'tableWrap flat',
        el(
          'table',
          null,
          el('thead', null, el('tr', null, ['ファイル', '使う範囲', '段', '使う部分', '行数', 'ほかに使う機能'].map((t) => el('th', null, t)))),
          el('tbody', null, rows.slice(0, limit.deps).map((x) => fileRow(f, x))),
        ),
      ),
      pager('deps', rows.length, drawDetail),
    ),
  );
}

// ---- shared files: what many features lean on --------------------------------------------------------------------
let filesBody;
function drawFiles(m) {
  if (built !== 'map') {
    built = 'map';
    const search = el('input', {
      type: 'search',
      placeholder: 'ファイル名・フォルダで絞り込み',
      'aria-label': 'ファイルを絞り込む',
      oninput: () => {
        ui.files = search.value;
        limit.files = PAGE_ROWS;
        fillFiles(model);
      },
    });
    search.value = ui.files;
    const common = el('input', {
      type: 'checkbox',
      onchange: () => {
        ui.common = common.checked;
        limit.files = PAGE_ROWS;
        fillFiles(model);
      },
    });
    common.checked = ui.common;
    filesBody = div('stack');
    put($('view'),
      pageHead(
        '共有ファイル',
        '複数の機能が使う旧側のファイルです。ここを変える機能は、使っているほかの機能の比較もやり直します。共通部品を切り出す順序を考えるときに使います。',
      ),
      div('toolbar', search, el('label', { class: 'toggle' }, common, '全機能が使うファイルを隠す')),
      filesBody,
    );
  }
  fillFiles(m);
}
function userBar(ids, max) {
  const byId = new Map(model.features.map((f) => [f.id, f]));
  const counts = STAGES.map((s) => [s, ids.filter((id) => byId.get(id)?.stage === s).length]);
  return span(
    'mini',
    el(
      'span',
      { class: 'bar small', style: 'width:' + Math.max(8, Math.round((ids.length / max) * 120)) + 'px', title: counts.filter(([, n]) => n).map(([s, n]) => LABEL[s] + ' ' + n).join('、') },
      counts.filter(([, n]) => n).map(([s, n]) => el('span', { class: 's-' + s, style: 'flex:' + n + ' 1 0' })),
    ),
    bold(ids.length),
  );
}
function fillFiles(m) {
  const mp = part('/api/map');
  if (!mp || mp.error) {
    put(filesBody, mp ? unread('共有ファイル', mp) : loading('共有ファイル'));
    return;
  }
  const total = m.features.length;
  const q = ui.files.trim().toLowerCase();
  const shared = Object.entries(mp.files);
  const everywhere = shared.filter(([, x]) => total > 1 && x.users.length === total).length;
  const rows = shared
    .filter(([p, x]) => (!ui.common || x.users.length < total) && (!q || p.toLowerCase().includes(q)))
    .sort((a, b) => b[1].users.length - a[1].users.length || a[0].localeCompare(b[0]));
  const max = Math.max(1, ...shared.map(([, x]) => x.users.length));
  const byId = new Map(m.features.map((f) => [f.id, f]));
  const a = m.assessment;
  put(filesBody,
    div(
      'stats',
      div('stat', small('入口からたどれる旧側のファイル'), bold(num(mp.fileCount))),
      div('stat', small('複数の機能が使う'), bold(num(shared.length))),
      div('stat', small('すべての機能が使う'), bold(num(everywhere))),
    ),
    mp.fileCount
      ? div(
          'tableWrap',
          el(
            'table',
            null,
            el('thead', null, el('tr', null, ['ファイル', '種類', '行数', '使う機能（段階の内訳）', '機能'].map((t) => el('th', null, t)))),
            el(
              'tbody',
              null,
              rows.length
                ? rows.slice(0, limit.files).map(([p, x]) =>
                    el(
                      'tr',
                      null,
                      el('td', null, bold(fileName(p)), div('mute mono', folder(p))),
                      el('td', { class: 'mono mute' }, kindOf(p)),
                      el('td', { class: 'num' }, x.lines != null ? num(x.lines) : '—'),
                      el('td', null, userBar(x.users, max)),
                      el(
                        'td',
                        { class: 'ids' },
                        x.users.slice(0, 12).flatMap((id, i) => [i ? ' ' : '', byId.get(id) ? link(byId.get(id)) : id]),
                        x.users.length > 12 ? small('　ほか ' + (x.users.length - 12)) : null,
                      ),
                    ),
                  )
                : el('tr', null, el('td', { colspan: 5, class: 'mute' }, '条件に合う共有ファイルはありません。')),
            ),
          ),
        )
      : card('まだありません', null, el('p', { class: 'mute' }, '機能一覧を確定すると、機能が使うファイルが表示されます。')),
    mp.fileCount ? pager('files', rows.length, fillFiles) : null,
    div('legend', STAGES.map((s) => span('', span('sw s-' + s), LABEL[s]))),
    a
      ? card(
          '旧システムの概要',
          '`cm assess` の結果',
          a.components.map((k) =>
            div('note', bold(k.id), '　', num(k.files) + ' ファイル / ' + num(k.lines) + ' 行　', small(k.languages.map((l) => l.ext + ' ' + num(l.lines)).join('、'))),
          ),
          div('note', '入口 ' + a.entries + '　モジュール ' + a.modules + '　依存関係 ' + a.edges + '　業務ルール ' + a.rules),
        )
      : null,
  );
}

// ---- data: which feature reads and writes what (CRUD) -------------------------------------------------------------
let dataBody;
function drawData(m) {
  if (built !== 'data') {
    built = 'data';
    const search = el('input', {
      type: 'search',
      placeholder: '機能・テーブルで絞り込み',
      'aria-label': '機能とデータを絞り込む',
      oninput: () => {
        ui.data = search.value;
        limit.data = PAGE_ROWS;
        fillData(model);
      },
    });
    search.value = ui.data;
    const writes = el('input', {
      type: 'checkbox',
      onchange: () => {
        ui.writes = writes.checked;
        limit.data = PAGE_ROWS;
        fillData(model);
      },
    });
    writes.checked = ui.writes;
    dataBody = div('stack');
    put($('view'),
      pageHead(
        'データ',
        '機能ごとに、読み書きするテーブルや外部リソース（CRUD）。書き込む機能は、比較でデータの変化（commands.observe）も確かめます。',
      ),
      div('toolbar', search, el('label', { class: 'toggle' }, writes, '書き込む機能だけ')),
      dataBody,
    );
  }
  fillData(m);
}
function fillData(m) {
  const mp = part('/api/map');
  if (!mp || mp.error) {
    put(dataBody, mp ? unread('データ', mp) : loading('データ'));
    return;
  }
  const dataOf = (f) => mp.data[f.id] || [];
  const q = ui.data.trim().toLowerCase();
  const use = new Map();
  for (const f of m.features)
    for (const r of dataOf(f)) {
      const u = use.get(r.id) || { read: 0, write: 0 };
      if (r.mode.includes('R')) u.read++;
      if (r.mode.includes('W')) u.write++;
      use.set(r.id, u);
    }
  let resources = [...use.keys()].sort((a, b) => use.get(b).read + use.get(b).write - use.get(a).read - use.get(a).write || a.localeCompare(b));
  const matchRes = q && resources.some((r) => r.toLowerCase().includes(q));
  if (matchRes) resources = resources.filter((r) => r.toLowerCase().includes(q));
  const rows = m.features.filter((f) => {
    const data = dataOf(f);
    if (ui.writes && !data.some((r) => r.mode.includes('W'))) return false;
    if (!q) return true;
    if (matchRes) return data.some((r) => resources.includes(r.id));
    return [f.id, f.name].some((t) => t.toLowerCase().includes(q));
  });
  if (!use.size) {
    put(dataBody, card('まだありません', null, el('p', { class: 'mute' }, 'データの読み書きは、まだどの機能からも見つかっていません。')));
    return;
  }
  const agentSeen = m.features.some((f) => dataOf(f).some((r) => r.agent));
  put(dataBody,
    div(
      'stats',
      div('stat', small('テーブル・外部リソース'), bold(num(use.size))),
      div('stat', small('書き込む機能'), bold(num(m.features.filter((f) => dataOf(f).some((r) => r.mode.includes('W'))).length))),
      div('stat', small('データに触れない機能'), bold(num(m.features.filter((f) => !dataOf(f).length).length))),
    ),
    div(
      'tableWrap crudWrap',
      el(
        'table',
        { class: 'crud' },
        el(
          'thead',
          null,
          el(
            'tr',
            null,
            el('th', { class: 'corner' }, '機能 ＼ データ'),
            resources.map((r) => el('th', { class: 'res', title: r + '\n読む ' + use.get(r).read + ' 機能 · 書く ' + use.get(r).write + ' 機能' }, span('', r))),
          ),
        ),
        el(
          'tbody',
          null,
          rows.slice(0, limit.data).map((f) => {
            const modes = new Map(dataOf(f).map((r) => [r.id, r]));
            return el(
              'tr',
              null,
              el('th', { class: 'who' }, span('mono', link(f)), ' ', f.name),
              resources.map((r) => el('td', { class: 'cell' }, modes.has(r) ? modeBadge(modes.get(r).mode, modes.get(r).agent) : null)),
            );
          }),
        ),
      ),
    ),
    pager('data', rows.length, fillData),
    div(
      'legend',
      span('', modeBadge('R'), '読む'),
      span('', modeBadge('W'), '書く'),
      span('', modeBadge('RW'), '読む・書く'),
      agentSeen ? span('agentNote', AGENT_NOTE) : null,
    ),
  );
}
