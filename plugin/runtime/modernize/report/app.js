(function () {
  'use strict';
  /* Everything from the workspace reaches the page through textContent / createTextNode only. */
  var data = JSON.parse(document.getElementById('report-data').textContent);
  var L = data.labels;

  function h(tag, attrs, kids) {
    var el = document.createElement(tag), k;
    for (k in attrs || {}) {
      if (attrs[k] != null && !/^on/i.test(k)) el.setAttribute(k, attrs[k]);
    }
    (kids || []).forEach(function (kid) {
      if (kid != null) el.appendChild(typeof kid === 'string' ? document.createTextNode(kid) : kid);
    });
    return el;
  }

  /* ---------------------------------------------------------------- links */
  function safeUrl(raw) {
    var u = String(raw).replace(/[\u0000-\u0020\u007f-\u00a0\u2000-\u200f\u2028\u2029\ufeff]/g, '');
    if (!u || u.length > 2000 || /^[\/\\]/.test(u) || /&#|&[a-z][a-z0-9]*;/i.test(u)) return null;
    if (u.charAt(0) === '#' || /^(?:https?:|mailto:)/i.test(u)) return u;
    if (/^[^\/?#]*:/.test(u)) return null; /* javascript:, data:, file:, C:\ ... */
    return u;
  }

  /* ---------------------------------------------------------------- inline markdown */
  var INLINE = [
    {re: /`([^`\n]+)`/y, make: function (m) { return h('code', null, [m[1]]); }},
    {re: /\*\*([^*\n]+?)\*\*/y, make: function (m) { return h('strong', null, inline(m[1])); }},
    {re: /\*([^*\s][^*\n]*?)\*/y, make: function (m) { return h('em', null, inline(m[1])); }},
    {re: /\[([^\]\n]{0,300})\]\(([^)\s]{1,1500})\)/y, make: function (m) {
      var u = safeUrl(m[2]);
      if (!u) return document.createTextNode(m[0]);
      var external = /^https?:/i.test(u);
      return h('a', {href: u, target: external ? '_blank' : null, rel: external ? 'noopener noreferrer' : null}, inline(m[1]));
    }}
  ];

  function inline(text) {
    var out = [], buf = '', i = 0, j, m;
    text = String(text).slice(0, 20000);
    outer:
    while (i < text.length) {
      if (text.charAt(i) === '\\' && /[!-\/:-@\[-`{-~]/.test(text.charAt(i + 1))) { buf += text.charAt(i + 1); i += 2; continue; }
      for (j = 0; j < INLINE.length; j++) {
        INLINE[j].re.lastIndex = i;
        m = INLINE[j].re.exec(text);
        if (m) {
          if (buf) { out.push(buf); buf = ''; }
          out.push(INLINE[j].make(m));
          i += m[0].length;
          continue outer;
        }
      }
      buf += text.charAt(i++);
    }
    if (buf) out.push(buf);
    return out;
  }

  /* ---------------------------------------------------------------- block markdown */
  function cells(line) {
    return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(function (c) { return c.trim(); });
  }

  function markdown(text) {
    var lines = String(text).replace(/\r\n?/g, '\n').split('\n'), out = [], i = 0, m, buf, fence, list, ordered;
    while (i < lines.length) {
      var line = lines[i];
      if ((m = /^ {0,3}(`{3,}|~{3,})\s*([\w-]*)/.exec(line))) {
        fence = m[1]; buf = []; i++;
        while (i < lines.length && lines[i].trim().indexOf(fence) !== 0) buf.push(lines[i++]);
        i++;
        out.push(h('pre', null, [h('code', m[2] ? {'data-lang': m[2]} : null, [buf.join('\n')])]));
        continue;
      }
      if ((m = /^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line))) {
        out.push(h('h' + Math.min(6, m[1].length + 1), null, inline(m[2])));
        i++; continue;
      }
      if (/^ {0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { out.push(h('hr')); i++; continue; }
      if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
        var head = cells(line), rows = [];
        i += 2;
        while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(cells(lines[i++]));
        out.push(h('div', {'class': 'table'}, [h('table', null, [
          h('thead', null, [h('tr', null, head.map(function (c) { return h('th', null, inline(c)); }))]),
          h('tbody', null, rows.map(function (r) { return h('tr', null, r.map(function (c) { return h('td', null, inline(c)); })); }))
        ])]));
        continue;
      }
      if (/^\s*>/.test(line)) {
        buf = [];
        while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ''));
        out.push(h('blockquote', null, markdown(buf.join('\n'))));
        continue;
      }
      if ((m = /^\s*([-*+]|\d+[.)])\s+/.exec(line))) {
        ordered = /\d/.test(m[1]);
        list = h(ordered ? 'ol' : 'ul');
        while (i < lines.length && (m = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(lines[i]))) {
          var item = m[2], box = /^\[([ xX])\]\s+(.*)$/.exec(item);
          i++;
          while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) item += ' ' + lines[i++].trim();
          box = /^\[([ xX])\]\s+(.*)$/.exec(item);
          list.appendChild(box ? h('li', {'class': 'task'}, [box[1] === ' ' ? '☐ ' : '☑ '].concat(inline(box[2]))) : h('li', null, inline(item)));
        }
        out.push(list);
        continue;
      }
      if (!line.trim()) { i++; continue; }
      buf = [];
      while (i < lines.length && lines[i].trim() && !/^ {0,3}(#{1,6}\s|`{3,}|~{3,}|>|\s*[-*+]\s|\s*\d+[.)]\s|\s*\|)/.test(lines[i])) buf.push(lines[i++].trim());
      if (!buf.length) buf.push(lines[i++].trim());
      out.push(h('p', null, inline(buf.join(' '))));
    }
    return out;
  }

  /* ---------------------------------------------------------------- page */
  function size(n) {
    return n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
  }

  function copyButton(text) {
    var button = h('button', {type: 'button', 'class': 'copy'}, [L.copy]);
    button.addEventListener('click', function () {
      var done = function () { button.textContent = L.copied; setTimeout(function () { button.textContent = L.copy; }, 1500); };
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, function () {});
    });
    return button;
  }

  var SVG = 'http://www.w3.org/2000/svg';
  function s(tag, attrs, kids) {
    var el = document.createElementNS(SVG, tag), k;
    for (k in attrs || {}) el.setAttribute(k, attrs[k]);
    (kids || []).forEach(function (kid) { if (kid) el.appendChild(kid); });
    return el;
  }

  function logo() {
    return s('svg', {'class': 'logo', viewBox: '0 0 32 32', 'aria-hidden': 'true'}, [
      s('defs', null, [s('linearGradient', {id: 'lg', x1: '0', y1: '0', x2: '1', y2: '1'}, [
        s('stop', {offset: '0', 'stop-color': '#6366f1'}), s('stop', {offset: '1', 'stop-color': '#06b6d4'})])]),
      s('rect', {x: '1', y: '1', width: '30', height: '30', rx: '8', fill: 'url(#lg)'}),
      s('path', {d: 'M9 11h7M9 16h5M9 21h7', stroke: '#fff', 'stroke-opacity': '0.55', 'stroke-width': '2.2', 'stroke-linecap': 'round', fill: 'none'}),
      s('path', {d: 'M19 11l4 5-4 5', stroke: '#fff', 'stroke-width': '2.4', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none'})
    ]);
  }

  function ring(done, total) {
    var r = 34, c = 2 * Math.PI * r, pct = total ? done / total : 0;
    return h('div', {'class': 'ring', role: 'img', 'aria-label': done + ' / ' + total}, [
      s('svg', {viewBox: '0 0 84 84', 'aria-hidden': 'true'}, [
        s('circle', {'class': 'ring-track', cx: '42', cy: '42', r: String(r)}),
        s('circle', {'class': 'ring-fill', cx: '42', cy: '42', r: String(r), 'stroke-dasharray': (c * pct) + ' ' + c,
                     transform: 'rotate(-90 42 42)'})
      ]),
      h('div', {'class': 'ring-text'}, [h('strong', null, [Math.round(pct * 100) + '%']), h('span', null, [done + ' / ' + total])])
    ]);
  }

  function card(title, meta, kids, cls) {
    return h('section', {'class': 'card' + (cls ? ' ' + cls : '')}, [
      h('div', {'class': 'card-head'}, [h('h2', null, [title]), meta || null])
    ].concat(kids));
  }

  function overview(tab) {
    var done = data.stages.filter(function (st) { return st.done; }).length, current = -1;
    data.stages.some(function (st, i) { if (!st.done) { current = i; return true; } return false; });
    var side = [
      card(L.steps, h('span', {'class': 'count'}, [done + ' / ' + data.stages.length]), [
        h('ol', {'class': 'stepper'}, data.stages.map(function (st, i) {
          return h('li', {'class': st.done ? 'done' : i === current ? 'current' : 'todo'}, [
            h('span', {'class': 'node', 'aria-hidden': 'true'}, [st.done ? '✓' : String(i + 1)]),
            h('div', {'class': 'step-body'}, [h('div', {'class': 'step-label'}, [st.label]), h('code', null, [st.artifact])]),
            h('span', {'class': 'pill ' + (st.done ? 'ok' : i === current ? 'accent' : 'muted')}, [st.done ? L.done : L.missing])
          ]);
        }))
      ]),
      card(L.files, h('span', {'class': 'count'}, [String(data.found.length)]), [
        data.found.length ? h('ul', {'class': 'files'}, data.found.map(function (f) {
          return h('li', null, [h('code', null, [f.name]), h('span', {'class': 'file-meta'}, [size(f.size) + ' · ' + f.modified])]);
        })) : h('p', {'class': 'empty'}, [L.empty])
      ])
    ];
    if (data.notes.length) {
      side.push(card(L.notes, null, [h('ul', {'class': 'notes-list'}, data.notes.map(function (n) { return h('li', null, [n]); }))], 'notes'));
    }
    var main = tab.docs.length ? tab.docs.map(doc) : [h('p', {'class': 'empty'}, [L.no_docs])];
    return [h('div', {'class': 'grid'}, [h('div', {'class': 'col-main'}, main), h('div', {'class': 'col-side'}, side)])];
  }

  function doc(d) {
    return h('article', {'class': 'card doc'}, [
      h('div', {'class': 'doc-head'}, [
        h('span', {'class': 'doc-name'}, [h('span', {'class': 'doc-icon', 'aria-hidden': 'true'}, ['MD']), d.name]),
        h('span', {'class': 'doc-date'}, [L.modified + ' ' + d.modified])]),
      h('div', {'class': 'md'}, markdown(d.text))
    ]);
  }

  var app = document.getElementById('app');
  var done = data.stages.filter(function (st) { return st.done; }).length;
  document.body.insertBefore(h('header', {'class': 'topbar'}, [h('div', {'class': 'topbar-inner'}, [
    h('div', {'class': 'brand'}, [logo(), h('div', null, [
      h('div', {'class': 'brand-name'}, ['code-modernization']), h('div', {'class': 'brand-sub'}, [L.title])])]),
    h('div', {'class': 'generated'}, [L.generated + ' ' + data.generated])
  ])]), app);
  app.appendChild(h('section', {'class': 'hero'}, [
    h('div', {'class': 'hero-main'}, [
      h('div', {'class': 'eyebrow'}, [L.title]),
      h('h1', null, [data.system]),
      data.goal ? h('div', {'class': 'hero-meta'}, [h('span', {'class': 'goal'}, [h('span', {'class': 'goal-key'}, [L.goal]), data.goal])]) : null
    ]),
    ring(done, data.stages.length)
  ]));
  app.appendChild(h('section', {'class': 'next'}, [
    h('div', {'class': 'next-label'}, [L.next]),
    h('div', {'class': 'next-command'}, [h('span', {'class': 'prompt', 'aria-hidden': 'true'}, ['❯']),
      h('code', null, [data.next.command]), copyButton(data.next.command)]),
    h('p', {'class': 'next-reason'}, [h('span', {'class': 'reason-key'}, [L.reason]), data.next.reason])
  ]));

  var nav = h('nav', {role: 'tablist', 'class': 'tabs'}), panels = h('div', {'class': 'panels'});
  data.tabs.forEach(function (tab, index) {
    var button = h('button', {type: 'button', role: 'tab', id: 'tab-' + tab.id, 'aria-selected': index === 0 ? 'true' : 'false'}, [tab.label]);
    var panel = h('div', {role: 'tabpanel', 'aria-labelledby': 'tab-' + tab.id, hidden: index === 0 ? null : 'hidden'},
      tab.id === 'overview' ? overview(tab) : (tab.docs.length ? tab.docs.map(doc) : [h('p', {'class': 'empty'}, [L.no_docs])]));
    button.addEventListener('click', function () {
      Array.prototype.forEach.call(nav.children, function (b) { b.setAttribute('aria-selected', b === button ? 'true' : 'false'); });
      Array.prototype.forEach.call(panels.children, function (p) { if (p === panel) p.removeAttribute('hidden'); else p.setAttribute('hidden', 'hidden'); });
    });
    nav.appendChild(button);
    panels.appendChild(panel);
  });
  app.appendChild(h('div', {'class': 'tabs-bar'}, [nav]));
  app.appendChild(panels);
})();
