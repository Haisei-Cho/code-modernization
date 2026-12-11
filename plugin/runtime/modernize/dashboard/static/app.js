(function () {
  'use strict';
  /* Text from the workspace reaches the page through textContent / createTextNode only. */
  var params = new URLSearchParams(location.search);
  var HOSTS = ['cli', 'vscode'];
  var store = {
    get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  };
  var host = params.get('host') || store.get('modernize.host') || 'cli';
  if (HOSTS.indexOf(host) < 0) host = 'cli';
  var system = params.get('system') || store.get('modernize.system') || '';
  var lastSignature = null, lastHost = null, lastSystem = null, offline = false, data = null;
  var openedFromUrl = false;
  var estate = null, estateSignature = null, mapControl = null, lastEvent = 0, recent = [];
  var app = document.getElementById('app');

  function h(tag, attrs, kids) {
    var el = document.createElement(tag), k;
    for (k in attrs || {}) if (attrs[k] != null && !/^on/i.test(k)) el.setAttribute(k, attrs[k]);
    (kids || []).forEach(function (kid) {
      if (kid != null) el.appendChild(typeof kid === 'string' ? document.createTextNode(kid) : kid);
    });
    return el;
  }

  function copyButton(text, L) {
    var button = h('button', {type: 'button', 'class': 'copy'}, [L.copy]);
    button.addEventListener('click', function () {
      var done = function () { button.textContent = L.copied; setTimeout(function () { button.textContent = L.copy; }, 1500); };
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, function () {});
    });
    return button;
  }

  function hostToggle(L) {
    var group = h('div', {'class': 'toggle', role: 'group', 'aria-label': L.host});
    [['cli', 'Copilot CLI'], ['vscode', 'VS Code']].forEach(function (pair) {
      var b = h('button', {type: 'button', 'aria-pressed': pair[0] === host ? 'true' : 'false'}, [pair[1]]);
      b.addEventListener('click', function () { host = pair[0]; store.set('modernize.host', host); render(); });
      group.appendChild(b);
    });
    return group;
  }

  function systemPicker(L) {
    if (!data.systems || data.systems.length < 2) return null;
    var select = h('select', {'aria-label': L.choose});
    data.systems.forEach(function (name) {
      var option = h('option', {value: name}, [name]);
      if (name === data.system) option.selected = true;
      select.appendChild(option);
    });
    if (!data.system) select.insertBefore(h('option', {value: '', selected: 'selected'}, [L.choose]), select.firstChild);
    select.addEventListener('change', function () { system = select.value; store.set('modernize.system', system); poll(true); });
    return select;
  }

  var SVG = 'http://www.w3.org/2000/svg';
  function s(tag, attrs, kids) {
    var el = document.createElementNS(SVG, tag), k;
    for (k in attrs || {}) el.setAttribute(k, attrs[k]);
    (kids || []).forEach(function (kid) { if (kid) el.appendChild(kid); });
    return el;
  }

  /* Widths go through the CSSOM: the policy forbids style attributes, not this. */
  function widthOf(el, pct) { el.style.width = Math.max(0, Math.min(100, pct)) + '%'; return el; }

  function card(title, meta, kids, cls) {
    return h('section', {'class': 'card' + (cls ? ' ' + cls : '')}, [
      h('div', {'class': 'card-head'}, [h('h2', null, [title]), meta || null])
    ].concat(kids));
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

  function render() {
    if (!data) return;
    var L = data.labels;
    var command = (data.next.commands && data.next.commands[host]) || data.next.command;
    var done = data.stages.filter(function (st) { return st.done; }).length;
    app.textContent = '';
    app.appendChild(h('header', {'class': 'topbar'}, [h('div', {'class': 'topbar-inner'}, [
      h('div', {'class': 'brand'}, [logo(), h('div', null, [
        h('div', {'class': 'brand-name'}, ['code-modernization']), h('div', {'class': 'brand-sub'}, [L.title])])]),
      h('div', {'class': 'topbar-actions'}, [
        offline ? null : h('span', {'class': 'live', role: 'status'}, [h('span', {'class': 'live-dot', 'aria-hidden': 'true'}), L.live]),
        hostToggle(L)])
    ])]));
    var wrap = h('div', {'class': 'wrap'});
    app.appendChild(wrap);
    if (offline) wrap.appendChild(h('div', {'class': 'banner', role: 'alert'}, [L.offline]));

    wrap.appendChild(h('section', {'class': 'hero'}, [
      h('div', {'class': 'hero-main'}, [
        h('div', {'class': 'eyebrow'}, [L.system]),
        h('div', {'class': 'hero-title'}, [
          data.system ? h('h1', null, [data.system]) : h('h1', {'class': 'placeholder'}, [L.no_system]),
          systemPicker(L)]),
        h('div', {'class': 'hero-meta'}, [
          data.goalLabel ? h('span', {'class': 'goal'}, [h('span', {'class': 'goal-key'}, [L.goal]), data.goalLabel]) : null,
          h('span', {'class': 'path', title: data.workspace}, [data.workspace])])
      ]),
      ring(done, data.stages.length)
    ]));

    wrap.appendChild(h('section', {'class': 'next', 'aria-live': 'polite'}, [
      h('div', {'class': 'next-label'}, [L.next]),
      h('div', {'class': 'next-command'}, [h('span', {'class': 'prompt', 'aria-hidden': 'true'}, ['❯']),
        h('code', null, [command]), copyButton(command, L)]),
      h('p', {'class': 'next-reason'}, [h('span', {'class': 'reason-key'}, [L.reason]), data.next.reason])
    ]));

    var main = h('div', {'class': 'col-main'});
    var side = h('div', {'class': 'col-side'});
    wrap.appendChild(h('div', {'class': 'grid'}, [main, side]));
    if (data.brief && (data.brief.state === 'unsigned' || data.brief.state === 'changed')) main.appendChild(signCard(L));
    if (data.modules && data.modules.length) main.appendChild(modulesCard(L));
    main.appendChild(mapCard(L));
    side.appendChild(stepsCard(L, done));
    if (window.ModernizeReview && data.system) side.appendChild(ModernizeReview.launcher(data.system, function () { poll(true); }));
    if (data.report) side.appendChild(card(L.report, null, [h('div', {'class': 'report'}, [h('code', null, [data.report]), copyButton(data.report, L)])]));
    side.appendChild(activityCard(L));
  }

  function stepsCard(L, done) {
    var current = -1;
    data.stages.some(function (st, i) { if (!st.done) { current = i; return true; } return false; });
    return card(L.steps, h('span', {'class': 'count'}, [done + ' / ' + data.stages.length]), [
      h('ol', {'class': 'stepper'}, data.stages.map(function (st, i) {
        return h('li', {'class': st.done ? 'done' : i === current ? 'current' : 'todo'}, [
          h('span', {'class': 'node', 'aria-hidden': 'true'}, [st.done ? '✓' : String(i + 1)]),
          h('div', {'class': 'step-body'}, [h('div', {'class': 'step-label'}, [st.label]), h('code', null, [st.artifact])]),
          h('span', {'class': 'pill ' + (st.done ? 'ok' : i === current ? 'accent' : 'muted')}, [st.done ? L.done : L.missing])
        ]);
      }))
    ]);
  }

  function verdictChip(L, m) {
    if (!m.verdict) return h('span', {'class': 'pill muted'}, [L.not_verified]);
    var cls = m.verdict === 'PROVEN' ? 'ok' : m.verdict === 'NOT PROVEN' ? 'bad' : 'warn';
    return h('div', {'class': 'verdict-cell'}, [
      h('span', {'class': 'pill dot ' + cls, title: m.reason || ''}, [m.verdict]),
      m.changed ? h('span', {'class': 'pill warn outline'}, [L.changed_since]) : null,
      m.reason && m.verdict !== 'PROVEN' ? h('div', {'class': 'reason-line'}, [m.reason]) : null
    ]);
  }

  /* The modules of the brief: phase, state, and the test results the runners left. */
  function modulesCard(L) {
    var built = data.modules.filter(function (m) { return m.state === 'built'; }).length;
    var rows = data.modules.map(function (m) {
      var t = m.tests || {}, bad = (t.failures || 0) + (t.errors || 0);
      var tests = t.total ? h('div', {'class': 'tests' + (bad ? ' red' : '')}, [
        h('div', {'class': 'mini'}, [widthOf(h('span'), 100 * t.passed / t.total)]),
        h('span', null, [t.passed + ' / ' + t.total + (bad ? '  ✗' + bad : '')])]) : h('span', {'class': 'dim'}, ['—']);
      return h('tr', {'class': 'module-' + m.state}, [
        h('td', null, [h('span', {'class': 'phase'}, [String(m.phase)])]),
        h('td', null, [h('code', null, [m.module])]),
        h('td', null, [h('span', {'class': 'pill dot state-' + m.state}, [L['state_' + m.state] || m.state])]),
        h('td', null, [tests]),
        h('td', null, [m.state === 'built' ? verdictChip(L, m) : h('span', {'class': 'dim'}, ['—'])])
      ]);
    });
    return card(L.modules, h('span', {'class': 'count'}, [L.state_built + ' ' + built + ' / ' + data.modules.length]), [
      h('div', {'class': 'table'}, [h('table', null, [
        h('thead', null, [h('tr', null, [h('th', null, [L.phase]), h('th', null, [L.modules]), h('th', null, ['']),
          h('th', null, [L.tests]), h('th', null, [L.verdict])])]),
        h('tbody', null, rows)
      ])])]);
  }

  /* The approval of the brief: a name and a scope, recorded against the brief's current text. */
  var signToken = null;
  function signCard(L) {
    var name = h('input', {type: 'text', maxlength: '80', 'aria-label': L.sign_name, placeholder: L.sign_name});
    var scope = 'phase1';
    var radios = h('div', {'class': 'toggle', role: 'radiogroup'}, [['phase1', L.sign_phase1], ['full', L.sign_full]].map(function (pair) {
      var b = h('button', {type: 'button', role: 'radio', 'aria-checked': pair[0] === scope ? 'true' : 'false', 'aria-pressed': pair[0] === scope ? 'true' : 'false'}, [pair[1]]);
      b.addEventListener('click', function () {
        scope = pair[0];
        Array.prototype.forEach.call(radios.children, function (x) {
          var on = x === b;
          x.setAttribute('aria-checked', on ? 'true' : 'false');
          x.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
      });
      return b;
    }));
    var message = h('p', {'class': 'offline', role: 'alert'});
    var button = h('button', {type: 'button', 'class': 'primary'}, [L.sign_button]);
    button.addEventListener('click', function () {
      var token = signToken ? Promise.resolve(signToken) : fetch('/api/token', {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (b) { signToken = b.token; return b.token; });
      token.then(function (tok) {
        return fetch('/api/sign', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Modernize-Token': tok},
          body: JSON.stringify({system: data.system, name: name.value, covers: scope})});
      }).then(function (r) { return r.json().then(function (b) { if (!r.ok) throw new Error(b.error || r.status); }); })
        .then(function () { poll(true); })
        .catch(function (e) { message.textContent = String(e.message || e); });
    });
    return card(L.sign_title, null, [
      h('p', {'class': 'lead'}, [data.brief.state === 'changed' ? L.sign_changed : L.sign_unsigned]),
      h('div', {'class': 'sign-row'}, [name, radios, button]),
      h('p', {'class': 'note'}, [L.sign_note]),
      message
    ], 'sign');
  }

  function mapCard(L) {
    var section = card(L.map, null, []);
    if (!estate || estate.mode === 'empty' || !estate.root) {
      section.appendChild(h('p', {'class': 'empty'}, [L.map_empty]));
      return section;
    }
    section.appendChild(h('p', {'class': 'note'}, [L['map_' + estate.mode] || '']));
    var svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('id', 'map');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', L.map);
    section.appendChild(h('div', {'class': 'map-frame'}, [svg]));
    mapControl = ModernizeMap.render(svg, estate, {width: 1000, height: 420, otherLabel: L.other});
    section.appendChild(h('div', {'class': 'legend'}, [
      h('span', null, [h('span', {'class': 'sw read'}), L.read]),
      h('span', null, [h('span', {'class': 'sw write'}), L.write]),
      estate.mode === 'topology' ? h('span', null, [h('span', {'class': 'sw entry'}), L.entry]) : null,
      estate.mode === 'topology' ? h('span', null, [h('span', {'class': 'sw dead'}), L.dead]) : null
    ]));
    return section;
  }

  function activityCard(L) {
    var section = card(L.activity, null, []);
    if (!recent.length) {
      section.appendChild(h('p', {'class': 'empty'}, [L.no_activity]));
      return section;
    }
    section.appendChild(h('ul', {'class': 'feed'}, recent.slice().reverse().map(function (e) {
      var time = new Date(e.t * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
      var name = e.path.split('/').pop();
      return h('li', {'class': 'kind-' + e.kind}, [
        h('span', {'class': 'feed-dot', 'aria-hidden': 'true'}),
        h('div', {'class': 'feed-body'}, [
          h('div', {'class': 'feed-top'}, [
            h('span', {'class': 'feed-kind'}, [e.kind === 'write' ? L.write : L.read]),
            h('span', {'class': 'feed-name', title: e.path}, [name]),
            e.xray ? h('span', {'class': 'xray', title: L.xray_hint}, ['x-ray']) : null,
            h('time', null, [time])]),
          h('code', {'class': 'feed-path', title: e.path}, [e.path])])
      ]);
    })));
    return section;
  }

  function loadMap(signature) {
    if (signature === estateSignature) return;
    estateSignature = signature;
    var query = new URLSearchParams();
    if (system) query.set('system', system);
    fetch('/api/map?' + query.toString(), {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (next) {
      estate = next;
      render();
    }).catch(function () {});
  }

  function pollActivity() {
    var query = new URLSearchParams({after: String(lastEvent)});
    if (system) query.set('system', system);
    fetch('/api/activity?' + query.toString(), {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (answer) {
      var events = answer.events || [];
      if (!lastEvent) { lastEvent = answer.now || 0; recent = events.slice(-8); if (events.length) render(); return; }
      if (!events.length) return;
      events.forEach(function (e) { lastEvent = Math.max(lastEvent, e.t); recent.push(e); });
      recent = recent.slice(-8);
      render();
      events.forEach(function (e) { if (mapControl && e.leaf) mapControl.flash(e.leaf, e.kind); });
    }).catch(function () {});
  }

  function poll(force) {
    var query = new URLSearchParams({host: host});
    if (system) query.set('system', system);
    fetch('/api/state?' + query.toString(), {cache: 'no-store'}).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (next) {
      var changed = force || offline || next.signature !== lastSignature || host !== lastHost || system !== lastSystem;
      offline = false; lastSignature = next.signature; lastHost = host; lastSystem = system; data = next;
      if (changed && !(window.ModernizeReview && ModernizeReview.isOpen())) render();
      if (params.get('review') && window.ModernizeReview && !openedFromUrl && data.system) {
        openedFromUrl = true;
        ModernizeReview.open(data.system, params.get('review'), function () { poll(true); });
      }
      loadMap(next.signature + '|' + (next.system || ''));
    }).catch(function () {
      if (!offline) { offline = true; render(); }
    });
  }

  poll(true);
  setInterval(poll, 2000);
  pollActivity();
  setInterval(pollActivity, 1500);
})();
