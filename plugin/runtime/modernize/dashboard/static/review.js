/* The rule review deck: one card at a time, keys 1-7 and 0, a note, and the cited legacy lines.
 * Verdicts go through the server, which writes RULE_REVIEWS.json the same way /modernize-review does. */
(function (global) {
  'use strict';
  var deck = {open: false, cards: [], index: 0, scope: 'flagged', labels: null, token: null, lines: null, error: null,
    system: null, onClose: null, keys: []};
  var root = document.createElement('div');
  root.id = 'deck';
  root.hidden = true;
  document.body.appendChild(root);

  function h(tag, attrs, kids) {
    var el = document.createElement(tag), k;
    for (k in attrs || {}) if (attrs[k] != null && !/^on/i.test(k)) el.setAttribute(k, attrs[k]);
    (kids || []).forEach(function (kid) {
      if (kid != null) el.appendChild(typeof kid === 'string' ? document.createTextNode(kid) : kid);
    });
    return el;
  }

  function api(path, options) {
    return fetch(path, Object.assign({cache: 'no-store'}, options || {})).then(function (r) {
      return r.json().then(function (body) { if (!r.ok) throw new Error(body.error || String(r.status)); return body; });
    });
  }

  function query(extra) {
    var q = new URLSearchParams(extra || {});
    if (deck.system) q.set('system', deck.system);
    return q.toString();
  }

  function loadLabels(system, done) {
    deck.system = system || null;
    api('/api/review?' + query({scope: 'all'})).then(function (answer) {
      if (answer.labels) deck.labels = answer.labels;
      done(answer.cards || []);
    }).catch(function () { done([]); });
  }

  function open(scope) {
    deck.scope = scope;
    deck.error = null;
    var token = deck.token ? Promise.resolve(deck.token) : api('/api/token').then(function (b) { deck.token = b.token; return b.token; });
    Promise.all([token, api('/api/review?' + query({scope: scope}))]).then(function (results) {
      var answer = results[1];
      deck.labels = answer.labels || deck.labels;
      deck.cards = answer.cards || [];
      var first = deck.cards.findIndex(function (c) { return !c.review; });
      deck.index = first < 0 ? 0 : first;
      deck.open = true;
      deck.lines = null;
      if (answer.error) deck.error = answer.error;
      draw();
    }).catch(function (e) { deck.open = true; deck.cards = []; deck.error = String(e.message || e); draw(); });
  }

  function close() {
    deck.open = false;
    root.hidden = true;
    root.textContent = '';
    if (deck.onClose) deck.onClose();
  }

  function move(step) {
    deck.index = Math.max(0, Math.min(deck.cards.length - 1, deck.index + step));
    deck.lines = null;
    draw();
  }

  function decide(verdict) {
    var card = deck.cards[deck.index];
    if (!card) return;
    var note = root.querySelector('textarea');
    api('/api/review', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Modernize-Token': deck.token},
      body: JSON.stringify({system: deck.system, rule: card.id, verdict: verdict, note: note ? note.value : ''})})
      .then(function (answer) {
        card.review = answer.review || null;
        deck.error = null;
        if (verdict !== null) move(1); else draw();
      }).catch(function (e) { deck.error = String(e.message || e); draw(); });
  }

  function showLines() {
    var card = deck.cards[deck.index];
    if (!card) return;
    api('/api/excerpt?' + query({rule: card.id})).then(function (part) { deck.lines = part; draw(); })
      .catch(function (e) { deck.error = String(e.message || e); draw(); });
  }

  function field(label, value) {
    return value ? h('div', {'class': 'field'}, [h('span', {'class': 'muted'}, [label + ': ']), String(value)]) : null;
  }

  function draw() {
    var R = deck.labels || {};
    root.hidden = !deck.open;
    root.textContent = '';
    if (!deck.open) return;
    var panel = h('div', {'class': 'deck-panel', role: 'dialog', 'aria-modal': 'true', 'aria-label': R.title || ''});
    var scopes = h('div', {'class': 'toggle'}, ['flagged', 'p0', 'all'].map(function (sc) {
      var b = h('button', {type: 'button', 'aria-pressed': sc === deck.scope ? 'true' : 'false'}, [R['scope_' + sc] || sc]);
      b.addEventListener('click', function () { open(sc); });
      return b;
    }));
    var closer = h('button', {type: 'button', 'class': 'ghost'}, [h('kbd', null, ['0']), R.close || '×']);
    closer.addEventListener('click', close);
    panel.appendChild(h('div', {'class': 'deck-head'}, [h('h2', null, [R.title || '']), scopes, closer]));
    if (deck.error) panel.appendChild(h('p', {'class': 'offline', role: 'alert'}, [deck.error]));
    var card = deck.cards[deck.index];
    deck.keys = [];
    if (!card) {
      panel.appendChild(h('p', {'class': 'muted'}, [deck.cards.length ? R.done : R.empty]));
      root.appendChild(panel);
      return;
    }
    var decided = deck.cards.filter(function (c) { return c.review; }).length;
    var bar = h('div', {'class': 'mini'}, [h('span')]);
    bar.firstChild.style.width = (100 * decided / deck.cards.length) + '%';
    panel.appendChild(h('div', {'class': 'deck-progress'}, [
      h('span', null, [(deck.index + 1) + ' / ' + deck.cards.length + ' ' + R.of + ' · ' + R.decided + ' ' + decided]), bar]));
    panel.appendChild(h('div', {'class': 'rule-id'}, [card.id]));
    panel.appendChild(h('h3', null, [card.name || '']));
    panel.appendChild(h('div', {'class': 'rule-meta'}, [card.category, card.priority, card.confidence].filter(Boolean).map(function (x) {
      return h('span', {'class': 'pill muted'}, [x]);
    }).concat([h('code', null, [card.source || ''])])));
    if (card.plainLanguage) panel.appendChild(h('p', null, [card.plainLanguage]));
    [field(R.given, card.given), field(R.when, card.when), field(R.then, card.then), field(R.parameters, card.parameters),
     field(R.defect, card.suspectedDefect), field(R.question, card.smeQuestion)].forEach(function (x) { if (x) panel.appendChild(x); });
    if (card.review) {
      var word = R[card.review.verdict === 'confirmed' ? 'confirm' : card.review.verdict];
      panel.appendChild(h('p', {'class': 'verdict verdict-' + card.review.verdict}, [R.decided + ': ' + word + (card.review.note ? ' — ' + card.review.note : '')]));
    }
    var note = h('textarea', {rows: '2', placeholder: R.note, 'aria-label': R.note});
    note.value = (card.review && card.review.note) || '';
    panel.appendChild(note);
    deck.keys = [
      ['1', 'confirm', function () { decide('confirmed'); }], ['2', 'wrong', function () { decide('wrong'); }],
      ['3', 'discuss', function () { decide('discuss'); }], ['4', 'back', function () { move(-1); }],
      ['5', 'skip', function () { move(1); }], ['6', 'lines', showLines], ['7', 'undo', function () { decide(null); }]
    ];
    panel.appendChild(h('div', {'class': 'actions'}, deck.keys.map(function (a) {
      var b = h('button', {type: 'button', 'class': 'action-' + a[1]}, [h('kbd', null, [a[0]]), R[a[1]] || a[1]]);
      b.addEventListener('click', a[2]);
      return b;
    })));
    panel.appendChild(h('div', {'class': 'muted small'}, [R.keys || '']));
    if (deck.lines) {
      panel.appendChild(h('pre', {'class': 'excerpt'}, deck.lines.lines.map(function (line) {
        return h('span', {'class': line.cited ? 'cited' : null}, [String(line.n).padStart(5, ' ') + ' | ' + line.text + '\n']);
      })));
    }
    root.appendChild(panel);
  }

  document.addEventListener('keydown', function (event) {
    if (!deck.open || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target && event.target.tagName === 'TEXTAREA') return;
    if (event.key === '0' || event.key === 'Escape') { close(); event.preventDefault(); return; }
    var action = deck.keys.filter(function (a) { return a[0] === event.key; })[0];
    if (action) { action[2](); event.preventDefault(); }
  });

  /* The card on the main page: how many rules wait for a person, and the button that opens the deck. */
  function launcher(system, onClose) {
    deck.onClose = onClose;
    var section = h('section', {'class': 'card review-launch'});
    loadLabels(system, function (cards) {
      var R = deck.labels;
      if (!R || !cards.length) { section.hidden = true; return; }
      var open_ = cards.filter(function (c) { return !c.review; }).length;
      var button = h('button', {type: 'button', 'class': 'primary block'}, [R.open]);
      button.addEventListener('click', function () { open('flagged'); });
      var bar = h('div', {'class': 'mini'}, [h('span')]);
      bar.firstChild.style.width = (100 * (cards.length - open_) / cards.length) + '%';
      section.appendChild(h('div', {'class': 'card-head'}, [h('h2', null, [R.title]),
        h('span', {'class': 'count'}, [R.decided + ' ' + (cards.length - open_) + ' / ' + cards.length])]));
      section.appendChild(bar);
      section.appendChild(button);
    });
    return section;
  }

  function openFor(system, scope, onClose) {
    deck.system = system || null;
    deck.onClose = onClose;
    open(['flagged', 'p0', 'all'].indexOf(scope) >= 0 ? scope : 'flagged');
  }

  global.ModernizeReview = {launcher: launcher, open: openFor, isOpen: function () { return deck.open; }};
})(window);
