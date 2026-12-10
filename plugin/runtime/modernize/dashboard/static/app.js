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

  function render() {
    if (!data) return;
    var L = data.labels;
    var command = (data.next.commands && data.next.commands[host]) || data.next.command;
    var done = data.stages.filter(function (s) { return s.done; }).length;
    app.textContent = '';
    app.appendChild(h('header', null, [
      h('div', {'class': 'title-row'}, [h('h1', null, [L.title]), hostToggle(L)]),
      h('p', {'class': 'muted'}, [L.workspace + ': ' + data.workspace]),
      offline ? h('p', {'class': 'offline', role: 'status'}, [L.offline]) : null
    ]));
    app.appendChild(h('section', {'class': 'card system'}, [
      h('div', null, [h('span', {'class': 'muted'}, [L.system + ': ']), data.system ? h('strong', null, [data.system]) : h('span', null, [L.no_system])]),
      systemPicker(L),
      data.goalLabel ? h('div', null, [h('span', {'class': 'muted'}, [L.goal + ': ']), data.goalLabel]) : null
    ]));
    app.appendChild(h('section', {'class': 'next', 'aria-live': 'polite'}, [
      h('div', {'class': 'next-label'}, [L.next]),
      h('div', {'class': 'next-command'}, [h('code', null, [command]), copyButton(command, L)]),
      h('p', null, [L.reason + ': ' + data.next.reason])
    ]));
    app.appendChild(h('section', {'class': 'card'}, [
      h('h2', null, [L.steps + ' (' + done + ' / ' + data.stages.length + ')']),
      h('div', {'class': 'bar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': String(data.stages.length), 'aria-valuenow': String(done)},
        [h('div', {'class': 'bar-fill', style: null, 'data-pct': String(Math.round(100 * done / Math.max(1, data.stages.length)))})]),
      h('ol', {'class': 'steps'}, data.stages.map(function (s) {
        return h('li', {'class': s.done ? 'done' : 'todo'}, [
          h('span', {'class': 'mark', 'aria-hidden': 'true'}, [s.done ? '✓' : '・']),
          h('span', {'class': 'label'}, [s.label]), ' ', h('code', null, [s.artifact]), ' ',
          h('span', {'class': 'state'}, [s.done ? L.done : L.missing])
        ]);
      }))
    ]));
    if (data.report) {
      app.appendChild(h('section', {'class': 'card'}, [
        h('h2', null, [L.report]),
        h('div', {'class': 'next-command'}, [h('code', null, [data.report]), copyButton(data.report, L)])
      ]));
    }
    if (data.brief && (data.brief.state === 'unsigned' || data.brief.state === 'changed')) app.appendChild(signCard(L));
    if (window.ModernizeReview && data.system) app.appendChild(ModernizeReview.launcher(data.system, function () { poll(true); }));
    if (data.modules && data.modules.length) app.appendChild(modulesCard(L));
    app.appendChild(mapCard(L));
    app.appendChild(activityCard(L));
    var fill = app.querySelector('.bar-fill');
    if (fill) fill.style.width = fill.getAttribute('data-pct') + '%';
  }

  function verdictChip(L, m) {
    if (!m.verdict) return h('span', {'class': 'chip'}, [L.not_verified]);
    var cls = m.verdict === 'PROVEN' ? 'proven' : m.verdict === 'NOT PROVEN' ? 'not-proven' : 'partly';
    return h('span', null, [
      h('span', {'class': 'chip verdict-chip ' + cls, title: m.reason || ''}, [m.verdict]),
      m.changed ? h('span', {'class': 'chip changed'}, [L.changed_since]) : null,
      m.reason && m.verdict !== 'PROVEN' ? h('div', {'class': 'muted small'}, [m.reason]) : null
    ]);
  }

  /* The modules of the brief: phase, state, and the test results the runners left. */
  function modulesCard(L) {
    var rows = data.modules.map(function (m) {
      var t = m.tests || {};
      var tests = t.total ? (t.passed + ' / ' + t.total + (t.failures + t.errors ? ' ✗' + (t.failures + t.errors) : '')) : '-';
      return h('tr', {'class': 'module-' + m.state}, [
        h('td', null, [String(m.phase)]), h('td', null, [h('code', null, [m.module])]),
        h('td', null, [h('span', {'class': 'chip state-' + m.state}, [L['state_' + m.state] || m.state])]),
        h('td', {'class': t.total && !t.green ? 'red' : null}, [tests]),
        h('td', null, [m.state === 'built' ? verdictChip(L, m) : ''])
      ]);
    });
    return h('section', {'class': 'card'}, [h('h2', null, [L.modules]), h('div', {'class': 'table'}, [h('table', null, [
      h('thead', null, [h('tr', null, [h('th', null, [L.phase]), h('th', null, [L.modules]), h('th', null, ['']), h('th', null, [L.tests]), h('th', null, [L.verdict])])]),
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
    return h('section', {'class': 'card sign'}, [
      h('h2', null, [L.sign_title]),
      h('p', null, [data.brief.state === 'changed' ? L.sign_changed : L.sign_unsigned]),
      h('div', {'class': 'sign-row'}, [name, radios, button]),
      h('p', {'class': 'muted small'}, [L.sign_note]),
      message
    ]);
  }

  function mapCard(L) {
    var card = h('section', {'class': 'card'}, [h('h2', null, [L.map])]);
    if (!estate || estate.mode === 'empty' || !estate.root) {
      card.appendChild(h('p', {'class': 'muted'}, [L.map_empty]));
      return card;
    }
    card.appendChild(h('p', {'class': 'map-note muted'}, [L['map_' + estate.mode] || '']));
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('id', 'map');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', L.map);
    card.appendChild(svg);
    mapControl = ModernizeMap.render(svg, estate, {width: 1000, height: 420, otherLabel: L.other});
    card.appendChild(h('div', {'class': 'legend'}, [
      h('span', null, [h('span', {'class': 'sw read'}), L.read]),
      h('span', null, [h('span', {'class': 'sw write'}), L.write]),
      estate.mode === 'topology' ? h('span', null, [h('span', {'class': 'sw entry'}), L.entry]) : null,
      estate.mode === 'topology' ? h('span', null, [h('span', {'class': 'sw dead'}), L.dead]) : null
    ]));
    return card;
  }

  function activityCard(L) {
    var card = h('section', {'class': 'card'}, [h('h2', null, [L.activity])]);
    if (!recent.length) {
      card.appendChild(h('p', {'class': 'muted'}, [L.no_activity]));
      return card;
    }
    card.appendChild(h('ul', {'class': 'activity'}, recent.slice().reverse().map(function (e) {
      var time = new Date(e.t * 1000).toLocaleTimeString();
      return h('li', null, [h('span', {'class': 'kind-' + e.kind}, [e.kind === 'write' ? L.write : L.read]), ' ', time, ' ', h('code', null, [e.path]),
        e.xray ? h('span', {'class': 'xray', title: L.xray_hint}, [' x-ray']) : null]);
    })));
    return card;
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
