// The map at the grain a person reads it: files (not every method in them) and the data they read and write.
const AGENT_NOTE = '橙色の点線・枠: agent の報告だけによる依存関係（パックの検出スクリプトでは確かめられていない）';
const usersOf = (path) => model.files?.[path]?.users || [];
const linesOf = (path) => model.files?.[path]?.lines;
const kindOf = (path) => {
  const name = fileName(path),
    dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : '—';
};
const COLUMN = 14; // nodes drawn per column; the rest are in the list below the diagram
let focusNode = null;

// The feature's module edges joined into file edges. A file edge is the agent's only if every edge behind it is.
function fileEdges(f) {
  const mods = new Set(f.modules || []),
    pairs = new Map();
  for (const e of model.edges || []) {
    if (!mods.has(e.from)) continue;
    const a = e.from.split('#')[0],
      b = ['read', 'write'].includes(e.kind) ? e.to : e.to.split('#')[0];
    if (a === b) continue;
    const key = a + '\n' + b;
    pairs.set(key, (pairs.has(key) ? pairs.get(key) : true) && !!e.agent);
  }
  return [...pairs].map(([key, agent]) => [...key.split('\n'), agent]);
}

// Columns of nodes, left to right, with curves between them. Positions are computed here; ids are only Map keys.
function diagram(columns, edges) {
  // as wide as the page allows, so that a usual depth fits without scrolling; names cut short keep their full path in a title
  const screen = globalThis.innerWidth || 1440;
  const room = Math.min(screen - (screen > 900 ? 240 : 0), 1360) - 116;
  const gap = 36,
    row = 60,
    top = 30;
  const w = Math.max(140, Math.min(196, Math.floor((room + gap) / Math.max(columns.length, 1) - gap)));
  const height = Math.max(...columns.map((c) => c.nodes.length), 1) * row + top;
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
    canvas.append(el('b', { style: 'left:' + x + 'px;top:0' }, title));
    nodes.forEach(({ id, node }, i) => {
      const y = top + i * row;
      points.set(id, { x, y: y + 24 });
      node.style.left = x + 'px';
      node.style.top = y + 'px';
      node.style.width = w + 'px';
      reported ||= node.className.split(' ').includes('agent');
      canvas.append(node);
    });
  });
  for (const [from, to, agent] of edges) {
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
    path.setAttribute('class', (on ? 'active' : focusNode ? 'faded' : '') + (agent ? ' agent' : ''));
    reported ||= !!agent;
    svg.append(path);
  }
  return { canvas, reported };
}

function fileNode(f, item, agentFiles) {
  const n = usersOf(item.path).length;
  const agent = agentFiles.has(item.path);
  return {
    id: item.path,
    node: el(
      'button',
      {
        class:
          'node' +
          (item.layer === 0 ? ' entry' : '') +
          (n > 1 ? ' shared' : '') +
          (agent ? ' agent' : '') +
          (focusNode === item.path ? ' focus' : ''),
        title:
          item.path +
          (item.parts.length ? '\n使う部分: ' + item.parts.join('、') : '') +
          (n > 1 ? '\n' + n + ' 機能が使う: ' + usersOf(item.path).join(' ') : '') +
          (agent ? '\nagent の報告だけでこの機能に含まれています' : ''),
        onclick: () => {
          focusNode = focusNode === item.path ? null : item.path;
          drawDetail(model);
        },
      },
      bold(fileName(item.path)),
      small(
        (item.parts.length ? item.parts.length + ' か所' : 'ファイル全体') +
          (linesOf(item.path) != null ? ' · ' + num(linesOf(item.path)) + ' 行' : '') +
          (n > 1 ? ' · ' + n + ' 機能' : ''),
      ),
    ),
  };
}
function modeBadge(mode, agent) {
  return span('mode ' + mode + (agent ? ' agent' : ''), mode);
}
function dependencyCard(f) {
  const map = f.map || { files: [], data: [] };
  const agentFiles = new Set(map.files.filter((x) => x.agent).map((x) => x.path));
  const shared = map.files.filter((x) => usersOf(x.path).length > 1).length;
  const layers = new Map();
  for (const item of map.files) {
    const key = item.layer ?? -1;
    if (!layers.has(key)) layers.set(key, []);
    layers.get(key).push(item);
  }
  const order = [...layers.keys()].sort((a, b) => (a < 0) - (b < 0) || a - b);
  const columns = order.map((k) => ({
    title: k === 0 ? '入口' : k < 0 ? '経路不明' : k + ' 段先',
    nodes: layers
      .get(k)
      .slice(0, COLUMN)
      .map((item) => fileNode(f, item, agentFiles))
      .concat(layers.get(k).length > COLUMN ? [{ id: 'more' + k, node: div('node more', small('ほか ' + (layers.get(k).length - COLUMN) + ' ファイル（下の一覧）')) }] : []),
  }));
  if (map.data.length)
    columns.push({
      title: 'データ',
      nodes: map.data.map((r) => ({
        id: r.id,
        node: el(
          'div',
          { class: 'node data' + (r.agent ? ' agent' : ''), title: r.id + (r.agent ? '\nagent の報告だけでこの機能に含まれています' : '') },
          bold(r.id),
          small({ R: '読む', W: '書く', RW: '読む・書く' }[r.mode] || r.mode),
        ),
      })),
    });
  const drawn = map.files.length ? diagram(columns, fileEdges(f)) : null;
  const others = (path) =>
    usersOf(path)
      .filter((id) => id !== f.id)
      .map((id) => model.features.find((row) => row.id === id))
      .filter(Boolean);
  return card(
    '依存関係',
    '入口から ' + map.files.length + ' ファイル · 共有 ' + shared + ' · データ ' + map.data.length,
    drawn
      ? [
          div('diagramWrap', drawn.canvas),
          div(
            'legend',
            span('', span('sw entry'), '入口'),
            span('', span('sw shared'), 'ほかの機能も使うファイル'),
            span('', span('sw data'), 'データ'),
            small('ファイルを押すと、そのつながりだけを強調します'),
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
                el('thead', null, el('tr', null, ['ファイル', '段', '使う部分', '行数', 'ほかに使う機能'].map((t) => el('th', null, t)))),
                el(
                  'tbody',
                  null,
                  map.files.map((x) =>
                    el(
                      'tr',
                      null,
                      el(
                        'td',
                        null,
                        bold(fileName(x.path)),
                        agentFiles.has(x.path) ? badge('agent', '?', 'agent のみ') : null,
                        div('mute mono', folder(x.path)),
                      ),
                      el('td', { class: 'num' }, x.layer ?? '—'),
                      el('td', { class: 'mono mute' }, x.parts.join('、') || 'ファイル全体'),
                      el('td', { class: 'num' }, linesOf(x.path) != null ? num(linesOf(x.path)) : '—'),
                      el('td', null, others(x.path).length ? others(x.path).flatMap((row, i) => [i ? ' ' : '', link(row)]) : '—'),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ]
      : el('p', { class: 'mute' }, '入口からたどれる旧側のファイルはまだありません。'),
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
        fillFiles(model);
      },
    });
    search.value = ui.files;
    const common = el('input', {
      type: 'checkbox',
      onchange: () => {
        ui.common = common.checked;
        fillFiles(model);
      },
    });
    common.checked = ui.common;
    filesBody = div('stack');
    $('view').replaceChildren(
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
  const all = Object.entries(m.files || {});
  const total = m.features.length;
  const q = ui.files.trim().toLowerCase();
  const shared = all.filter(([, x]) => x.users.length > 1);
  const everywhere = shared.filter(([, x]) => total > 1 && x.users.length === total).length;
  const rows = shared
    .filter(([p, x]) => (!ui.common || x.users.length < total) && (!q || p.toLowerCase().includes(q)))
    .sort((a, b) => b[1].users.length - a[1].users.length || a[0].localeCompare(b[0]));
  const max = Math.max(1, ...shared.map(([, x]) => x.users.length));
  const byId = new Map(m.features.map((f) => [f.id, f]));
  const a = m.assessment;
  filesBody.replaceChildren(
    div(
      'stats',
      div('stat', small('入口からたどれる旧側のファイル'), bold(num(all.length))),
      div('stat', small('複数の機能が使う'), bold(num(shared.length))),
      div('stat', small('すべての機能が使う'), bold(num(everywhere))),
    ),
    all.length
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
                ? rows.map(([p, x]) =>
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
        fillData(model);
      },
    });
    search.value = ui.data;
    const writes = el('input', {
      type: 'checkbox',
      onchange: () => {
        ui.writes = writes.checked;
        fillData(model);
      },
    });
    writes.checked = ui.writes;
    dataBody = div('stack');
    $('view').replaceChildren(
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
  const q = ui.data.trim().toLowerCase();
  const use = new Map();
  for (const f of m.features)
    for (const r of f.map?.data || []) {
      const u = use.get(r.id) || { read: 0, write: 0 };
      if (r.mode.includes('R')) u.read++;
      if (r.mode.includes('W')) u.write++;
      use.set(r.id, u);
    }
  let resources = [...use.keys()].sort((a, b) => use.get(b).read + use.get(b).write - use.get(a).read - use.get(a).write || a.localeCompare(b));
  const matchRes = q && resources.some((r) => r.toLowerCase().includes(q));
  if (matchRes) resources = resources.filter((r) => r.toLowerCase().includes(q));
  const rows = m.features.filter((f) => {
    const data = f.map?.data || [];
    if (ui.writes && !data.some((r) => r.mode.includes('W'))) return false;
    if (!q) return true;
    if (matchRes) return data.some((r) => resources.includes(r.id));
    return [f.id, f.name].some((t) => t.toLowerCase().includes(q));
  });
  if (!use.size) {
    dataBody.replaceChildren(card('まだありません', null, el('p', { class: 'mute' }, 'データの読み書きは、まだどの機能からも見つかっていません。')));
    return;
  }
  const agentSeen = m.features.some((f) => (f.map?.data || []).some((r) => r.agent));
  dataBody.replaceChildren(
    div(
      'stats',
      div('stat', small('テーブル・外部リソース'), bold(num(use.size))),
      div('stat', small('書き込む機能'), bold(num(m.features.filter((f) => (f.map?.data || []).some((r) => r.mode.includes('W'))).length))),
      div('stat', small('データに触れない機能'), bold(num(m.features.filter((f) => !(f.map?.data || []).length).length))),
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
          rows.map((f) => {
            const modes = new Map((f.map?.data || []).map((r) => [r.id, r]));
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
    div(
      'legend',
      span('', modeBadge('R'), '読む'),
      span('', modeBadge('W'), '書く'),
      span('', modeBadge('RW'), '読む・書く'),
      agentSeen ? span('agentNote', AGENT_NOTE) : null,
    ),
  );
}
