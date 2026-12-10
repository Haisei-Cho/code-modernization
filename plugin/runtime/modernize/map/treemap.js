/* ModernizeMap: a squarified treemap of a system (domains containing leaves) drawn in SVG, with dependency edges.
 * Shared by TOPOLOGY.html and the dashboard. No dependencies; text reaches the DOM through textContent only. */
(function (global) {
  'use strict';
  var SVG = 'http://www.w3.org/2000/svg';

  function el(tag, attrs, text) {
    var node = document.createElementNS(SVG, tag), k;
    for (k in attrs || {}) if (attrs[k] != null) node.setAttribute(k, attrs[k]);
    if (text != null) node.textContent = text;
    return node;
  }

  /* Bruls et al. squarified treemap: lays out items (with .value, sorted descending) in rect {x, y, w, h}. */
  function squarify(items, rect) {
    var out = [], sum = items.reduce(function (a, it) { return a + it.value; }, 0);
    if (!sum || rect.w <= 0 || rect.h <= 0) return items.map(function (it) { return {item: it, x: rect.x, y: rect.y, w: 0, h: 0}; });
    var scale = (rect.w * rect.h) / sum, queue = items.map(function (it) { return {item: it, value: it.value * scale}; });
    var x = rect.x, y = rect.y, w = rect.w, h = rect.h;
    while (queue.length) {
      var side = Math.min(w, h), row = [queue[0]], i = 1;
      while (i < queue.length && ratio(row.concat([queue[i]]), side) <= ratio(row, side)) { row.push(queue[i]); i++; }
      queue = queue.slice(row.length);
      var rowArea = row.reduce(function (a, r) { return a + r.value; }, 0), thick = rowArea / side, offset = 0;
      row.forEach(function (r) {
        var len = r.value / thick;
        if (w >= h) out.push({item: r.item, x: x, y: y + offset, w: thick, h: len});
        else out.push({item: r.item, x: x + offset, y: y, w: len, h: thick});
        offset += len;
      });
      if (w >= h) { x += thick; w -= thick; } else { y += thick; h -= thick; }
    }
    return out;
  }

  function ratio(row, side) {
    var s = 0, max = 0, min = Infinity;
    row.forEach(function (r) { s += r.value; if (r.value > max) max = r.value; if (r.value < min) min = r.value; });
    var thick = s / side;
    return Math.max(max / thick / thick, thick * thick / min) || Infinity;
  }

  function leavesOf(node, out) {
    (node.children || []).forEach(function (child) {
      if (child.children) leavesOf(child, out); else out.push(child);
    });
    return out;
  }

  /* Domains under the root; leaves directly under the root go into an "other" group. */
  function groups(root, otherLabel) {
    var result = [], loose = [];
    (root.children || []).forEach(function (child) {
      if (child.kind === 'domain' || child.children) result.push({node: child, leaves: leavesOf(child, [])});
      else loose.push(child);
    });
    if (loose.length) result.push({node: {id: '__other', name: otherLabel || '…', kind: 'domain'}, leaves: loose});
    return result.filter(function (g) { return g.leaves.length; });
  }

  function weights(all) {
    var locs = all.map(function (n) { return n.loc || 0; }).filter(Boolean).sort(function (a, b) { return a - b; });
    var floor = Math.max(1, (locs[Math.floor(locs.length / 2)] || 1) * 0.3);
    return function (n) { return Math.max(n.loc || 0, floor); };
  }

  function layout(root, width, height, opts) {
    opts = opts || {};
    var header = opts.header == null ? 18 : opts.header, pad = opts.pad == null ? 2 : opts.pad;
    var gs = groups(root, opts.otherLabel), all = [];
    gs.forEach(function (g) { all = all.concat(g.leaves); });
    var weight = weights(all);
    gs.forEach(function (g) {
      g.leaves.sort(function (a, b) { return weight(b) - weight(a) || String(a.id).localeCompare(String(b.id)); });
      g.value = g.leaves.reduce(function (a, n) { return a + weight(n); }, 0);
    });
    gs.sort(function (a, b) { return b.value - a.value; });
    var domains = [], leaves = [];
    squarify(gs, {x: 0, y: 0, w: width, h: height}).forEach(function (cell) {
      var g = cell.item, inner = {x: cell.x + pad, y: cell.y + header, w: cell.w - 2 * pad, h: cell.h - header - pad};
      domains.push({node: g.node, x: cell.x, y: cell.y, w: cell.w, h: cell.h});
      var items = g.leaves.map(function (n) { return {node: n, value: weight(n)}; });
      squarify(items, inner).forEach(function (c) {
        leaves.push({node: c.item.node, domain: g.node, x: c.x, y: c.y, w: c.w, h: c.h});
      });
    });
    return {domains: domains, leaves: leaves};
  }

  /* Draws the map into an <svg>. Returns a controller. */
  function render(svg, topology, opts) {
    opts = opts || {};
    var width = opts.width || 1200, height = opts.height || 800;
    var box = {x: 0, y: 0, w: width, h: height};
    svg.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
    svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    var placed = layout(topology.root, width, height, opts);
    var entry = {}, dead = {}, byId = {}, tiles = {};
    (topology.entryPoints || []).forEach(function (id) { entry[id] = true; });
    (topology.deadEnds || []).forEach(function (id) { dead[id] = true; });

    var gDomains = el('g', {'class': 'domains'}), gLeaves = el('g', {'class': 'leaves'}), gEdges = el('g', {'class': 'edges'});
    svg.appendChild(gDomains); svg.appendChild(gLeaves); svg.appendChild(gEdges);

    placed.domains.forEach(function (d) {
      var g = el('g', {'class': 'domain', 'data-id': d.node.id});
      g.appendChild(el('rect', {x: d.x + 0.5, y: d.y + 0.5, width: Math.max(0, d.w - 1), height: Math.max(0, d.h - 1), rx: 4}));
      if (d.w > 40) g.appendChild(el('text', {x: d.x + 6, y: d.y + 13, 'class': 'domain-label'}, clip(d.node.name, d.w / 7)));
      g.addEventListener('click', function (event) { if (opts.onDomain) opts.onDomain(d.node, event); });
      gDomains.appendChild(g);
    });
    placed.leaves.forEach(function (l) {
      byId[l.node.id] = l;
      var cls = 'tile kind-' + (l.node.kind || 'module') + (dead[l.node.id] ? ' dead' : '') + (entry[l.node.id] ? ' entry' : '');
      var g = el('g', {'class': cls, 'data-id': l.node.id, tabindex: '0', role: 'button'});
      var title = el('title', null, l.node.name + (l.node.file ? '\n' + l.node.file : ''));
      g.appendChild(title);
      g.appendChild(el('rect', {x: l.x + 0.5, y: l.y + 0.5, width: Math.max(0, l.w - 1), height: Math.max(0, l.h - 1), rx: 2}));
      if (l.w > 36 && l.h > 14) g.appendChild(el('text', {x: l.x + 4, y: l.y + 12, 'class': 'tile-label'}, (entry[l.node.id] ? '▶ ' : '') + clip(l.node.name, l.w / 6.5)));
      g.addEventListener('click', function (event) { event.stopPropagation(); if (opts.onSelect) opts.onSelect(l.node); });
      g.addEventListener('keydown', function (event) { if (event.key === 'Enter' && opts.onSelect) opts.onSelect(l.node); });
      tiles[l.node.id] = g;
      gLeaves.appendChild(g);
    });

    var edgeKinds = {call: true, dispatch: true, read: true, write: true}, focus = null;
    function center(l) { return [l.x + l.w / 2, l.y + l.h / 2]; }
    function drawEdges() {
      while (gEdges.firstChild) gEdges.removeChild(gEdges.firstChild);
      (topology.edges || []).forEach(function (e) {
        if (!edgeKinds[e.kind]) return;
        if (focus && e.source !== focus && e.target !== focus) return;
        var a = byId[e.source], b = byId[e.target];
        if (!a || !b || a === b) return;
        var p = center(a), q = center(b), mx = (p[0] + q[0]) / 2, my = (p[1] + q[1]) / 2;
        var dx = q[0] - p[0], dy = q[1] - p[1], bend = 0.18;
        var path = 'M' + p[0] + ',' + p[1] + ' Q' + (mx - dy * bend) + ',' + (my + dx * bend) + ' ' + q[0] + ',' + q[1];
        gEdges.appendChild(el('path', {d: path, 'class': 'edge edge-' + e.kind + (focus ? ' focus' : '')}));
      });
    }
    drawEdges();

    function setViewBox(b) { box = b; svg.setAttribute('viewBox', b.x + ' ' + b.y + ' ' + b.w + ' ' + b.h); }

    return {
      tiles: tiles,
      setEdgeKinds: function (kinds) { edgeKinds = kinds; drawEdges(); },
      focus: function (id) {
        focus = id || null;
        Object.keys(tiles).forEach(function (k) { tiles[k].classList.toggle('selected', k === focus); });
        drawEdges();
      },
      highlight: function (ids) {
        var set = {};
        (ids || []).forEach(function (id) { set[id] = true; });
        Object.keys(tiles).forEach(function (k) {
          tiles[k].classList.toggle('lit', !!set[k]);
          tiles[k].classList.toggle('dim', !!ids && ids.length > 0 && !set[k]);
        });
      },
      flash: function (id, kind) {
        var tile = tiles[id];
        if (!tile) return;
        tile.classList.remove('flash-read', 'flash-write');
        void tile.getBBox();
        tile.classList.add(kind === 'write' ? 'flash-write' : 'flash-read');
        setTimeout(function () { tile.classList.remove('flash-read', 'flash-write'); }, 4000);
      },
      setClass: function (id, cls, on) { if (tiles[id]) tiles[id].classList.toggle(cls, on); },
      zoomTo: function (domainId) {
        if (!domainId) { setViewBox({x: 0, y: 0, w: width, h: height}); return; }
        var d = placed.domains.filter(function (x) { return x.node.id === domainId; })[0];
        if (d) setViewBox({x: d.x - 4, y: d.y - 4, w: d.w + 8, h: d.h + 8});
      },
      domainOf: function (id) { return byId[id] ? byId[id].domain : null; },
      leaf: function (id) { return byId[id] ? byId[id].node : null; }
    };
  }

  function clip(text, chars) {
    text = String(text == null ? '' : text);
    var max = Math.max(1, Math.floor(chars));
    return text.length > max ? text.slice(0, Math.max(1, max - 1)) + '…' : text;
  }

  global.ModernizeMap = {layout: layout, render: render, squarify: squarify};
})(window);
