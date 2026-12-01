// HTML for the signed-in Tenant health page. One inline script and one style block, both under the response's CSP
// nonce. Data is rendered with textContent only. History stays in this browser (localStorage, best effort).
export function pageHtml(nonce) {
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>Tenant health</title>
<style nonce="${nonce}">
:root{--bg:#f7f7f5;--panel:#fff;--ink:#1d1d1b;--muted:#64645f;--line:#e3e2dc;--accent:#2f5d9e;
--green:#2e7d4f;--amber:#b7791f;--red:#c0392b;--grey:#8a8a84;--track:#ecebe6}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#151514;--panel:#1f1f1d;--ink:#ecebe6;--muted:#a3a29b;--line:#34332f;--accent:#7aa7e0;--green:#5cbf84;--amber:#e0a84a;--red:#ef7a6b;--grey:#8a8a84;--track:#2c2b28}}
:root[data-theme="dark"]{--bg:#151514;--panel:#1f1f1d;--ink:#ecebe6;--muted:#a3a29b;--line:#34332f;--accent:#7aa7e0;--green:#5cbf84;--amber:#e0a84a;--red:#ef7a6b;--grey:#8a8a84;--track:#2c2b28}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1040px;margin:0 auto;padding:24px 16px 64px}
header{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;margin-bottom:16px}
h1{font-size:1.35rem;margin:0}h2{font-size:1rem;margin:0 0 10px}
.muted{color:var(--muted)}.small{font-size:.85rem}
button{font:inherit;border:1px solid var(--line);background:var(--panel);color:var(--ink);border-radius:8px;padding:6px 12px;cursor:pointer}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}button:disabled{opacity:.5;cursor:default}
.actions{display:flex;gap:8px;flex-wrap:wrap}
.grid{display:grid;grid-template-columns:minmax(0,300px) minmax(0,1fr);gap:16px}
@media (max-width:760px){.grid{grid-template-columns:minmax(0,1fr)}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px;min-width:0}
.dial{display:block;margin:0 auto;width:220px;max-width:100%}
.dial-num{font-size:44px;font-weight:650;fill:var(--ink)}.dial-band{font-size:15px;fill:var(--muted)}
.kv{display:flex;justify-content:space-between;gap:8px;padding:4px 0;border-bottom:1px solid var(--line)}.kv:last-child{border:0}
.pillars{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
@media (max-width:520px){.pillars{grid-template-columns:minmax(0,1fr)}}
.bar{height:8px;background:var(--track);border-radius:4px;overflow:hidden;margin:6px 0}.bar>i{display:block;height:100%;background:var(--accent)}
.note{border-left:3px solid var(--amber);padding:6px 10px;margin:10px 0;background:var(--track);border-radius:0 6px 6px 0}
.tablewrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:.9rem}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-weight:600}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:.8rem;font-weight:600;color:#fff}
.s-green{background:var(--green)}.s-amber{background:var(--amber)}.s-red{background:var(--red)}.s-error,.s-skipped{background:var(--grey)}
.code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.85rem}
.stack>*+*{margin-top:16px}#status{min-height:1.5em}progress{display:block;width:100%;max-width:420px;accent-color:var(--accent)}progress[hidden]{display:none}
ul.plain{margin:0;padding-left:18px}
</style></head>
<body><main class="stack">
<header><div><h1>Tenant health</h1><div class="muted small">Private to your Workday sign-in. Read-only checks; snapshots stay in this browser.</div></div>
<div class="actions"><button id="run" class="primary">Run checks</button><button id="dl" disabled>Download snapshot JSON</button><button id="clear">Clear history</button>
<form method="post" action="/health/signout"><button type="submit">Sign out</button></form></div></header>
<div id="status" class="muted" role="status"></div><progress id="prog" value="0" max="1" hidden aria-label="Checks done"></progress>
<section class="grid" id="top" hidden>
 <div class="card"><svg class="dial" viewBox="0 0 220 150" role="img" aria-labelledby="dialt"><title id="dialt">Health score</title>
  <path id="dtrack" fill="none" stroke-width="16" stroke-linecap="round"></path><path id="dval" fill="none" stroke-width="16" stroke-linecap="round"></path>
  <text id="dnum" class="dial-num" x="110" y="112" text-anchor="middle"></text><text id="dband" class="dial-band" x="110" y="140" text-anchor="middle"></text></svg>
  <div id="facts" class="small"></div></div>
 <div class="card stack"><div><h2>Pillars</h2><div class="pillars" id="pillars"></div></div><div id="notes"></div>
  <div><h2>Reason codes</h2><ul class="plain" id="reasons"></ul></div></div>
</section>
<section class="card" id="movedcard" hidden><h2>What moved since the previous snapshot</h2><div id="moved"></div></section>
<section class="card" id="checkscard" hidden><h2>Checks</h2><div class="tablewrap"><table><thead><tr><th>Status</th><th>Check</th><th>Pillar</th><th>Sev</th><th class="num">Metric</th><th class="num">Failing / population</th><th class="num">Points</th></tr></thead><tbody id="rows"></tbody></table></div>
<p class="muted small">Error and skipped checks are not scored; they lower coverage. Evidence is kept as hashed ids only.</p></section>
</main>
<script nonce="${nonce}">
(function () {
  'use strict';
  var KEY = 'wdmap-health-history', MAX = 12, last = null;
  var $ = function (id) { return document.getElementById(id); };
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined && text !== null) e.textContent = String(text); return e; }
  function loadHist() { try { var h = JSON.parse(localStorage.getItem(KEY) || '[]'); return Array.isArray(h) ? h : []; } catch (e) { return []; } }
  function saveHist(h) { try { localStorage.setItem(KEY, JSON.stringify(h.slice(-MAX))); } catch (e) { /* private window or blocked storage: history just is not kept */ } }
  function statusOnly(s) { var r = {}; Object.keys(s.results || {}).forEach(function (k) { r[k] = { status: s.results[k].status }; }); return { run_id: s.run_id, extracted_at: s.extracted_at, results: r }; }
  function setStatus(t) { $('status').textContent = t; }
  function colour(score) { return score === null ? 'var(--grey)' : score >= 740 ? 'var(--green)' : score >= 580 ? 'var(--amber)' : 'var(--red)'; }
  function arc(frac) {
    var cx = 110, cy = 110, r = 90, a0 = Math.PI, a1 = Math.PI + Math.PI * Math.max(0, Math.min(1, frac));
    var x0 = cx + r * Math.cos(a0), y0 = cy + r * Math.sin(a0), x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
    return 'M ' + x0 + ' ' + y0 + ' A ' + r + ' ' + r + ' 0 0 1 ' + x1.toFixed(2) + ' ' + y1.toFixed(2);
  }
  function kv(parent, k, v) { var d = el('div', 'kv'); d.appendChild(el('span', 'muted', k)); d.appendChild(el('span', null, v)); parent.appendChild(d); }
  function pct(x) { return x === null || x === undefined ? 'n/a' : Math.round(x * 100) + '%'; }
  function pill(s) { return el('span', 'pill s-' + s, s); }
  function title(data, id) { var c = data.checks[id]; var r = data.snapshot.results[id]; return (r && r.title) || (c && c.title) || id; }

  function render(data) {
    var s = data.score, snap = data.snapshot;
    $('top').hidden = false; $('checkscard').hidden = false;
    $('dtrack').setAttribute('d', arc(1)); $('dtrack').setAttribute('stroke', 'var(--track)');
    var shown = s.score !== null ? s.score : s.uncapped;
    $('dval').setAttribute('d', s.coverage > 0 ? arc((shown - 300) / 550) : ''); $('dval').setAttribute('stroke', colour(s.score));
    $('dnum').textContent = s.score !== null ? s.score : '--';
    $('dband').textContent = s.band;
    var f = $('facts'); f.replaceChildren();
    kv(f, 'Coverage', pct(s.coverage));
    if (s.catalogue_reach) kv(f, 'Catalogue checks runnable', s.catalogue_reach.runnable + ' of ' + s.catalogue_reach.total);
    kv(f, 'Uncapped score', s.uncapped);
    kv(f, 'Cap', s.cap ? s.cap + ' (' + s.capped_by.join(', ') + ')' : 'none');
    kv(f, 'Extracted', snap.extracted_at.replace('T', ' ').slice(0, 16) + ' UTC');
    kv(f, 'Packs', snap.packs.map(function (p) { return p.title; }).join(', ') || 'none');
    kv(f, 'Scoring version', s.scoring_version + ' / catalogue ' + (snap.catalogue_version || '?'));
    var p = $('pillars'); p.replaceChildren();
    ['config', 'data', 'integration'].forEach(function (k) {
      var v = s.pillars[k], d = el('div');
      d.appendChild(el('div', 'muted small', k.charAt(0).toUpperCase() + k.slice(1)));
      d.appendChild(el('div', null, v.score === null ? 'not scored' : v.score));
      var bar = el('div', 'bar'), i = el('i'); i.style.width = (v.health === null ? 0 : v.health * 100) + '%'; bar.appendChild(i); d.appendChild(bar);
      d.appendChild(el('div', 'muted small', v.scored + ' of ' + v.checks + ' checks scored, coverage ' + pct(v.coverage)));
      p.appendChild(d);
    });
    var n = $('notes'); n.replaceChildren();
    if (s.cap) n.appendChild(el('div', 'note', 'Capped at ' + s.cap + ': severity-5 check' + (s.capped_by.length > 1 ? 's ' : ' ') + s.capped_by.join(', ') + ' red. The uncapped score is ' + s.uncapped + '.'));
    if (s.score === null) n.appendChild(el('div', 'note', 'Not scored: only ' + pct(s.coverage) + ' of the runnable checks (by weight) has a result. A score needs 60%. The dial shows the uncapped score of the checks that ran.'));
    var rs = $('reasons'); rs.replaceChildren();
    if (!s.reason_codes.length) rs.appendChild(el('li', 'muted', 'None: no scored check lost points.'));
    s.reason_codes.forEach(function (id) { var li = el('li'); li.appendChild(el('span', 'code', id + ' ')); li.appendChild(document.createTextNode(title(data, id) + ' (' + s.contributions[id] + ' points)')); rs.appendChild(li); });

    var m = $('moved'); m.replaceChildren(); $('movedcard').hidden = false;
    if (!data.moved) m.appendChild(el('p', 'muted', 'No earlier snapshot in this browser yet. Run again later (or keep this tab) to see what moved.'));
    else {
      var mv = data.moved;
      m.appendChild(el('p', null, mv.delta === null ? 'Score change not available (one side was not scored).' : 'Score ' + (mv.from) + ' to ' + mv.to + ' (' + (mv.delta >= 0 ? '+' : '') + mv.delta + '; uncapped ' + (mv.uncapped_delta >= 0 ? '+' : '') + mv.uncapped_delta + ').'));
      mv.notes.forEach(function (t) { m.appendChild(el('div', 'note', t)); });
      if (!mv.moves.length) m.appendChild(el('p', 'muted', 'No check changed status.'));
      else {
        var t = el('table'), tb = el('tbody'), hr = el('tr');
        ['Check', 'From', 'To', 'Points'].forEach(function (h) { hr.appendChild(el('th', h === 'Points' ? 'num' : null, h)); });
        var th = el('thead'); th.appendChild(hr); t.appendChild(th);
        mv.moves.forEach(function (x) {
          var tr = el('tr'), c = el('td'); c.appendChild(el('div', 'code', x.check)); c.appendChild(el('div', 'small muted', title(data, x.check)));
          tr.appendChild(c); var a = el('td'); a.appendChild(pill(x.from)); tr.appendChild(a); var b = el('td'); b.appendChild(pill(x.to)); tr.appendChild(b);
          tr.appendChild(el('td', 'num', (x.points > 0 ? '+' : '') + x.points)); tb.appendChild(tr);
        });
        t.appendChild(tb); var w = el('div', 'tablewrap'); w.appendChild(t); m.appendChild(w);
      }
    }
    var order = { red: 0, amber: 1, error: 2, skipped: 3, green: 4 };
    var ids = Object.keys(snap.results).sort(function (a, b) { return (order[snap.results[a].status] - order[snap.results[b].status]) || (s.contributions[a] || 0) - (s.contributions[b] || 0) || (a < b ? -1 : 1); });
    var body = $('rows'); body.replaceChildren();
    ids.forEach(function (id) {
      var r = snap.results[id], c = data.checks[id] || {}, tr = el('tr');
      var st = el('td'); st.appendChild(pill(r.status)); if (r.detail) st.appendChild(el('div', 'small muted', r.detail)); tr.appendChild(st);
      var nm = el('td'); nm.appendChild(el('div', 'code', id)); nm.appendChild(el('div', null, r.title || c.title || '')); tr.appendChild(nm);
      tr.appendChild(el('td', null, c.pillar || '')); tr.appendChild(el('td', 'num', c.severity || ''));
      tr.appendChild(el('td', 'num', r.metric === null ? '' : r.metric));
      tr.appendChild(el('td', 'num', r.failing === null ? '' : r.failing + ' / ' + (r.population === null ? '?' : r.population)));
      tr.appendChild(el('td', 'num', s.contributions[id] !== undefined ? s.contributions[id] : ''));
      body.appendChild(tr);
    });
  }

  // A run is chunked (health/server.mjs): plan, then batches of checks until none remain, then a light scoring call.
  function fail(msg) { var e = new Error(msg); e.shown = true; return e; }
  function post(path, body) {
    return fetch(path, { method: 'POST', credentials: 'same-origin', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) {
        if (r.ok) return r.json();
        throw fail(r.status === 401 ? 'Your Workday sign-in has expired. Reload the page to sign in again.'
          : r.status === 429 ? 'Too many runs in the last few minutes. Wait a little and try again.'
          : r.status === 409 ? 'The run took too long and expired. Press Run checks to start again.'
          : 'The run failed (HTTP ' + r.status + ').');
      }, function () { throw fail('The run failed: no answer from the server.'); });
  }
  function run() {
    $('run').disabled = true; setStatus('Starting a run against your tenant.');
    var hist = loadHist(), plan = null, results = {}, calls = 0, answered = 0, unauthorized = 0, packOf = {}, prog = $('prog');
    function progress() { prog.hidden = false; prog.max = plan.checks.length || 1; prog.value = Object.keys(results).length; }
    function step(ids) {
      if (!ids.length) return null;
      progress();
      setStatus('Running checks: ' + Object.keys(results).length + ' of ' + plan.checks.length + ' done, now ' + (packOf[ids[0]] || 'checks') + '.');
      return post('/health/run', { run: plan.run, checks: ids }).then(function (b) {
        Object.keys(b.results).forEach(function (id) { results[id] = b.results[id]; });
        calls += b.calls; answered += b.answered; unauthorized += b.unauthorized_calls;
        if (!Array.isArray(b.remaining) || b.remaining.length >= ids.length) throw fail('The run failed: a batch made no progress.');
        return step(b.remaining);
      });
    }
    post('/health/run', {})
      .then(function (p) {
        plan = p;
        p.packs.forEach(function (pk) { pk.checks.forEach(function (id) { if (!packOf[id]) packOf[id] = pk.title; }); });
        return step(p.checks.slice());
      })
      .then(function () {
        progress();
        // Workday says 401 both for an expired sign-in and for a resource outside the client's scopes: if nothing at
        // all answered in the whole run, treat it as an expired sign-in and clear the session.
        if (unauthorized > 0 && answered === 0) {
          fetch('/health/signout', { method: 'POST', credentials: 'same-origin' }).catch(function () {});
          throw fail('Your Workday sign-in has expired. Reload the page to sign in again.');
        }
        setStatus('Scoring ' + Object.keys(results).length + ' checks.');
        var ordered = {};
        plan.checks.forEach(function (id) { if (results[id]) ordered[id] = results[id]; });
        return post('/health/score', { run: plan.run, results: statusOnly({ results: ordered }).results, history: hist.map(statusOnly) })
          .then(function (sc) {
            var snap = {};
            Object.keys(sc.meta).forEach(function (k) { snap[k] = sc.meta[k]; });
            snap.results = ordered; // same snapshot shape as a one-request run: meta fields, then results
            var data = { snapshot: snap, score: sc.score, moved: sc.moved, checks: sc.checks, calls: calls };
            last = data; hist.push(snap); saveHist(hist);
            render(data); $('dl').disabled = false;
            setStatus('Done: ' + Object.keys(snap.results).length + ' checks, ' + calls + ' read calls. ' + loadHist().length + ' snapshot(s) kept in this browser.');
          });
      })
      .catch(function (e) { setStatus(e && e.shown ? e.message : 'The run failed.'); })
      .then(function () { $('run').disabled = false; prog.hidden = true; });
  }
  $('run').addEventListener('click', run);
  $('dl').addEventListener('click', function () {
    if (!last) return;
    var blob = new Blob([JSON.stringify({ snapshot: last.snapshot, score: last.score, moved: last.moved }, null, 1)], { type: 'application/json' });
    var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'tenant-health-' + last.snapshot.run_id + '.json';
    document.body.appendChild(a); a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  });
  $('clear').addEventListener('click', function () { try { localStorage.removeItem(KEY); } catch (e) {} setStatus('History cleared in this browser.'); });
  setStatus('Press Run checks to read your tenant now.');
})();
</script></body></html>`;
}
