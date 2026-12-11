(function () {
  'use strict';
  var payload = JSON.parse(document.getElementById('topology-data').textContent);
  var topo = payload.topology, L = payload.labels;
  var hud = document.getElementById('hud'), sidebar = document.getElementById('sidebar'), svg = document.getElementById('map');
  var KINDS = ['call', 'dispatch', 'read', 'write'];
  var enabled = {call: true, dispatch: true, read: true, write: true};
  var leaves = {}, flowIndex = -1, stepIndex = 0;

  function h(tag, attrs, kids) {
    var node = document.createElement(tag), k;
    for (k in attrs || {}) if (attrs[k] != null && !/^on/i.test(k)) node.setAttribute(k, attrs[k]);
    (kids || []).forEach(function (kid) {
      if (kid != null) node.appendChild(typeof kid === 'string' ? document.createTextNode(kid) : kid);
    });
    return node;
  }

  (function index(node, domain) {
    (node.children || []).forEach(function (child) {
      if (child.children) index(child, child.kind === 'domain' ? child : domain);
      else leaves[child.id] = {node: child, domain: domain};
    });
  })(topo.root, null);

  var map = ModernizeMap.render(svg, topo, {
    width: 1200, height: 800, otherLabel: L.other,
    onSelect: function (node) { select(node.id); },
    onDomain: function (node) { map.zoomTo(node.id); }
  });
  svg.addEventListener('dblclick', function () { map.zoomTo(null); });

  /* ---------------------------------------------------------------- HUD */
  var counts = {};
  (topo.edges || []).forEach(function (e) { counts[e.kind] = (counts[e.kind] || 0) + 1; });
  var search = h('input', {type: 'search', placeholder: L.search, 'aria-label': L.search});
  var results = h('div', {'class': 'results'});
  search.addEventListener('input', function () {
    var q = search.value.trim().toLowerCase();
    results.textContent = '';
    if (!q) return;
    Object.keys(leaves).filter(function (id) {
      var n = leaves[id].node;
      return String(n.name).toLowerCase().indexOf(q) >= 0 || String(id).toLowerCase().indexOf(q) >= 0 ||
        String(n.file || '').toLowerCase().indexOf(q) >= 0;
    }).slice(0, 30).forEach(function (id) {
      var item = h('button', {type: 'button', 'class': 'result'}, [leaves[id].node.name, h('span', {'class': 'muted'}, [' ' + (leaves[id].node.kind || '')])]);
      item.addEventListener('click', function () { select(id, true); });
      results.appendChild(item);
    });
  });

  var toggles = h('div', {'class': 'toggles'}, KINDS.map(function (kind) {
    var box = h('input', {type: 'checkbox', checked: 'checked'});
    box.addEventListener('change', function () { enabled[kind] = box.checked; map.setEdgeKinds(enabled); });
    return h('label', null, [box, h('span', {'class': 'swatch edge-' + kind}), L['edge_' + kind] + ' (' + (counts[kind] || 0) + ')']);
  }));

  var flows = topo.flows || [];
  var flowSelect = h('select', {'aria-label': L.flows}, [h('option', {value: '-1'}, [L.no_flow])].concat(
    flows.map(function (f, i) { return h('option', {value: String(i)}, [f.name + (f.persona ? '（' + f.persona + '）' : '')]); })));
  flowSelect.addEventListener('change', function () { flowIndex = Number(flowSelect.value); stepIndex = 0; showFlow(); });

  function sv(tag, attrs, kids) {
    var el = document.createElementNS('http://www.w3.org/2000/svg', tag), k;
    for (k in attrs || {}) el.setAttribute(k, attrs[k]);
    (kids || []).forEach(function (kid) { if (kid) el.appendChild(kid); });
    return el;
  }
  var logo = sv('svg', {'class': 'logo', viewBox: '0 0 32 32', 'aria-hidden': 'true'}, [
    sv('defs', null, [sv('linearGradient', {id: 'lg', x1: '0', y1: '0', x2: '1', y2: '1'}, [
      sv('stop', {offset: '0', 'stop-color': '#6366f1'}), sv('stop', {offset: '1', 'stop-color': '#06b6d4'})])]),
    sv('rect', {x: '1', y: '1', width: '30', height: '30', rx: '8', fill: 'url(#lg)'}),
    sv('path', {d: 'M9 11h7M9 16h5M9 21h7', stroke: '#fff', 'stroke-opacity': '0.55', 'stroke-width': '2.2', 'stroke-linecap': 'round', fill: 'none'}),
    sv('path', {d: 'M19 11l4 5-4 5', stroke: '#fff', 'stroke-width': '2.4', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none'})
  ]);
  function stat(value, label) { return h('div', {'class': 'stat'}, [h('strong', null, [String(value)]), h('span', null, [label])]); }
  hud.appendChild(h('section', {'class': 'brand'}, [
    h('div', {'class': 'brand-row'}, [logo, h('div', null, [h('div', {'class': 'brand-name'}, ['code-modernization']),
      h('div', {'class': 'brand-sub'}, [L.title])])]),
    h('h1', null, [String(topo.system || topo.root.name || '')]),
    h('div', {'class': 'stats'}, [stat((topo.edges || []).length, L.edges), stat((topo.entryPoints || []).length, L.entry),
      stat(flows.length, L.flows)]),
    h('p', {'class': 'hint'}, [L.hint])
  ]));
  hud.appendChild(h('section', {'class': 'panel search'}, [search, results]));
  hud.appendChild(h('section', {'class': 'panel'}, [h('h2', null, [L.edges]), toggles,
    h('div', {'class': 'legend'}, [h('span', {'class': 'chip entry'}, ['▶ ' + L.entry]), h('span', {'class': 'chip dead'}, [L.dead])])]));
  if (flows.length) hud.appendChild(h('section', {'class': 'panel'}, [h('h2', null, [L.flows]), flowSelect]));
  if ((topo.observations || []).length) {
    hud.appendChild(h('section', {'class': 'panel'}, [h('h2', null, [L.observations]),
      h('ul', null, topo.observations.map(function (o) { return h('li', null, [o]); }))]));
  }

  /* ---------------------------------------------------------------- sidebar */
  function link(id) {
    var target = leaves[id];
    var b = h('button', {type: 'button', 'class': 'link'}, [target ? target.node.name : id]);
    b.addEventListener('click', function () { select(id, true); });
    return b;
  }

  function connections(id) {
    var groups = {calls: [], calledBy: [], reads: [], writes: [], readBy: [], writtenBy: []};
    (topo.edges || []).forEach(function (e) {
      if (e.source === id) groups[e.kind === 'read' ? 'reads' : e.kind === 'write' ? 'writes' : 'calls'].push(e.target);
      if (e.target === id) groups[e.kind === 'read' ? 'readBy' : e.kind === 'write' ? 'writtenBy' : 'calledBy'].push(e.source);
    });
    return Object.keys(groups).filter(function (k) { return groups[k].length; }).map(function (k) {
      var unique = groups[k].filter(function (v, i, a) { return a.indexOf(v) === i; });
      return h('div', null, [h('h3', null, [L['conn_' + k] + ' (' + unique.length + ')'])].concat(unique.map(link)));
    });
  }

  function select(id, zoom) {
    var entry = leaves[id];
    if (!entry) return;
    var n = entry.node;
    map.focus(id);
    if (zoom && entry.domain) map.zoomTo(entry.domain.id);
    sidebar.hidden = false;
    sidebar.textContent = '';
    var close = h('button', {type: 'button', 'class': 'close', 'aria-label': L.close}, ['×']);
    close.addEventListener('click', function () { sidebar.hidden = true; map.focus(null); });
    var badges = [];
    if ((topo.entryPoints || []).indexOf(id) >= 0) badges.push(h('span', {'class': 'chip entry'}, ['▶ ' + L.entry]));
    if ((topo.deadEnds || []).indexOf(id) >= 0) badges.push(h('span', {'class': 'chip dead'}, [L.dead]));
    sidebar.appendChild(close);
    sidebar.appendChild(h('div', {'class': 'eyebrow'}, [entry.domain ? entry.domain.name : '']));
    sidebar.appendChild(h('h2', {'class': 'title'}, [n.name]));
    sidebar.appendChild(h('div', {'class': 'meta'}, [n.kind, n.loc ? n.loc + ' ' + L.loc : null].filter(Boolean).map(function (x) {
      return h('span', {'class': 'chip'}, [x]);
    })));
    if (n.file) sidebar.appendChild(h('div', {'class': 'file'}, [h('code', null, [n.file])]));
    if (badges.length) sidebar.appendChild(h('div', {'class': 'badges'}, badges));
    sidebar.appendChild(h('p', {'class': 'desc'}, [n.description || L.no_description]));
    connections(id).forEach(function (c) { sidebar.appendChild(c); });
  }

  function showFlow() {
    if (flowIndex < 0) { map.highlight(null); sidebar.hidden = true; return; }
    var flow = flows[flowIndex], steps = flow.steps || [];
    var step = steps[stepIndex] || {nodes: []};
    map.highlight(step.nodes || []);
    sidebar.hidden = false;
    sidebar.textContent = '';
    var prev = h('button', {type: 'button'}, ['← ' + L.prev]), next = h('button', {type: 'button'}, [L.next + ' →']);
    prev.disabled = stepIndex === 0; next.disabled = stepIndex >= steps.length - 1;
    prev.addEventListener('click', function () { stepIndex--; showFlow(); });
    next.addEventListener('click', function () { stepIndex++; showFlow(); });
    sidebar.appendChild(h('div', {'class': 'eyebrow'}, [L.flows]));
    sidebar.appendChild(h('h2', {'class': 'title'}, [flow.name]));
    if (flow.persona) sidebar.appendChild(h('div', {'class': 'meta'}, [h('span', {'class': 'chip'}, [L.persona + ': ' + flow.persona])]));
    if (flow.description) sidebar.appendChild(h('p', {'class': 'desc'}, [flow.description]));
    sidebar.appendChild(h('ol', {'class': 'flow'}, steps.map(function (s, i) {
      var item = h('li', {'class': i < stepIndex ? 'done' : i === stepIndex ? 'current' : null}, [
        h('span', {'class': 'node', 'aria-hidden': 'true'}, [String(i + 1)]), h('span', null, [s.label])]);
      item.addEventListener('click', function () { stepIndex = i; showFlow(); });
      return item;
    })));
    sidebar.appendChild(h('div', {'class': 'nav'}, [prev, h('span', null, [(stepIndex + 1) + ' / ' + steps.length]), next]));
    (step.nodes || []).forEach(function (id) { sidebar.appendChild(link(id)); });
  }
})();
