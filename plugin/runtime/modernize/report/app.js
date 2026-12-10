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

  function overview(tab) {
    var done = data.stages.filter(function (s) { return s.done; }).length;
    var parts = [
      h('section', {'class': 'card'}, [
        h('h2', null, [L.steps + ' (' + done + ' / ' + data.stages.length + ')']),
        h('ol', {'class': 'steps'}, data.stages.map(function (s) {
          return h('li', {'class': s.done ? 'done' : 'todo'}, [h('span', {'class': 'mark'}, [s.done ? '✓' : '・']), s.label + ' ', h('code', null, [s.artifact]), ' ', h('span', {'class': 'state'}, [s.done ? L.done : L.missing])]);
        }))
      ])
    ];
    tab.docs.forEach(function (d) { parts.push(doc(d)); });
    parts.push(h('section', {'class': 'card'}, [
      h('h2', null, [L.files]),
      data.found.length ? h('div', {'class': 'table'}, [h('table', null, [
        h('thead', null, [h('tr', null, [h('th', null, [L.file]), h('th', null, [L.size]), h('th', null, [L.modified])])]),
        h('tbody', null, data.found.map(function (f) { return h('tr', null, [h('td', null, [h('code', null, [f.name])]), h('td', null, [size(f.size)]), h('td', null, [f.modified])]); }))
      ])]) : h('p', {'class': 'muted'}, [L.empty])
    ]));
    if (data.notes.length) {
      parts.push(h('section', {'class': 'card notes'}, [h('h2', null, [L.notes]), h('ul', null, data.notes.map(function (n) { return h('li', null, [n]); }))]));
    }
    return parts;
  }

  function doc(d) {
    return h('section', {'class': 'card doc'}, [
      h('div', {'class': 'doc-head'}, [h('code', null, [d.name]), h('span', {'class': 'muted'}, [L.modified + ': ' + d.modified])]),
      h('div', {'class': 'md'}, markdown(d.text))
    ]);
  }

  var app = document.getElementById('app');
  app.appendChild(h('header', null, [
    h('h1', null, [L.title + ' — ' + data.system]),
    data.goal ? h('p', {'class': 'goal'}, [L.goal + ': ' + data.goal]) : null,
    h('p', {'class': 'muted'}, [L.generated + ': ' + data.generated])
  ]));
  app.appendChild(h('section', {'class': 'next'}, [
    h('div', {'class': 'next-label'}, [L.next]),
    h('div', {'class': 'next-command'}, [h('code', null, [data.next.command]), copyButton(data.next.command)]),
    h('p', null, [L.reason + ': ' + data.next.reason])
  ]));

  var nav = h('nav', {role: 'tablist'}), panels = h('div');
  data.tabs.forEach(function (tab, index) {
    var button = h('button', {type: 'button', role: 'tab', id: 'tab-' + tab.id, 'aria-selected': index === 0 ? 'true' : 'false'}, [tab.label]);
    var panel = h('div', {role: 'tabpanel', 'aria-labelledby': 'tab-' + tab.id, hidden: index === 0 ? null : 'hidden'},
      tab.id === 'overview' ? overview(tab) : (tab.docs.length ? tab.docs.map(doc) : [h('p', {'class': 'muted'}, [L.no_docs])]));
    button.addEventListener('click', function () {
      Array.prototype.forEach.call(nav.children, function (b) { b.setAttribute('aria-selected', b === button ? 'true' : 'false'); });
      Array.prototype.forEach.call(panels.children, function (p) { if (p === panel) p.removeAttribute('hidden'); else p.setAttribute('hidden', 'hidden'); });
    });
    nav.appendChild(button);
    panels.appendChild(panel);
  });
  app.appendChild(nav);
  app.appendChild(panels);
})();
