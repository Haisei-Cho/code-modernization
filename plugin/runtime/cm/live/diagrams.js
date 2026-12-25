// ---- diagrams: laid out by ELK (layered, orthogonal edges; served at /vendor/elk.js) and drawn as our own SVG, so
// that text stays crisp, the page's CSS styles them, and a person can zoom, pan and focus. Without the library (an
// old browser, the tests) a diagram is a plain list of what it would draw: never an error.
const DG = (() => {
  const NS = 'http://www.w3.org/2000/svg';
  const READABLE = 0.8; // a diagram is never drawn smaller than this: past it, it scrolls
  const MAX_TEXT = 210;
  const MANY_EXITS = 6; // features of the same 業務 to go to before they are one box with a list under the diagram
  // in a file of `cm report --features`, to be read and printed: a diagram has its full height
  const inReport = () => document.documentElement?.dataset?.report != null;
  const isWrite = (letters) => /[CUDXW]/.test(letters || '');
  let elk = null;
  const layouter = () => (elk ??= globalThis.ELK ? new globalThis.ELK() : null);

  function sv(tag, attrs, ...kids) {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) n.setAttribute(k, v);
    n.append(...kids.flat().filter((x) => x != null));
    return n;
  }
  let pen = null;
  function width(text, size = 12, weight = 400) {
    pen ??= document.createElement('canvas')?.getContext?.('2d') || false;
    if (!pen) return [...String(text)].reduce((w, c) => w + (c.charCodeAt(0) > 0x2e80 ? size : size * 0.58), 0);
    pen.font = `${weight} ${size}px system-ui,"Segoe UI","Yu Gothic UI",Meiryo,sans-serif`;
    return pen.measureText(text).width;
  }
  function clip(text, px, size = 12, weight = 400) {
    text = String(text ?? '');
    if (width(text, size, weight) <= px) return text;
    let lo = 0, hi = text.length;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (width(text.slice(0, mid) + '…', size, weight) <= px) lo = mid;
      else hi = mid - 1;
    }
    return text.slice(0, lo) + '…';
  }
  const tipBox = () => document.getElementById('tip');
  function showTip(ev, text) {
    const tip = tipBox();
    if (!tip || !text) return;
    tip.textContent = text;
    tip.hidden = false;
    tip.style.left = Math.min(ev.clientX + 14, (globalThis.innerWidth || 1200) - 440) + 'px';
    tip.style.top = ev.clientY + 14 + 'px';
  }
  const hideTip = () => {
    const tip = tipBox();
    if (tip) tip.hidden = true;
  };
  const on = (node, kind, f) => node.addEventListener?.(kind, f);

  // what a diagram would draw, as text: where no layout library is at hand
  function plain(host, nodes, edges, lanes) {
    const name = new Map(nodes.map((n) => [n.id, n.lines[0][0]]));
    const byLane = lanes ? lanes.map((title, p) => [title, nodes.filter((n) => n.part === p)]) : [['', nodes]];
    put(host,
      el('p', { class: 'mute' }, '図を描くライブラリを読み込めないため、一覧で表示しています。'),
      ...byLane.filter(([, xs]) => xs.length).map(([title, xs]) =>
        div('plainGraph', title ? bold(title + '（' + xs.length + '）') : null,
          el('ul', null, xs.map((n) => el('li', null, n.lines.map(([t]) => t).join('　')))))),
      edges.length
        ? el('details', null, el('summary', null, 'つながり ' + edges.length + ' 本'),
            el('ul', null, edges.slice(0, 200).map((e) => el('li', null, name.get(e.s) + ' → ' + name.get(e.t) + (e.label ? '（' + e.label + '）' : '')))))
        : null,
    );
  }

  // nodes: {id, lines: [[text, cls]], cls, part?, tip?, click?, crud?}; edges: {s, t, cls, label?, tip?}
  async function graph(host, nodes, edges, { lanes = null, legend = [], empty = 'この図に描くものがありません' } = {}) {
    if (!nodes.length) return put(host, el('p', { class: 'mute' }, empty));
    const seen = new Set();
    const kept = edges.filter((e) => {
      const k = e.s + '>' + e.t;
      return e.s !== e.t && !seen.has(k) && seen.add(k);
    });
    const engine = layouter();
    if (!engine) return plain(host, nodes, kept, lanes);
    put(host, el('p', { class: 'mute' }, '図を配置しています…'));
    const sized = nodes.map((n) => {
      const font = (c) => [c === 'small' ? 10 : 12, c === 'bold' ? 600 : 400];
      const lines = n.lines.map(([t, c]) => [clip(t, MAX_TEXT, ...font(c)), c]);
      const w = Math.max(...lines.map(([t, c]) => width(t, ...font(c))), n.crud ? n.crud.length * 15 + 4 : 0);
      return { ...n, lines, width: Math.ceil(w) + 20, height: 10 + lines.length * 16 + (n.crud ? 16 : 0) };
    });
    const g = {
      id: 'root',
      layoutOptions: {
        'elk.algorithm': 'layered', 'elk.direction': 'RIGHT', 'elk.edgeRouting': 'ORTHOGONAL',
        'elk.layered.spacing.nodeNodeBetweenLayers': '56', 'elk.spacing.nodeNode': '12', 'elk.spacing.edgeNode': '10',
        'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX', 'elk.separateConnectedComponents': 'false',
        'elk.spacing.edgeLabel': '2', 'elk.layered.spacing.edgeNodeBetweenLayers': '14',
        'elk.padding': lanes ? '[top=44,left=24,bottom=48,right=24]' : '[top=20,left=20,bottom=44,right=20]',
        ...(lanes ? { 'elk.partitioning.activate': 'true' } : {}),
      },
      // the boxes of one column start at one line, so a column reads as a list
      children: sized.map((n) => ({ id: n.id, width: n.width, height: n.height,
        layoutOptions: { 'elk.alignment': 'LEFT', ...(lanes ? { 'elk.partitioning.partition': String(n.part) } : {}) } })),
      edges: kept.map((e, i) => ({ id: 'e' + i, sources: [e.s], targets: [e.t],
        ...(e.label ? { labels: [{ text: e.label, width: Math.ceil(width(e.label, 10)) + 8, height: 14 }],
                        layoutOptions: { 'elk.edgeLabels.placement': 'CENTER' } } : {}) })),
    };
    let out;
    try {
      out = await engine.layout(g);
    } catch (err) {
      return plain(host, nodes, kept, lanes);
    }
    const pos = new Map(out.children.map((c) => [c.id, c]));
    const svg = sv('svg', { 'aria-label': '図' });
    const defs = sv('defs');
    for (const [k, color] of [['plain', '#9aa3ae'], ['show', '#257de0'], ['forward', '#e8710a'], ['data', '#0f9d58'], ['via', '#0f9d58']])
      defs.append(sv('marker', { id: 'arrow-' + k, viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' },
        sv('path', { d: 'M0,0 L10,5 L0,10 z', fill: color })));
    svg.append(defs);
    const world = sv('g');
    svg.append(world);
    if (lanes) {
      lanes.forEach((title, p) => {
        const xs = sized.filter((n) => n.part === p).map((n) => pos.get(n.id));
        if (!xs.length) return;
        const x0 = Math.min(...xs.map((c) => c.x)) - 14, x1 = Math.max(...xs.map((c) => c.x + c.width)) + 14;
        world.append(sv('g', { class: 'lane' }, sv('rect', { x: x0, y: 6, width: x1 - x0, height: out.height - 12, rx: 8, class: p % 2 ? 'odd' : 'even' }),
          sv('text', { x: x0 + 10, y: 26 }, title + '（' + xs.length + '）')));
      });
    }
    const edgeEls = [];
    out.edges.forEach((e, i) => {
      const sec = e.sections?.[0];
      if (!sec) return;
      const pts = [sec.startPoint, ...(sec.bendPoints || []), sec.endPoint];
      const cls = kept[i].cls || 'plain';
      const path = sv('path', { class: 'edge ' + cls, d: 'M' + pts.map((p) => p.x + ',' + p.y).join(' L'), 'marker-end': `url(#arrow-${cls})` });
      path.dataset.s = kept[i].s;
      path.dataset.t = kept[i].t;
      edgeEls.push(path);
      world.append(path);
      for (const l of e.labels || []) {
        const lab = sv('g', { class: 'elabel' }, sv('rect', { x: l.x, y: l.y, width: l.width, height: l.height, rx: 3 }),
          sv('text', { x: l.x + 4, y: l.y + 10.5 }, l.text));
        lab.dataset.s = kept[i].s;
        lab.dataset.t = kept[i].t;
        if (kept[i].tip) {
          on(lab, 'mousemove', (ev) => showTip(ev, kept[i].tip));
          on(lab, 'mouseleave', hideTip);
        }
        edgeEls.push(lab);
        world.append(lab);
      }
    });
    const nodeEls = new Map();
    for (const n of sized) {
      const c = pos.get(n.id);
      const box = sv('g', { class: 'gnode ' + (n.cls || '') + (n.click ? ' click' : ''), transform: `translate(${c.x},${c.y})` });
      box.append(sv('rect', { width: c.width, height: c.height, rx: n.cls?.includes('table') ? 10 : n.cls?.includes('action') ? 12 : 4 }));
      n.lines.forEach(([t, k], j) => box.append(sv('text', { x: 10, y: 20 + j * 16, class: k || null }, t)));
      if (n.crud)
        [...n.crud].forEach((ch, j) => {
          const x = 10 + j * 15, y = 10 + n.lines.length * 16;
          box.append(sv('rect', { x, y, width: 13, height: 13, rx: 2, class: 'cl ' + ch }), sv('text', { x: x + 3, y: y + 10.5, class: 'cl ' + ch }, ch));
        });
      on(box, 'mouseenter', (ev) => {
        focus(n.id);
        showTip(ev, n.tip);
      });
      on(box, 'mousemove', (ev) => showTip(ev, n.tip));
      on(box, 'mouseleave', () => {
        focus(null);
        hideTip();
      });
      if (n.click)
        on(box, 'click', () => {
          hideTip();
          n.click();
        });
      nodeEls.set(n.id, box);
      world.append(box);
    }
    function focus(id) {
      svg.classList.toggle('focus', !!id);
      if (!id) return;
      const near = new Set([id]);
      for (const p of edgeEls) {
        const hot = p.dataset.s === id || p.dataset.t === id;
        p.classList.toggle('hot', hot);
        if (hot) near.add(p.dataset.s).add(p.dataset.t);
      }
      for (const [k, x] of nodeEls) x.classList.toggle('hot', near.has(k));
    }
    // the view: at a readable size, scrolled by dragging, zoomed by the wheel; 全体 shows it whole
    const frame = div('graph', svg);
    put(host, frame);
    const W = frame.clientWidth || 900;
    const s0 = Math.max(inReport() ? READABLE / 2 : READABLE, Math.min(1, W / out.width));
    const H = Math.min(Math.max(out.height * s0 + 8, 160), inReport() ? Infinity : 620);
    frame.style.height = H + 'px';
    let vb;
    const apply = () => svg.setAttribute('viewBox', `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
    const fit = () => {
      const s = Math.min(1, W / out.width, H / out.height);
      vb = { w: W / s, h: H / s };
      vb.x = (out.width - vb.w) / 2;
      vb.y = (out.height - vb.h) / 2;
      apply();
    };
    const readable = () => {
      vb = { w: W / s0, h: H / s0 };
      vb.x = out.width * s0 <= W ? (out.width - vb.w) / 2 : 0;
      vb.y = out.height * s0 <= H ? (out.height - vb.h) / 2 : 0;
      apply();
    };
    readable();
    const big = out.width * s0 > W || out.height * s0 > H;
    on(frame, 'wheel', (ev) => {
      if (inReport() && !ev.ctrlKey) return; // the wheel scrolls the page
      ev.preventDefault();
      const r = frame.getBoundingClientRect(), k = ev.deltaY > 0 ? 1.15 : 1 / 1.15;
      const mx = vb.x + ((ev.clientX - r.left) / r.width) * vb.w, my = vb.y + ((ev.clientY - r.top) / r.height) * vb.h;
      vb.w *= k;
      vb.h *= k;
      vb.x = mx - ((ev.clientX - r.left) / r.width) * vb.w;
      vb.y = my - ((ev.clientY - r.top) / r.height) * vb.h;
      apply();
    });
    if (inReport()) {
      // on paper: the whole diagram, on one sheet with its heading
      on(globalThis, 'beforeprint', () => {
        svg.setAttribute('viewBox', `0 0 ${out.width} ${out.height}`);
        Object.assign(frame.style, { height: 'auto', aspectRatio: `${out.width} / ${out.height}`, maxWidth: `min(${out.width}px, ${Math.floor((145 * out.width) / out.height)}mm)` });
      });
      on(globalThis, 'afterprint', () => {
        Object.assign(frame.style, { height: H + 'px', aspectRatio: '', maxWidth: '' });
        apply();
      });
    }
    let drag = null;
    on(frame, 'mousedown', (ev) => (drag = { x: ev.clientX, y: ev.clientY, vx: vb.x, vy: vb.y }));
    on(globalThis, 'mouseup', () => (drag = null));
    on(frame, 'mousemove', (ev) => {
      if (!drag) return;
      const r = frame.getBoundingClientRect();
      vb.x = drag.vx - ((ev.clientX - drag.x) / r.width) * vb.w;
      vb.y = drag.vy - ((ev.clientY - drag.y) / r.height) * vb.h;
      apply();
    });
    frame.append(div('tools', big ? span('ghint', `ドラッグで移動・${inReport() ? 'Ctrl+' : ''}ホイールで拡大縮小`) : null,
      el('button', { onclick: fit }, '全体'), el('button', { onclick: readable }, '読める大きさ')));
    if (legend.length) frame.append(div('glegend', legend.map(([cls, text]) => span('', el('i', { class: 'lg ' + cls }), text))));
  }

  // ---- 画面遷移図, drawn as an SI draws one: the boxes are screens; a request between two screens (a button, a link
  // to an operation) is the words on the arrow. An operation no screen leads to stays a box, one per path.
  const opOf = (u) => {
    const [path, q] = String(u).split('?');
    return [path.split('/').pop(), q ? q.replace(/^[\w.]+=/, '') : null];
  };
  const opsText = (ops, px = 150) => {
    const xs = [...ops];
    let out = '';
    for (let i = 0; i < xs.length; i++) {
      const next = (out ? out + '・' : '') + xs[i];
      if (width(next, 10) > px) return out + ` 他${xs.length - i}`;
      out = next;
    }
    return out;
  };
  // f: {flow: {n, e, hidden}, areaName}; open(fid), openArea(key)
  function flow(host, f, open, openArea) {
    const N = f.flow?.n || [], E = f.flow?.e || [];
    const ins = new Map(), outs = new Map();
    for (const [s, t, k] of E) {
      (ins.get(t) || ins.set(t, []).get(t)).push([s, k]);
      (outs.get(s) || outs.set(s, []).get(s)).push([t, k]);
    }
    const node = new Map();
    const keyOf = (i) => {
      const [kind, label] = N[i];
      if (kind !== 'action') return 'n' + i;
      const k = 'a:' + label.split('?')[0];
      if (!node.has(k)) node.set(k, { kind: 'action', label: opOf(label)[0], path: label.split('?')[0], ops: new Set() });
      return k;
    };
    N.forEach(([kind, label, a, b], i) => kind !== 'action' && node.set('n' + i, { kind, label, count: a, ref: kind === 'screen' ? a : b, ops: new Set() }));
    const sameArea = N.map((n, i) => (n[0] === 'feature' ? i : -1)).filter((i) => i >= 0);
    const fold = sameArea.length > MANY_EXITS;
    if (fold) {
      node.set('same', { kind: 'many', label: `${f.areaName || ''} の別の機能`, count: sameArea.length, ops: new Set() });
      for (const i of sameArea) node.delete('n' + i);
    }
    const target = (i) => (fold && N[i][0] === 'feature' ? 'same' : 'n' + i);
    const arrows = new Map();
    const arrow = (s, t, op, kind, via) => {
      if (s === t) return node.get(s)?.ops.add(op || '（再表示）');
      const k = s + '>' + t;
      const a = arrows.get(k) || arrows.set(k, { s, t, ops: new Set(), kinds: new Set(), via: new Set() }).get(k);
      if (op) a.ops.add(op);
      if (via) a.via.add(via);
      a.kinds.add(kind);
    };
    const say = (a) => (a.ops.size <= 2 ? [...a.ops].join('・') : a.via.size === 1 ? `${[...a.via][0]}（${a.ops.size} 操作）` : `${a.ops.size} 操作`);
    N.forEach(([kind, label], i) => {
      if (kind !== 'action') return;
      const [name, q] = opOf(label);
      const op = q || name.replace(/\.\w+$/, '');
      const from = (ins.get(i) || []).filter(([s]) => N[s][0] === 'screen').map(([s]) => s);
      const to = outs.get(i) || [];
      const dest = (t) => (N[t][0] === 'action' ? keyOf(t) : target(t));
      if (from.length && to.length) for (const s of from) for (const [t, k] of to) arrow('n' + s, dest(t), op, k, name);
      else {
        for (const s of from) arrow('n' + s, keyOf(i), op, '遷移', name);
        for (const [t, k] of to) arrow(keyOf(i), dest(t), op, k, name);
        if (!from.length) node.get(keyOf(i)).ops.add(op);
      }
    });
    for (const [s, t, k] of E) if (N[s][0] !== 'action' && N[t][0] !== 'action') arrow('n' + s, target(t), null, k);
    const used = new Set([...arrows.values()].flatMap((a) => [a.s, a.t]));
    const shown = [...node].filter(([k, n]) => used.has(k) || n.kind === 'screen' || n.kind === 'action');
    if (!arrows.size && shown.length <= 1)
      return put(host, el('p', { class: 'mute' },
        shown.length ? '画面どうしのつながりが見つかりませんでした（リンクがスクリプトで作られているか、ほかの画面から開かれていません）。'
                     : 'この機能は画面を持ちません。プログラム構成図を見てください。'));
    const nodes = shown.map(([k, n]) => {
      const own = n.ops.size ? [['操作: ' + opsText(n.ops, 190), 'small']] : [];
      if (n.kind === 'screen') {
        const file = String(n.ref || '').split('/').pop();
        return { id: k, part: 0, cls: 'screen', lines: [[n.label, 'bold'], ...(file && file !== n.label ? [[file, 'small']] : []), ...own],
          tip: '画面: ' + n.label + '\n' + (n.ref || '') + (n.ops.size ? '\nこの画面の中の操作: ' + [...n.ops].join('、') : '') };
      }
      if (n.kind === 'many')
        return { id: k, part: 1, cls: 'feature', lines: [['→ ' + n.label, 'bold'], [n.count + ' 件（図の下に一覧）', 'small']], tip: '同じ業務の別の機能へ。一覧は図の下' };
      if (n.kind === 'action')
        return { id: k, part: 0, cls: 'action', lines: [[n.label, 'bold'], ...own], tip: '処理: ' + n.path + (n.ops.size ? '\n操作: ' + [...n.ops].join('、') : '') };
      if (n.kind === 'feature')
        return { id: k, part: 1, cls: 'feature', lines: [['→ ' + n.label, 'bold'], ['入口 ' + n.count, 'small']],
          tip: '同じ業務の別の機能へ: ' + n.label + '。クリックで開く', click: () => open(n.ref) };
      const common = n.ref === '共通';
      return { id: k, part: 1, cls: common ? 'common' : 'external', lines: [['→ ' + (common ? '共通画面' : n.label), 'bold'], [n.count + ' 個の入口', 'small']],
        tip: (common ? '共通画面へ' : `別の業務「${n.label}」へ`) + '。クリックでその業務を開く', click: () => openArea(n.ref) };
    });
    const edges = [...arrows.values()].map((a) => ({ s: a.s, t: a.t, cls: a.kinds.has('転送') ? 'forward' : a.ops.size ? 'show' : 'plain',
      label: a.ops.size ? say(a) : null, tip: a.ops.size ? [...a.via].join('、') + ': ' + [...a.ops].join('、') : null }));
    const list = fold
      ? div('exits', bold(`行き先の機能（${f.areaName || ''}）: `), sameArea.map((i) =>
          el('a', { href: featureHref(N[i][3]) }, N[i][1])))
      : null;
    const drawn = div('');
    put(host, drawn, list, f.flow.hidden ? el('p', { class: 'why' }, `画面が多いため、つながりの少ない ${f.flow.hidden} 画面は省略しています。`) : null);
    return graph(drawn, nodes, edges, {
      lanes: ['この機能の画面', '行き先'],
      legend: [['screen', '画面'], ['action', '画面から呼ばれない処理'], ['feature', '同じ業務の別機能'], ['external', '別の業務'],
               ['eshow', '操作（矢印の文字）'], ['eplain', 'リンク'], ['eforward', '転送']],
    });
  }

  // ---- プログラム構成図: entries → this feature's code → common parts → tables
  function code(host, f) {
    const C = f.code || { n: [], e: [] };
    const nodes = C.n.map(([lane, ref, extra, label], i) => {
      if (lane === '入口') {
        const ops = (extra || []).map((o) => o.replace(/^[\w.]+=/, ''));
        return { id: 'c' + i, part: 0, cls: 'entry', lines: [[String(ref).split('/').pop() || ref, 'bold'], ...(ops.length ? [[opsText(ops, 190), 'small']] : [])],
          tip: '入口: ' + ref + (ops.length ? '\n操作: ' + ops.join('、') : '') };
      }
      if (lane === 'テーブル')
        return { id: 'c' + i, part: 3, cls: 'table' + (isWrite(extra) ? ' write' : ''), lines: [[ref, 'bold'], ...(label ? [[label, 'small']] : [])], crud: extra,
          tip: `テーブル ${ref}${label ? '（' + label + '）' : ''}: ${extra}` };
      const parts = String(ref).split('/');
      const name = parts.pop().replace(/\.\w+$/, '');
      const shared = lane === '共通部品';
      return { id: 'c' + i, part: shared ? 2 : 1, cls: shared ? 'part' : 'own',
        lines: [[name, 'bold'], [shared ? extra + ' 業務で使用' : parts.slice(-2).join('/'), 'small']],
        tip: ref + (shared ? `（${extra} の業務が使う共通部品）` : '') };
    });
    const tables = new Set(C.n.map((n, i) => (n[0] === 'テーブル' ? 'c' + i : null)).filter(Boolean));
    const all = C.e.map(([s, t, via]) => ({ s: 'c' + s, t: 'c' + t, cls: via ? 'via' : tables.has('c' + t) ? 'data' : 'plain' }));
    const starts = nodes.filter((n) => n.part === 0);
    const drawn = div('');
    const opts = {
      lanes: ['入口', 'この機能の処理', '共通部品', 'テーブル'],
      legend: [['entry', '入口'], ['own', 'この機能の処理'], ['part', '3 業務以上で使う部品'], ['table', 'テーブル（CRUD）'], ['evia', '共通部品の中を通って届く']],
      empty: 'この機能の処理からテーブルまでの道が見つかりませんでした。',
    };
    const chips = div('chips');
    const draw = (start) => {
      let keep = null;
      if (start) {
        keep = new Set([start]);
        for (let todo = [start]; todo.length; ) {
          const x = todo.pop();
          for (const e of all) if (e.s === x && !keep.has(e.t)) keep.add(e.t) && todo.push(e.t);
        }
      }
      put(chips, starts.length > 1
        ? [span('why', '入口ごとに見る: '), el('button', { 'aria-pressed': String(!start), onclick: () => draw(null) }, 'すべて'),
           starts.map((n) => el('button', { 'aria-pressed': String(start === n.id), onclick: () => draw(n.id) }, n.lines[0][0]))]
        : []);
      return graph(drawn, keep ? nodes.filter((n) => keep.has(n.id)) : nodes, keep ? all.filter((e) => keep.has(e.s) && keep.has(e.t)) : all, opts);
    };
    put(host, chips, drawn, codeNote(C));
    return draw(null);
  }
  function codeNote(C) {
    const [own, shared] = C.more || [0, 0];
    return el('p', { class: 'why' },
      `入口からテーブルまでの道にあるファイルだけを描いています（この機能が通るファイル ${num(C.files)} 個のうち、道にないもの ${num(C.offPath)} 個は省略`,
      own || shared ? `、道にあっても多すぎて省いたもの 処理 ${own}・共通部品 ${shared}` : '', '）。',
      C.inner ? `共通部品の中の呼び出し ${C.inner} 個は点線 1 本にまとめています。` : '',
      C.everyone?.length ? `どの業務も読むテーブル（${C.everyone.join('、')}）は省いています。` : '',
      'ノードにマウスを置くと、つながる線だけが残ります。');
  }

  // ---- 機能関連図: the features of one 業務 and what opens what, with the other 業務 they lead to and come from
  function areaGraph(host, area, feats, names, open, openArea, max = 60) {
    const mine = new Map(feats.map((f) => [f.id, f]));
    const deg = new Map(feats.map((f) => [f.id, 0]));
    const edges = [];
    const outside = new Map(); // 'to:<area>' | 'from:<area>' -> count
    const of = new Map(); // a feature ID of another 業務 -> its 業務, from the overview
    for (const f of feats) {
      for (const t of f.opens || []) {
        if (mine.has(t)) {
          edges.push({ s: f.id, t, cls: 'show' });
          deg.set(f.id, deg.get(f.id) + 1);
          deg.set(t, deg.get(t) + 1);
        } else if (names.areaOf(t)) {
          const k = 'to:' + names.areaOf(t);
          outside.set(k, (outside.get(k) || 0) + 1);
          edges.push({ s: f.id, t: k, cls: 'plain' });
          deg.set(f.id, deg.get(f.id) + 1);
        }
      }
      for (const s of f.openedBy || []) {
        if (!mine.has(s) && names.areaOf(s)) {
          const k = 'from:' + names.areaOf(s);
          outside.set(k, (outside.get(k) || 0) + 1);
          edges.push({ s: k, t: f.id, cls: 'plain' });
          deg.set(f.id, deg.get(f.id) + 1);
        }
      }
    }
    const linked = feats.filter((f) => deg.get(f.id) > 0).sort((a, b) => deg.get(b.id) - deg.get(a.id) || a.id.localeCompare(b.id));
    const shown = new Set(linked.slice(0, max).map((f) => f.id));
    const nodes = [
      ...linked.filter((f) => shown.has(f.id)).map((f) => ({ id: f.id, part: 1, cls: f.status === 'confirmed' ? 'feature ok' : 'feature',
        lines: [[f.name || f.id, 'bold'], [f.id + (f.sub ? '・' + f.sub : ''), 'small']], tip: f.id + ' ' + (f.name || '') + '\nクリックで機能を開く', click: () => open(f.id) })),
      ...[...outside].map(([k, n]) => {
        const [dir, a] = [k.slice(0, k.indexOf(':')), k.slice(k.indexOf(':') + 1)];
        return { id: k, part: dir === 'from' ? 0 : 2, cls: a === '共通' ? 'common' : 'external',
          lines: [[(dir === 'from' ? '' : '→ ') + names.name(a), 'bold'], [n + ' 本', 'small']], tip: `${dir === 'from' ? '開く側' : '開かれる側'}: ${names.name(a)}。クリックでその業務を開く`, click: () => openArea(a) };
      }),
    ];
    const keep = new Set(nodes.map((n) => n.id));
    const loose = feats.length - linked.length;
    const drawn = div('');
    put(host, drawn, el('p', { class: 'why' },
      `矢印は画面のリンク・ボタン・転送で「開く」向き。`, linked.length > max ? `つながりの多い ${max} 機能だけを描いています（ほか ${linked.length - max}）。` : '',
      loose ? `ほかの機能とつながらない機能 ${loose} 件は描いていません（業務機能構成表に一覧）。` : ''));
    return graph(drawn, nodes, edges.filter((e) => keep.has(e.s) && keep.has(e.t)), {
      lanes: ['ほかの業務から', 'この業務の機能', 'ほかの業務へ'],
      legend: [['feature', 'この業務の機能'], ['external', 'ほかの業務'], ['common', '共通']],
      empty: 'この業務の機能どうしのつながりは見つかりませんでした。',
    });
  }

  // ---- matrices: HTML tables, drawn the same in every browser
  const cellOf = (letters) => (letters ? crud(isWrite(letters) ? letters.replace('R', '') || letters : letters) : '');
  // one 業務's features × the tables they use: its own tables first, then others it writes, then those it only reads
  function areaCrud(key, feats, tables, open, maxCols = 48) {
    const owner = new Map(tables.map((t) => [t.id, t.owner]));
    const fs = feats.filter((f) => Object.keys(f.crud || {}).length);
    const use = new Map();
    for (const f of fs)
      for (const [t, c] of Object.entries(f.crud)) {
        const u = use.get(t) || use.set(t, { n: 0, w: 0 }).get(t);
        u.n++;
        if (isWrite(c)) u.w++;
      }
    const groupOf = (t) => (owner.get(t) === key ? 0 : use.get(t).w ? 1 : 2);
    const cols = [...use.keys()].sort((a, b) => groupOf(a) - groupOf(b) || use.get(b).w - use.get(a).w || use.get(b).n - use.get(a).n || a.localeCompare(b));
    if (!cols.length) return el('p', { class: 'mute' }, 'この業務の機能が使うテーブルは見つかりませんでした。');
    const shown = cols.slice(0, maxCols);
    const titles = ['この業務が持つデータ', 'ほかの業務のデータを書く', '読むだけ'];
    const counts = [0, 1, 2].map((g) => shown.filter((t) => groupOf(t) === g).length);
    const head1 = el('tr', null, el('th', { class: 'name' }, ''), counts.map((n, g) => (n ? el('th', { class: 'col group', colspan: n }, titles[g]) : null)));
    const head2 = el('tr', null, el('th', { class: 'name' }, '機能 ＼ テーブル'),
      shown.map((t) => el('th', { class: 'col g' + groupOf(t), title: t }, span('', t))));
    const rows = [];
    let sub = null;
    for (const f of [...fs].sort((a, b) => (a.sub || '').localeCompare(b.sub || '') || a.id.localeCompare(b.id))) {
      if ((f.sub || '') !== sub) {
        sub = f.sub || '';
        rows.push(el('tr', { class: 'sect' }, el('td', { class: 'name' }, sub ? '中分類 ' + sub : '中分類なし'), el('td', { colspan: shown.length })));
      }
      rows.push(el('tr', { class: 'pick', onclick: () => open(f.id) }, el('td', { class: 'name', title: f.name }, span('mono mute', f.id + ' '), f.name),
        shown.map((t) => el('td', { class: 'cell' + (groupOf(t) === 0 ? ' own' : '') }, cellOf(f.crud[t])))));
    }
    const rest = cols.length - shown.length;
    const none = feats.length - fs.length;
    return div('', div('matrix', el('table', null, el('thead', null, head1, head2), el('tbody', null, rows))),
      el('p', { class: 'why' }, '緑の列はこの業務が主に書くテーブル。C 登録・R 照会・U 更新・D 削除・X 実行・W 書き込み（書く機能では R を省略）。',
        rest ? `ほか ${rest} テーブルは省略。` : '', none ? `データを使わない機能 ${none} 件は行にありません。` : ''));
  }
  // every table × every 業務, the tables under the 業務 that writes them most
  function dataMap(tables, areas, names, filter = '', limit = 60) {
    const real = areas.filter((a) => a.key !== '共通' && a.key !== '未分類');
    const ts = tables.filter((t) => !t.everyone && (!filter || t.id.includes(filter) || (t.label || '').includes(filter)));
    const groups = new Map();
    for (const t of ts) (groups.get(t.owner || '') || groups.set(t.owner || '', []).get(t.owner || '')).push(t);
    const order = [...real.map((a) => a.key).filter((a) => groups.has(a)), ...[...groups.keys()].filter((k) => !real.some((a) => a.key === k))];
    const head = el('tr', null, el('th', { class: 'name' }, 'テーブル ＼ 業務'), real.map((a) => el('th', { class: 'col', title: a.name }, span('', a.name))));
    const rows = [];
    for (const o of order) {
      const xs = groups.get(o);
      rows.push(el('tr', { class: 'sect' }, el('td', { class: 'name' }, (o ? names.name(o) + ' が持つテーブル' : '持ち主の決まらないテーブル') + '（' + xs.length + '）'),
        el('td', { colspan: real.length })));
      for (const t of xs.sort((a, b) => Object.keys(b.areas).length - Object.keys(a.areas).length || a.id.localeCompare(b.id)).slice(0, limit))
        rows.push(el('tr', null, el('td', { class: 'name mono', title: t.label ? t.id + '（' + t.label + '）' : t.id }, t.id, t.label ? span('mute', ' ' + t.label) : null),
          real.map((a) => el('td', { class: 'cell' + (a.key === o ? ' own' : '') }, cellOf(t.areas[a.key])))));
    }
    return div('matrix tall', el('table', null, el('thead', null, head), el('tbody', null, rows)));
  }
  // 業務関連図 as a matrix (DSM): row 業務 → column 業務, by screen links or by data one writes and the other reads
  function areaMatrix(relations, areas, kind, pick) {
    const real = areas.filter((a) => a.key !== '未分類');
    const m = new Map(relations.filter((r) => r[2] === kind).map(([a, b, , n]) => [a + '|' + b, n]));
    const max = Math.max(1, ...m.values());
    const head = el('tr', null, el('th', { class: 'r' }, kind === '遷移' ? '開く業務 ＼ 開かれる業務' : '書く業務 ＼ 読む業務'),
      real.map((a) => el('th', { class: 'c', title: a.name }, span('', a.name))));
    const rows = real.map((a) => el('tr', null, el('th', { class: 'r' }, a.name), real.map((b) => {
      const n = m.get(a.key + '|' + b.key);
      if (a === b) return el('td', { class: 'self' });
      if (!n) return el('td');
      const k = Math.sqrt(n / max);
      return el('td', { class: 'dsmHit', style: `background:rgba(37,125,224,${(0.12 + 0.88 * k).toFixed(2)});color:${k > 0.5 ? '#fff' : '#1b64be'}`,
        title: `${a.name} → ${b.name}: ${kind === '遷移' ? '画面のリンク ' + num(n) + ' 本' : '共有するテーブル ' + n}`, onclick: () => pick?.(a.key, b.key) },
        n > 999 ? '多' : n);
    })));
    return div('dsmWrap', el('table', { class: 'dsm' }, el('thead', null, head), el('tbody', null, rows)));
  }
  return { graph, flow, code, areaGraph, areaCrud, dataMap, areaMatrix, width };
})();
