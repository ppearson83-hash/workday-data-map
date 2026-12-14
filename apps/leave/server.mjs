#!/usr/bin/env node
// HR-021: the first usable slice. A seeded employee signs in, asks for leave, their manager approves or denies it.
// Start it with apps/leave/run.sh (README.md next to this file). Binds 127.0.0.1 only: demo sign-in, never deploy it.
//
// Every read and write is a call to a database function from blueprint/core/migrations/0010_leave_request.sql,
// made as a login role that holds only core_app, with app.person_id set for that one transaction. The server never
// touches a table directly, so what a person can see and do is decided in the database.
import http from 'node:http';
import crypto from 'node:crypto';
import { AsyncLocalStorage } from 'node:async_hooks';
import pg from 'pg';
import { sessionClaims } from '../../mcp/act/claims.mjs';
import { readFileSync } from 'node:fs';
import { answer, rerun, saveQuestion } from '../../ask/answer.mjs';
import { pgDb } from '../../ask/pg_db.mjs';

const PORT = Number(process.env.LEAVE_PORT || 4100);
const HOST = process.env.LEAVE_HOST || '127.0.0.1';
const SECRET = crypto.randomBytes(32);         // sessions end when the server restarts
const pool = new pg.Pool({ connectionString: process.env.LEAVE_DATABASE_URL, max: 5 });
pg.types.setTypeParser(1082, (v) => v);         // date stays YYYY-MM-DD
pg.types.setTypeParser(1700, (v) => Number(v)); // numeric
const askDb = pgDb(pool);                      // AI-009: the question tool on the same pool, as the signed-in person
const LIBRARY = JSON.parse(readFileSync(new URL('../../ask/library.json', import.meta.url), 'utf8')).questions;
const ASKING = new Set();                       // person ids with a question running (one at a time)
const NOT_ASK = Symbol('not an ask route');
const MY_SAVED = new Map();                     // person id -> saved questions; kept until the server restarts, like sessions

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const sign = (v) => `${v}.${crypto.createHmac('sha256', SECRET).update(v).digest('base64url')}`;
const unsign = (s) => {
  const i = s?.lastIndexOf('.') ?? -1;
  if (i < 1) return null;
  const v = s.slice(0, i);
  const want = Buffer.from(sign(v)), got = Buffer.from(s);
  return want.length === got.length && crypto.timingSafeEqual(want, got) ? v : null;
};
const cookies = (req) => Object.fromEntries((req.headers.cookie || '').split(';').map((c) => c.trim().split('=')).filter((p) => p[0]).map(([k, ...v]) => [k, decodeURIComponent(v.join('='))]));
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

// The session cookie holds '<person id>|<epoch seconds the session started>', signed. The start time goes to the
// database as iat (SEC-016): a session that began before the person's sessions were revoked is refused there.
const sessionOf = (cookie) => {
  const [id, at] = (unsign(cookie) || '').split('|');
  return UUID.test(id || '') && /^\d{9,11}$/.test(at || '') ? { personId: id, signedInAt: Number(at) } : { personId: null, signedInAt: null };
};
const request = new AsyncLocalStorage();   // { signedInAt } of the request being served (set in handle)

// Run fn(client) in one transaction as the signed-in person.
async function asPerson(personId, fn, { auth_time: reauthenticatedAt = null } = {}) {
  const c = await pool.connect();
  try {
    await c.query('begin');
    await c.query("select set_config('app.person_id', $1, true)", [personId || '']);
    // The core stamps the actor from token claims (SEC-028), and a core_app login without them cannot write an
    // event (FIN-023). run.sh gives each demo person auth_user_id = id, so the subject is the person id.
    await c.query("select set_config('request.jwt.claims', $1, true)", [personId ? JSON.stringify(sessionClaims(personId, { signed_in_at: request.getStore()?.signedInAt, reauthenticated_at: reauthenticatedAt })) : '']);
    const out = await fn(c);
    await c.query('commit');
    return out;
  } catch (e) {
    await c.query('rollback').catch(() => {});
    throw e;
  } finally {
    c.release();
  }
}
const userError = (e) => (e && e.code && /^(22|23|28|42501|P0002)/.test(e.code) ? e.message : null);

const CSS = `
:root{--bg:#fafaf9;--card:#fff;--fg:#1c1917;--mut:#57534e;--line:#e7e5e4;--acc:#1d4ed8;--acc-fg:#fff;--ok:#15803d;--bad:#b91c1c;--warn:#a16207}
@media (prefers-color-scheme:dark){:root{--bg:#0c0a09;--card:#1c1917;--fg:#f5f5f4;--mut:#a8a29e;--line:#292524;--acc:#93b4ff;--acc-fg:#0c0a09;--ok:#4ade80;--bad:#f87171;--warn:#facc15}}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
header{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between;padding:12px 16px;border-bottom:1px solid var(--line);background:var(--card)}
header nav{display:flex;flex-wrap:wrap;gap:12px;align-items:center}header a{color:var(--acc)}
main{max-width:720px;margin:0 auto;padding:16px}
h1{font-size:1.4rem;margin:.2em 0 .6em}h2{font-size:1.1rem;margin:1.4em 0 .5em}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin:0 0 12px}
label{display:block;font-weight:600;margin:.6em 0 .2em}input,textarea{width:100%;font:inherit;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg)}
.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media (max-width:420px){.row{grid-template-columns:1fr}}
button{font:inherit;padding:8px 16px;border-radius:8px;border:1px solid var(--acc);background:var(--acc);color:var(--acc-fg);cursor:pointer;margin-top:12px}
button.ghost{background:transparent;color:var(--acc)}button.deny{border-color:var(--bad);background:transparent;color:var(--bad)}
.inline{display:inline}.inline button{margin:0}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;text-align:center}.stats b{display:block;font-size:1.5rem}
.mut{color:var(--mut)}.msg{padding:10px 12px;border-radius:8px;margin:0 0 12px;border:1px solid}.msg.err{border-color:var(--bad);color:var(--bad)}.msg.ok{border-color:var(--ok);color:var(--ok)}
ul.list{list-style:none;padding:0;margin:0}ul.list li{border-top:1px solid var(--line);padding:10px 0;overflow-wrap:anywhere}ul.list li:first-child{border-top:0}
.badge{display:inline-block;font-size:.8rem;padding:1px 8px;border-radius:99px;border:1px solid currentColor}
.submitted,.open{color:var(--warn)}.approved{color:var(--ok)}.denied{color:var(--bad)}
.actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
ul.diff{margin:6px 0;padding-left:18px}.panel{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:6px 0}`;

function page(title, me, body) {
  const nav = me
    ? `<nav><a href="/me">Me</a><a href="/leave">My leave</a><a href="/reports/headcount">Headcount</a><a href="/ask">Ask</a><a href="/inbox">Inbox</a><a href="/approvals">Approvals${me.open_approvals ? ` (${me.open_approvals})` : ''}</a>
       <span class="mut">${esc(me.name)}</span><form class="inline" method="post" action="/sign-out"><button class="ghost" type="submit">Sign out</button></form></nav>`
    : '';
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)}</title><style>${CSS}</style></head><body><header><strong>Leave</strong>${nav}</header><main>${body}</main></body></html>`;
}
const fmtDays = (n) => `${Number(n)} day${Number(n) === 1 ? '' : 's'}`;
const range = (a, b) => (a === b ? esc(a) : `${esc(a)} to ${esc(b)}`);
const msg = (m, kind = 'err') => (m ? `<div class="msg ${kind}" role="${kind === 'err' ? 'alert' : 'status'}">${esc(m)}</div>` : '');

// HR-007: the headcount page. Every figure comes from an rpt view or function run as the signed-in person (row
// security applies) and links to /reports/rows.json with the source and filter that produced it.
const REPORT_BY = { company: 'company_id', cost_center: 'cost_center_id', supervisory_org: 'supervisory_org_id' };
const REPORT_SQL = {
  headcount: (col) => `select h.* from rpt_headcount_on($1::date) h where ${col} is not distinct from $2::uuid`,
  joiners: (col) => `select * from rpt_movements_between(date_trunc('month', $1::date)::date, $1::date)
    where movement = 'hire' and ${col === 'supervisory_org_id' ? 'to_supervisory_org_id' : col} is not distinct from $2::uuid`,
  leavers: (col) => `select * from rpt_movements_between(date_trunc('month', $1::date)::date, $1::date)
    where movement = 'termination' and ${col === 'supervisory_org_id' ? 'from_supervisory_org_id' : col} is not distinct from $2::uuid`,
  open_positions: (col) => (col === 'supervisory_org_id' ? 'select * from rpt_open_positions where supervisory_org_id is not distinct from $2::uuid and $1::date is not null' : null),
};
function headcountPage(me, r) {
  const link = (metric, key, n) => `<a href="/reports/rows.json?metric=${metric}&amp;on=${esc(r.on)}&amp;by=${esc(r.by)}&amp;key=${esc(key || 'none')}" data-testid="${metric}-${esc(key || 'none')}">${esc(n)}</a>`;
  const rows = r.groups.map((g) => `<tr><th scope="row">${esc(g.name || '(none)')}</th><td>${link('headcount', g.key, g.headcount)}</td><td>${esc(Number(g.fte))}</td>
<td>${link('joiners', g.key, g.joiners)}</td><td>${link('leavers', g.key, g.leavers)}</td><td>${g.open_positions === null ? '<span class="mut">n/a</span>' : link('open_positions', g.key, g.open_positions)}</td></tr>`).join('');
  const by = Object.keys(REPORT_BY).map((b) => (b === r.by ? `<b>${b.replace('_', ' ')}</b>` : `<a href="/reports/headcount?on=${esc(r.on)}&amp;by=${b}">${b.replace('_', ' ')}</a>`)).join(' · ');
  return page('Headcount', me, `<h1>Headcount</h1>
<p>As of <b data-testid="as-of">${esc(r.on)}</b>. Data as of <b data-testid="data-date">${esc(r.data_date)}</b>. You see the people you may see.</p>
<form class="card" method="get" action="/reports/headcount"><label for="on">As of</label><input id="on" name="on" type="date" value="${esc(r.on)}">
<input type="hidden" name="by" value="${esc(r.by)}"><button type="submit">Show</button></form>
<p>By ${by}</p>
<div class="card" style="overflow-x:auto"><table data-testid="headcount-table"><thead><tr><th scope="col">${esc(r.by.replace('_', ' '))}</th><th scope="col">Headcount</th><th scope="col">FTE</th><th scope="col">Joiners (month to date)</th><th scope="col">Leavers (month to date)</th><th scope="col">Open positions</th></tr></thead>
<tbody>${rows}</tbody><tfoot><tr><th scope="row">Total</th><td data-testid="total-headcount">${esc(r.total.headcount)}</td><td>${esc(Number(r.total.fte))}</td><td>${esc(r.total.joiners)}</td><td>${esc(r.total.leavers)}</td><td>${esc(r.total.open_positions)}</td></tr></tfoot></table></div>
<p class="mut">Open positions are today's, by supervisory org only (a position has no company or cost center).</p>
<h2>Definitions</h2><dl>${r.metrics.map((m) => `<dt>${esc(m.name)}</dt><dd>${esc(m.definition)} <code>${esc(m.formula)}</code> from <code>${esc(m.source)}</code></dd>`).join('')}</dl>
<p><a href="/reports/metrics">All definitions</a> · <a href="/reorg">Reorganisation scenarios</a></p>`);
}
// AI-009: ask a people question. Every answer shows the SQL that ran, the views with their column comments, the
// metric definitions, the data date and how many rows the person can see; saved questions rerun with no model call.
function askPage(me, { a = null, question = '', sql = '', mine = [], saved = '' } = {}) {
  const lib = LIBRARY.map((q) => `<li><a href="/ask?saved=${esc(q.id)}">${esc(q.question)}</a></li>`).join('');
  const own = mine.map((q, i) => `<li><a href="/ask?mine=${i}">${esc(q.question)}</a></li>`).join('');
  let out = '';
  if (a) {
    const head = a.status === 'answered' ? `<p data-testid="ask-status">Answered. Data as of <b data-testid="ask-data-date">${esc(a.data_date ?? 'no dated rows')}</b>.</p>`
      : `<div class="msg err" role="alert" data-testid="ask-status">${esc(a.reason)}</div>`;
    const cols = a.columns ?? [];
    const table = a.status === 'answered' && a.rows.length ? `<div class="card" style="overflow-x:auto"><table data-testid="ask-rows"><thead><tr>${cols.map((c) => `<th scope="col">${esc(c)}</th>`).join('')}</tr></thead>
<tbody>${a.rows.slice(0, 100).map((r) => `<tr>${cols.map((c) => `<td>${esc(r[c] instanceof Date ? r[c].toISOString().slice(0, 10) : r[c])}</td>`).join('')}</tr>`).join('')}</tbody></table>${a.rows.length > 100 ? `<p class="mut">First 100 of ${a.rows.length} rows.</p>` : ''}</div>` : '';
    const notes = (a.notes ?? []).map((n) => `<li>${esc(n)}</li>`).join('');
    const views = (a.views ?? []).map((v) => `<details><summary><code>${esc(v.name)}</code> ${esc(v.comment ?? '')}</summary><ul>${v.columns.map((c) => `<li><code>${esc(c.name)}</code> ${esc(c.comment ?? '')}</li>`).join('')}</ul></details>`).join('');
    const metrics = (a.metrics ?? []).map((m) => `<dt>${esc(m.name)}</dt><dd>${esc(m.definition)} <code>${esc(m.formula)}</code></dd>`).join('');
    const save = a.status === 'answered' && !saved ? `<form method="post" action="/ask/save"><input type="hidden" name="question" value="${esc(a.question)}"><input type="hidden" name="sql" value="${esc(a.sql)}"><button class="ghost" type="submit">Save this question</button></form>` : '';
    out = `<h2>${esc(a.question)}</h2>${head}${table}${notes ? `<ul data-testid="ask-notes">${notes}</ul>` : ''}
${a.sql ? `<h2>The SQL that ran</h2><pre class="card" style="white-space:pre-wrap" data-testid="ask-sql">${esc(a.sql)}</pre>` : ''}
${views ? `<h2>Views read</h2><div class="card" data-testid="ask-views">${views}</div>` : ''}${metrics ? `<h2>Definitions</h2><dl>${metrics}</dl>` : ''}${save}`;
  }
  return page('Ask', me, `<h1>Ask about people</h1>
<p class="mut">Answers come from the people analytics views, run as you: you see only the rows your access shows. Policy questions are not covered yet.</p>
<form class="card" method="post" action="/ask"><label for="question">Question</label><input id="question" name="question" maxlength="500" value="${esc(question)}" required>
<label for="sql">SQL (optional; no model is switched on here, so write the SQL or pick a saved question)</label><textarea id="sql" name="sql" rows="3" maxlength="4000">${esc(sql)}</textarea>
<button type="submit">Ask</button></form>
${out}
<h2>Saved questions</h2><ul data-testid="ask-library">${lib}</ul>${own ? `<h2>Yours</h2><ul data-testid="ask-mine">${own}</ul>` : ''}`);
}
function metricsPage(me, metrics) {
  return page('Metric definitions', me, `<h1>Metric definitions</h1><div class="card" style="overflow-x:auto"><table><thead><tr><th scope="col">Measure</th><th scope="col">Definition</th><th scope="col">Formula</th><th scope="col">Source</th><th scope="col">Unit</th></tr></thead><tbody>
${metrics.map((m) => `<tr><th scope="row">${esc(m.name)}</th><td>${esc(m.definition)}</td><td><code>${esc(m.formula)}</code></td><td><code>${esc(m.source)}</code></td><td>${esc(m.unit)}</td></tr>`).join('')}</tbody></table></div>`);
}

// HR-014: reorganisation scenarios. The list and the comparison come from hr_reorg_compare, run as the signed-in
// person: only the author, HR with scope all and the people on its approval see a scenario; names of people the
// reader may not read are left out by the database.
const REORG_CSS = `
main:has(.reorg){max-width:1040px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px}.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.kpi b{display:block;font-size:1.8rem;line-height:1.1}.kpi span{color:var(--mut);font-size:.9rem}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media (max-width:720px){.charts{grid-template-columns:1fr}}
.tree,.tree ul{list-style:none;margin:0;padding:0}.tree ul{margin-left:14px;padding-left:12px;border-left:2px solid var(--line)}
.tree li{margin:6px 0}.node{display:inline-flex;gap:8px;align-items:center;border:1px solid var(--line);border-radius:8px;padding:4px 10px;background:var(--bg)}
.node .n{font-variant-numeric:tabular-nums;font-weight:700}.node.touched{border-color:var(--acc);box-shadow:inset 3px 0 0 var(--acc)}
.node.new{border-color:var(--ok);box-shadow:inset 3px 0 0 var(--ok)}.node.closed{opacity:.6;text-decoration:line-through}
.legend{display:flex;flex-wrap:wrap;gap:12px;font-size:.85rem;color:var(--mut);margin-top:8px}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:middle}
.spans{width:100%;border-collapse:collapse}.spans td,.spans th{padding:6px 4px;border-top:1px solid var(--line);text-align:left;vertical-align:middle}
.bar{position:relative;height:22px;background:linear-gradient(90deg,var(--line) 1px,transparent 1px) 0 0/10% 100%;border-radius:4px}
.bar .b,.bar .a{position:absolute;left:0;border-radius:3px}.bar .b{top:2px;height:8px;background:var(--mut);opacity:.45}.bar .a{top:12px;height:8px;background:var(--acc)}
.bar .a.over{background:var(--bad)}.bar .a.one{background:var(--warn)}.bar .lim{position:absolute;top:-3px;bottom:-3px;border-left:2px dashed var(--bad)}
.ins{border-left:4px solid var(--warn)}.ins.error{border-left-color:var(--bad)}.ins h3{margin:0 0 4px;font-size:1rem}.ins dl{margin:8px 0 0}.ins dt{font-weight:600;margin-top:6px}.ins dd{margin:0}
table.people{width:100%;border-collapse:collapse;font-size:.95rem}table.people th,table.people td{padding:6px 4px;border-top:1px solid var(--line);text-align:left}
.chg{font-size:.75rem;padding:0 6px;border-radius:99px;border:1px solid var(--acc);color:var(--acc);margin-right:4px}`;

function reorgTree(nodes, side) {
  const ids = new Set(nodes.map((n) => n.id));
  const kids = new Map();
  for (const n of nodes) { const k = ids.has(n.parent_id) ? n.parent_id : ''; if (!kids.has(k)) kids.set(k, []); kids.get(k).push(n); }
  const li = (n) => {
    const cls = ['node', n.touched ? 'touched' : '', n.new ? 'new' : '', n.active === false ? 'closed' : ''].filter(Boolean).join(' ');
    const sub = kids.get(n.id) || [];
    return `<li><span class="${cls}" data-testid="${side}-${esc(n.code)}"><span>${esc(n.name)} <span class="mut">${esc(n.code)}</span></span><span class="n" title="People directly in this team">${esc(n.people)}</span>${n.new ? '<span class="badge approved">new</span>' : ''}${n.active === false ? '<span class="badge denied">closes</span>' : ''}</span>${sub.length ? `<ul>${sub.map(li).join('')}</ul>` : ''}</li>`;
  };
  return `<ul class="tree">${(kids.get('') || []).map(li).join('')}</ul>`;
}

function reorgSpans(spans, maxSpan) {
  if (!spans.length) return '<p class="mut">No manager\'s number of direct reports changes.</p>';
  const top = Math.max(maxSpan || 0, ...spans.map((x) => Math.max(x.before, x.after)), 1) * 1.1;
  const pct = (n) => `${Math.round((n / top) * 1000) / 10}%`;
  const rows = spans.map((x) => {
    const cls = x.after > (maxSpan || Infinity) ? 'over' : x.after === 1 ? 'one' : '';
    const delta = x.after - x.before;
    return `<tr><th scope="row">${esc(x.manager || 'A manager')}</th><td style="width:55%"><div class="bar" role="img" aria-label="${esc(`${x.before} before, ${x.after} after`)}">
<div class="b" style="width:${pct(x.before)}"></div><div class="a ${cls}" style="width:${pct(x.after)}"></div>${maxSpan ? `<div class="lim" style="left:${pct(maxSpan)}" title="Wide-span limit ${esc(maxSpan)}"></div>` : ''}</div></td>
<td class="mut">${esc(x.before)} → <b>${esc(x.after)}</b> (${delta > 0 ? '+' : ''}${esc(delta)})</td></tr>`;
  }).join('');
  return `<table class="spans" data-testid="spans"><thead><tr><th scope="col">Manager</th><th scope="col">Direct reports</th><th scope="col">Before → after</th></tr></thead><tbody>${rows}</tbody></table>
<div class="legend"><span><i style="background:var(--mut);opacity:.45"></i>Before</span><span><i style="background:var(--acc)"></i>After</span><span><i style="background:var(--warn)"></i>Manager of one</span><span><i style="background:var(--bad)"></i>Over the wide-span limit${maxSpan ? ` (${esc(maxSpan)})` : ''}</span></div>`;
}

function reorgPage(me, c) {
  const s = c.scenario, k = c.summary;
  const kpi = (n, label, id) => `<div class="kpi"><b data-testid="${id}">${esc(n)}</b><span>${esc(label)}</span></div>`;
  const insights = c.warnings.length ? c.warnings.map((w) => `<div class="card ins ${esc(w.severity)}" data-testid="insight"><h3><span class="badge ${w.severity === 'error' ? 'denied' : 'open'}">${esc(w.severity)}</span> ${esc(w.title)}</h3>
<p>${esc(w.message)}</p><dl><dt>Why it matters</dt><dd>${esc(w.why_it_matters)}</dd><dt>What to do</dt><dd>${esc(w.next_step)}</dd></dl><p class="mut">${esc(w.rule_id)}</p></div>`).join('')
    : '<p class="msg ok">No checks fire on the new structure.</p>';
  const people = c.people.map((x) => `<tr><th scope="row">${x.name ? `${esc(x.name)} <span class="mut">${esc(x.public_id)}</span>` : '<span class="mut">Someone you may not see</span>'}</th>
<td>${esc(x.team_before)}${x.team_before !== x.team_after ? ` → <b>${esc(x.team_after)}</b>` : ''}</td>
<td>${esc(x.manager_before || 'none')}${x.manager_before !== x.manager_after ? ` → <b>${esc(x.manager_after || 'none')}</b>` : ''}</td>
<td>${x.changes.map((g) => `<span class="chg">${esc(g)}</span>`).join('')}${x.later_change ? '<span class="chg" style="border-color:var(--warn);color:var(--warn)">later change</span>' : ''}</td></tr>`).join('');
  return page(`Reorganisation: ${s.name}`, me, `<style>${REORG_CSS}</style><div class="reorg">
<p><a href="/reorg">All reorganisations</a></p>
<h1>${esc(s.name)}</h1>
<p class="mut">From <b data-testid="effective-date">${esc(s.effective_date)}</b> · ${esc(s.steps)} step${s.steps === 1 ? '' : 's'} · <span class="badge ${s.status === 'committed' ? 'approved' : 'open'}">${esc(s.status)}</span>${c.blocked ? ' · <span class="badge denied">blocked: fix the errors below</span>' : ''}</p>
<div class="kpis">${kpi(k.people_moving_team, 'people change team', 'kpi-team')}${kpi(k.people_changing_manager, 'people change manager (and approver)', 'kpi-manager')}${kpi(k.units_created, 'teams open', 'kpi-open')}${kpi(k.units_closed, 'teams close', 'kpi-close')}${kpi(k.managers_span_changing, 'managers\' spans change', 'kpi-spans')}</div>
<h2>Insights</h2>${insights}
<h2>Org chart around the change</h2>
<div class="charts"><div class="card"><h3>Before</h3>${reorgTree(c.chart.before, 'before')}</div><div class="card"><h3>After</h3>${reorgTree(c.chart.after, 'after')}</div></div>
<div class="legend"><span><i style="background:var(--acc)"></i>A team this reorganisation changes</span><span><i style="background:var(--ok)"></i>A new team</span><span>The number is the people directly in the team on the date.</span></div>
<h2>Spans of control</h2><div class="card">${reorgSpans(c.spans, c.max_span)}</div>
<h2>Who changes</h2><div class="card" style="overflow-x:auto">${c.people.length ? `<table class="people" data-testid="people"><thead><tr><th scope="col">Person</th><th scope="col">Team</th><th scope="col">Manager</th><th scope="col">Change</th></tr></thead><tbody>${people}</tbody></table>` : '<p class="mut">Nobody\'s team or manager changes.</p>'}
<p class="mut">The manager is also who approves the person's changes from the date.</p></div>
<p class="mut">A comparison writes nothing. HR submits the scenario with <code>hr_reorg_submit</code>; an HR partner and then the CHRO approve it, and the approval writes every change, dated, in one go.</p></div>`);
}

function reorgListPage(me, rows) {
  const list = rows.length ? `<ul class="list">${rows.map((r) => `<li><a href="/reorg/${esc(r.id)}">${esc(r.name)}</a> <span class="mut">from ${esc(r.effective_date)}</span> <span class="badge ${r.status === 'committed' ? 'approved' : r.status === 'discarded' ? 'denied' : 'open'}">${esc(r.status)}</span></li>`).join('')}</ul>`
    : '<p class="mut">No reorganisations you can see. HR partners and HR admins draft them.</p>';
  return page('Reorganisations', me, `<h1>Reorganisations</h1><div class="card">${list}</div>`);
}

function signInPage(error) {
  return page('Sign in', null, `<h1>Sign in</h1>${msg(error)}
<form class="card" method="post" action="/sign-in"><label for="email">Work email</label>
<input id="email" name="email" type="email" autocomplete="username" required placeholder="person42@demo.invalid">
<button type="submit">Sign in</button></form>
<p class="mut">Demo sign-in for the fictional seeded organisation: there is no password. Try <code>person42@demo.invalid</code>
(an employee) and then <code>person18@demo.invalid</code> (their manager).</p>`);
}

async function leavePage(me, data, flash) {
  const b = me.balance || {};
  const reqs = data.requests.map((r) => `<li data-request="${esc(r.leave_request_id)}"><span class="badge ${esc(r.status)}">${esc(r.status)}</span>
    <strong>${range(r.start_date, r.end_date)}</strong> &middot; ${fmtDays(r.days)}<br><span class="mut">Approver: ${esc(r.approver_name)}${r.reason ? ` &middot; ${esc(r.reason)}` : ''}${r.decision_comment ? ` &middot; &ldquo;${esc(r.decision_comment)}&rdquo;` : ''}</span>${['submitted', 'approved'].includes(r.status) ? `
    <form method="post" action="/leave/${esc(r.leave_request_id)}/cancel"><button class="ghost" type="submit">Cancel this leave</button></form>` : ''}</li>`).join('');
  return page('My leave', me, `<h1>My leave</h1>${flash || ''}
<section class="card" aria-label="Balance"><div class="stats">
<div><b data-testid="available">${esc(b.available ?? 0)}</b><span class="mut">available</span></div>
<div><b data-testid="pending">${esc(b.pending ?? 0)}</b><span class="mut">pending</span></div>
<div><b data-testid="taken">${esc(b.taken ?? 0)}</b><span class="mut">taken</span></div></div>
<p class="mut">${esc(b.plan_name || 'Annual leave')}: balance ${esc(b.balance ?? 0)} days. Manager: ${esc(me.manager_name || 'none')}. <a href="/leave/lines">How the balance was reached</a></p></section>
<h2>Ask for leave</h2>
<form class="card" method="post" action="/leave"><input type="hidden" name="key" value="${crypto.randomUUID()}">
<div class="row"><div><label for="start">First day</label><input id="start" name="start" type="date" required></div>
<div><label for="end">Last day</label><input id="end" name="end" type="date" required></div></div>
<label for="reason">Note for your manager <span class="mut">(optional)</span></label><input id="reason" name="reason" maxlength="200">
<button type="submit">Send request</button></form>
<h2>My requests</h2><div class="card">${reqs ? `<ul class="list">${reqs}</ul>` : '<p class="mut">No requests yet.</p>'}</div>`);
}

// HR-011: the employee's own page. Everything comes from me_overview(), which only ever returns the signed-in
// person's record; changes go through me_change_contact, me_change_preferred_name and the me_bank_change functions.
const txt = (v) => esc(v ?? '');
function mePage(me, o, flash, preview) {
  const jobs = (o.jobs || []).map((j) => `<li><strong>${txt(j.job_title || 'Job')}</strong> &middot; ${txt(j.org)}<br>
    <span class="mut">Worker ${txt(j.worker_number)} &middot; since ${txt(j.hire_date)} &middot; FTE ${txt(j.fte)} &middot; manager ${txt(j.manager || 'none')}</span></li>`).join('');
  const c = o.contact || {};
  const addr = c.home_address ? Object.values(c.home_address).filter(Boolean).join(', ') : '';
  const em = (o.emergency_contacts || []).map((e) => `<li>${txt(e.name)} <span class="mut">${txt(e.phone)}</span></li>`).join('');
  const off = (o.time_off || []).map((t) => `<li>${txt(t.name)}: <b>${txt(t.balance?.available ?? t.balance?.balance)}</b> days available</li>`).join('');
  const reqs = (o.open_requests || []).map((r) => `<li data-open-request="${txt(r.bp_instance_id)}"><strong>${txt(r.process)}</strong>
    <span class="mut">started ${txt(String(r.started).slice(0, 10))}</span><br>Waiting on <b data-testid="waiting-on">${txt(r.waiting_on || 'nobody (system step)')}</b>${r.step ? ` <span class="mut">(${txt(r.step)})</span>` : ''}</li>`).join('');
  const diff = preview ? `<div class="card" data-testid="contact-preview"><h2>Check the change</h2><ul class="diff">${preview.changes.map((d) =>
    `<li><b>${txt(d.field.replace('_', ' '))}</b>: ${txt(typeof d.before === 'object' && d.before ? Object.values(d.before).join(', ') : d.before) || '<span class="mut">empty</span>'} &rarr; ${txt(typeof d.after === 'object' && d.after ? Object.values(d.after).join(', ') : d.after) || '<span class="mut">empty</span>'}</li>`).join('')}</ul>
    <form method="post" action="/me/contact"><input type="hidden" name="personal_email" value="${txt(preview.form.personal_email)}"><input type="hidden" name="phone" value="${txt(preview.form.phone)}">
    <input type="hidden" name="confirm" value="1">${preview.fresh ? '' : '<label for="reauth-email">Sign in again: your work email</label><input id="reauth-email" name="email" type="email" autocomplete="username" required>'}
    <button type="submit">Save this change</button> <a href="/me">Start again</a></form></div>` : '';
  return page('Me', me, `<h1>${txt(o.preferred_name)}</h1>${flash || ''}
<section class="card" aria-label="Jobs"><h2>My job</h2>${jobs ? `<ul class="list">${jobs}</ul>` : '<p class="mut">No current job.</p>'}</section>
<section class="card" aria-label="Open requests"><h2>My open requests</h2>${reqs ? `<ul class="list">${reqs}</ul>` : '<p class="mut">Nothing waiting.</p>'}</section>
<section class="card" aria-label="Time off"><h2>Time off</h2>${off ? `<ul class="list">${off}</ul>` : '<p class="mut">No plans.</p>'}<p><a href="/leave">Ask for leave</a></p></section>
<section class="card" aria-label="Contact"><h2>Contact details</h2>
<p>Personal email: <b data-testid="personal-email">${txt(c.personal_email) || '<span class="mut">none</span>'}</b><br>Phone: <b data-testid="phone">${txt(c.phone) || '<span class="mut">none</span>'}</b>${addr ? `<br>Address: ${txt(addr)}` : ''}</p>
${diff || `<form method="post" action="/me/contact"><div class="row"><div><label for="personal_email">Personal email</label><input id="personal_email" name="personal_email" type="email" value="${txt(c.personal_email)}"></div>
<div><label for="phone">Phone</label><input id="phone" name="phone" type="tel" value="${txt(c.phone)}"></div></div><button type="submit">Check the change</button></form>`}
<h2>Emergency contacts</h2>${em ? `<ul class="list">${em}</ul>` : '<p class="mut">None recorded. HR adds them for now.</p>'}</section>
<section class="card" aria-label="Pay account"><h2>Pay account</h2><p>Paid into <b data-testid="pay-account">${txt(o.pay_account?.account) || '<span class="mut">no account</span>'}</b></p>
${(o.pay_account_changes || []).map((x) => `<p class="mut">Changes to ${txt(x.account)} from ${txt(x.from)}.</p>`).join('')}
${o.bank_change_request ? `<p class="msg ok">A change to ${txt(o.bank_change_request.account)} waits for your code.</p>` : ''}<p><a href="/me/bank">Change my pay account</a></p></section>
<section class="card" aria-label="Documents"><h2>Documents</h2><p class="mut">No documents yet.</p></section>
<section class="card" aria-label="My data"><h2>My data</h2><p><a href="/me/data">See everything held about me</a></p></section>`);
}

// SEC-011: "My data". Everything comes from my_data(), which takes no person and returns only the signed-in
// person's record, read with their own rights: what the row rules hide from them is not in it. The page lists each
// store with the rows shown, says how many stores are not shown here, and the download is the same document as JSON.
function myDataPage(me, d) {
  const label = (c) => `${txt(c.store.replace(/^public\./, '').replace(/_/g, ' '))}${c.role === 'names' ? ' <span class="mut">(names you)</span>' : ''}`;
  const held = (d.coverage || []).filter((c) => c.rows > 0);
  const rows = held.map((c) => `<li data-store="${txt(c.store)}">${label(c)}: <b>${txt(c.rows)}</b> ${c.rows === 1 ? 'row' : 'rows'}</li>`).join('');
  const empty = (d.coverage || []).length - held.length;
  const withheld = new Set((d.withheld || []).map((c) => c.store)).size;
  return page('My data', me, `<h1>My data</h1>
<p>What this system holds about you that you can see yourself, found from the database itself. Records that are about you are in the download in full. Where a record about someone or something else only names you (a request you approved, say), the download lists which record it is, not what it says.</p>
<section class="card" aria-label="What is held"><h2>What is held</h2><ul class="list" data-testid="my-data-stores">${rows}</ul>
<p class="mut">${txt(empty)} other ${empty === 1 ? 'place was' : 'places were'} checked and ${empty === 1 ? 'shows' : 'show'} nothing about you.</p>
<p class="mut" data-testid="my-data-withheld">${txt(withheld)} ${withheld === 1 ? 'place is' : 'places are'} not shown on this page (audit and delivery logs, and records you cannot open yourself). For a complete copy, ask the privacy officer.</p>
<p><a href="/me/data.json" download="my-data.json" data-testid="my-data-download">Download my data (JSON)</a></p></section>
<section class="card" aria-label="Your rights"><h2>Questions</h2><p>To ask for a complete copy, a correction or for your data to be erased, contact the privacy officer. Who read your pay, bank, ID or diversity data is in the download under <b>read_log</b>.</p></section>
<p><a href="/me">Back to my page</a></p>`);
}

function bankPage(me, o, flash, step = {}) {
  const fresh = step.fresh;
  const p = step.preview;
  const pending = o.bank_change_request;
  const confirm = pending ? `<form class="card" method="post" action="/me/bank/confirm" data-testid="confirm-form"><h2>Enter your code</h2>
<p>We sent a code to your ${txt(pending.code_channel.replace('_', ' '))}. Your new account ${txt(pending.account)} starts on <b>${txt(pending.effective_from)}</b>.</p>
<input type="hidden" name="request_id" value="${txt(pending.request_id)}"><label for="code">Code</label><input id="code" name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required>
<button type="submit">Confirm the change</button></form>
<form method="post" action="/me/bank/cancel"><input type="hidden" name="request_id" value="${txt(pending.request_id)}"><button class="ghost" type="submit">Cancel this change</button></form>` : '';
  const preview = p ? `<div class="card" data-testid="bank-preview"><h2>Check the change</h2>
<p>From <b data-testid="effective-from">${txt(p.effective_from)}</b>, pay goes to <b>${txt(p.new_account)}</b> instead of ${txt(p.current_account || 'no account')}.</p>
<p>The first pay period it applies to is <b data-testid="first-period">${txt(p.first_pay_period_start)} to ${txt(p.first_pay_period_end)}</b>. Your old account stays on record, ending the day before.</p>
<p class="mut">To finish you need ${txt((p.needs || []).join(' and '))}. We also tell your recent email and phone, your work email and your messages here, so you know if someone else tries this.</p>
${fresh ? `<form method="post" action="/me/bank"><input type="hidden" name="iban" value="${txt(step.form.iban)}"><input type="hidden" name="account_no" value="${txt(step.form.account_no)}">
<input type="hidden" name="sort_code" value="${txt(step.form.sort_code)}"><input type="hidden" name="from" value="${txt(step.form.from)}"><input type="hidden" name="submit" value="1">
<button type="submit">Send me the code</button></form>`
  : `<form method="post" action="/me/bank/reauth"><input type="hidden" name="iban" value="${txt(step.form.iban)}"><input type="hidden" name="account_no" value="${txt(step.form.account_no)}">
<input type="hidden" name="sort_code" value="${txt(step.form.sort_code)}"><input type="hidden" name="from" value="${txt(step.form.from)}">
<label for="email">Sign in again: your work email</label><input id="email" name="email" type="email" autocomplete="username" required><button type="submit">Sign in again</button></form>`}</div>` : '';
  return page('Pay account', me, `<h1>Change my pay account</h1>${flash || ''}
<p>Paid into <b>${txt(o.pay_account?.account) || 'no account'}</b>. Only you can change this, here: not by chat, email or an assistant.</p>
${confirm || preview || `<form class="card" method="post" action="/me/bank"><label for="iban">IBAN</label><input id="iban" name="iban" autocomplete="off">
<div class="row"><div><label for="sort_code">Sort code <span class="mut">(if no IBAN)</span></label><input id="sort_code" name="sort_code" autocomplete="off"></div>
<div><label for="account_no">Account number <span class="mut">(if no IBAN)</span></label><input id="account_no" name="account_no" autocomplete="off"></div></div>
<label for="from">Pay goes to the new account from</label><input id="from" name="from" type="date" required><button type="submit">Check the change</button></form>`}
<p><a href="/me">Back to my page</a></p>`);
}

// HR-005: the balance line by line, to today or a future date (projected lines are marked).
function linesPage(me, on, proj) {
  const rows = (proj.lines || []).map((l) => `<tr class="${esc(l.status)}"><td>${esc(l.effective_date)}</td><td>${esc(l.entry_type)}</td>
    <td>${esc(l.days)}</td><td><b>${esc(l.balance)}</b></td><td><span class="badge ${esc(l.status)}">${esc(l.status)}</span></td><td class="mut">${esc(l.note || '')}</td></tr>`).join('');
  return page('Balance', me, `<h1>Balance on ${esc(on)}</h1>
<form class="card" method="get" action="/leave/lines"><label for="date">Project to</label><input id="date" name="date" type="date" value="${esc(on)}"><button type="submit">Show</button></form>
<p><b data-testid="projected">${esc(proj.balance)}</b> days, ${esc(proj.available)} after pending requests.</p>
<div class="card"><table><thead><tr><th>Date</th><th>Line</th><th>Days</th><th>Balance</th><th>Status</th><th>Why</th></tr></thead><tbody>${rows}</tbody></table></div>`);
}

function approvalsPage(me, rows, flash, overlaps = {}) {
  const open = rows.filter((r) => r.task_status === 'open');
  const done = rows.filter((r) => r.task_status !== 'open');
  const item = (r, actions) => `<li data-task="${esc(r.bp_task_id)}"><span class="badge ${esc(r.task_status)}">${esc(r.task_status)}</span>
    <strong>${esc(r.requester_name)}</strong> &middot; ${range(r.start_date, r.end_date)} &middot; ${fmtDays(r.days)}<br>
    <span class="mut">${r.reason ? `${esc(r.reason)} &middot; ` : ''}${esc(r.available_days)} days available</span>${actions ? `
    <p class="mut" data-testid="overlap">${(overlaps[r.leave_request_id] || []).length ? 'Also off in the team: ' + overlaps[r.leave_request_id].map((o) => `${esc(o.person_name)} ${range(o.start_date, o.end_date)} (${esc(o.status)})`).join('; ') : 'Nobody else in the team is off then.'}</p>` : ''}${actions ? `
    <form method="post" action="/approvals/${esc(r.bp_task_id)}"><input type="hidden" name="key" value="${crypto.randomUUID()}">
    <label for="c-${esc(r.bp_task_id)}">Comment <span class="mut">(optional)</span></label><input id="c-${esc(r.bp_task_id)}" name="comment" maxlength="200">
    <div class="actions"><button name="decision" value="approve" type="submit">Approve</button><button class="deny" name="decision" value="deny" type="submit">Deny</button></div></form>` : ''}</li>`;
  return page('Approvals', me, `<h1>Approvals</h1>${flash || ''}
<h2>Waiting for you</h2><div class="card">${open.length ? `<ul class="list">${open.map((r) => item(r, true)).join('')}</ul>` : '<p class="mut">Nothing to approve.</p>'}</div>
<h2>Decided</h2><div class="card">${done.length ? `<ul class="list">${done.map((r) => item(r, false)).join('')}</ul>` : '<p class="mut">No decisions yet.</p>'}</div>`);
}

// HR-003: the one inbox (inbox_my_tasks / inbox_decide, migration 0020). One tap on a decision button decides; the
// optional comment field is above the buttons, so a decision takes one or two taps from the list.
function inboxPage(me, rows, delegations, flash) {
  const val = (v) => esc(v !== null && typeof v === 'object' ? JSON.stringify(v) : v);
  const diff = (d) => (Array.isArray(d) && d.length ? `<ul class="diff">${d.filter(Boolean).map((x) => `<li><span class="mut">${esc(x.field)}</span>: ${x.before == null ? '' : `${val(x.before)} &rarr; `}<strong>${val(x.after)}</strong></li>`).join('')}</ul>` : '');
  // A task the requester wrote: say so, and show what the process will actually act on.
  const own = (r) => (r.requester_written ? `<div class="mut" data-testid="requester-written">Written by the requester. The request itself: <code>${esc(JSON.stringify(r.input || {}))}</code></div>` : '');
  const panel = (c) => (c ? `<div class="panel" data-testid="context"><strong>${esc(c.label)}</strong>${(c.figures || []).filter(Boolean).map((f) => `<div><span class="mut">${esc(f.label)}</span> ${val(f.value)}</div>`).join('')}<div>${esc(c.result)}</div></div>` : '');
  const so = (r) => (r.decided_so_far && r.decided_so_far.length ? `<div class="mut">Already: ${r.decided_so_far.map((d) => `${esc(d.step_key)} ${esc(d.decision)}`).join(', ')}</div>` : '');
  const buttons = (r) => (['approval', 'review'].includes(r.step_type)
    ? `<button name="decision" value="approved" type="submit">Approve</button><button class="deny" name="decision" value="denied" type="submit">Deny</button>${r.bp_type === 'leave_request' ? '' : '<button class="ghost" name="decision" value="sent_back" type="submit">Send back</button>'}`
    : '<button name="decision" value="done" type="submit">Done</button>');
  const item = (r) => `<li data-task="${esc(r.task_id)}"><span class="badge open">${esc(r.waiting_on)}</span> <strong>${esc(r.summary)}</strong>
    ${r.on_behalf_of ? `<div class="mut">For ${esc(r.on_behalf_name || 'a colleague')}, delegated to you</div>` : ''}${own(r)}${diff(r.diff)}${panel(r.context)}${so(r)}
    <form method="post" action="/inbox/${esc(r.task_id)}"><input aria-label="Comment (optional)" name="comment" maxlength="200" placeholder="Comment (optional)">
    <div class="actions">${buttons(r)}</div></form></li>`;
  const dl = delegations.map((d) => `<li>${esc(d.direction)} ${esc(d.other_name)}: ${esc(d.from_date)} to ${esc(d.to_date)}${d.mine ? ` <form class="inline" method="post" action="/delegate/${esc(d.id)}/revoke"><button class="ghost" type="submit">Stop</button></form>` : ''}</li>`).join('');
  return page('Inbox', me, `<h1>Inbox</h1>${flash || ''}
<div class="card">${rows.length ? `<ul class="list">${rows.map(item).join('')}</ul>` : '<p class="mut">Nothing waiting for you.</p>'}</div>
<h2>Away? Hand your approvals to someone</h2>
<form class="card" method="post" action="/delegate"><label for="who">Their work email</label><input id="who" name="email" type="email" required>
<div class="row"><div><label for="dfrom">From</label><input id="dfrom" name="from" type="date" required></div>
<div><label for="dto">To</label><input id="dto" name="to" type="date" required></div></div><button type="submit">Delegate</button></form>
${dl ? `<div class="card"><ul class="list">${dl}</ul></div>` : ''}`);
}
const INBOX_SQL = `select t.*, (select preferred_name from person where id = t.on_behalf_of) as on_behalf_name from inbox_my_tasks() t`;
const DELEG_SQL = `select d.id, lower(d.valid_during)::text as from_date, (upper(d.valid_during) - 1)::text as to_date,
  d.delegator_person_id = core_person_id() as mine,
  case when d.delegator_person_id = core_person_id() then 'To' else 'From' end as direction,
  (select preferred_name from person where id = case when d.delegator_person_id = core_person_id() then d.delegate_person_id else d.delegator_person_id end) as other_name
  from task_delegation d where d.revoked_at is null and upper(d.valid_during) > current_date order by lower(d.valid_during)`;
async function inboxData(personId) {
  return asPerson(personId, async (c) => [(await c.query('select leave_me() as me')).rows[0].me,
    (await c.query(INBOX_SQL)).rows, (await c.query(DELEG_SQL)).rows]);
}

async function readBody(req, limit = 10_000) {
  let s = '';
  for await (const chunk of req) { s += chunk; if (s.length > limit) throw Object.assign(new Error('body too large'), { tooLarge: true }); }
  return Object.fromEntries(new URLSearchParams(s));
}
async function readJson(req) {
  let s = '';
  for await (const chunk of req) { s += chunk; if (s.length > 50_000) throw new Error('body too large'); }
  return JSON.parse(s || '{}');
}
const sendJson = (res, status, obj) => { res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' }); res.end(JSON.stringify(obj)); };
// No page here runs script or loads anything from elsewhere, so the policy allows inline styles and same-site forms only.
const CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'";
const send = (res, status, html, headers = {}) => { res.writeHead(status, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', 'content-security-policy': CSP, ...headers }); res.end(html); };
const redirect = (res, to, headers = {}) => { res.writeHead(303, { location: to, ...headers }); res.end(); };
const sessionCookie = (v, maxAge) => `leave_session=${encodeURIComponent(v)}; HttpOnly; SameSite=Strict; Path=/; Max-Age=${maxAge}`;

async function handle(req, res) {
  const url = new URL(req.url, 'http://local');
  const p = url.pathname;
  if (p === '/healthz') return send(res, 200, 'ok');
  const { personId, signedInAt } = sessionOf(cookies(req).leave_session);
  return request.run({ signedInAt }, async () => {
    // SEC-016: a session the database no longer takes for a person (revoked since it began, or refused by the
    // sign-in policy) is signed out here, whatever a page would have read through app.person_id.
    if (personId && !(await asPerson(personId, (c) => c.query('select core_person_id() is not null as ok'))).rows[0].ok)
      return p === '/sign-in' ? serve(req, res, url, p, null) : redirect(res, '/sign-in', { 'set-cookie': sessionCookie('', 0) });
    return serve(req, res, url, p, personId);
  });
}

async function serve(req, res, url, p, personId) {
  if (p === '/' ) return redirect(res, personId ? '/leave' : '/sign-in');
  if (p === '/sign-in' && req.method === 'GET') return send(res, 200, signInPage());
  if (p === '/sign-in' && req.method === 'POST') {
    const { email } = await readBody(req);
    const rows = await asPerson(null, (c) => c.query('select person_id from leave_demo_sign_in($1)', [email || '']).then((r) => r.rows));
    if (rows.length !== 1) return send(res, 401, signInPage('No seeded person has that work email.'));
    return redirect(res, '/leave', { 'set-cookie': sessionCookie(sign(`${rows[0].person_id}|${Math.floor(Date.now() / 1000)}`), 8 * 3600) });
  }
  if (p === '/sign-out' && req.method === 'POST') return redirect(res, '/sign-in', { 'set-cookie': sessionCookie('', 0) });
  if (!personId) return redirect(res, '/sign-in');

  // HR-002: POST /events?dry_run=true|false with {"type": "hire"|"change_job", "input": {...}} and an optional
  // Idempotency-Key header. A dry run (the default) returns the diff and writes nothing; dry_run=false submits it
  // for approval. Everything is decided by hr_event() in the database (migration 0026).
  if (p === '/events' && req.method === 'POST') {
    if (!/^application\/json\b/.test(req.headers['content-type'] || '')) return sendJson(res, 415, { error: 'send application/json' });
    let body;
    try { body = await readJson(req); } catch { return sendJson(res, 400, { error: 'the body is not JSON' }); }
    const dry = url.searchParams.get('dry_run') !== 'false';
    try {
      const r = await asPerson(personId, (c) => c.query('select hr_event($1, $2::jsonb, $3, $4) as r',
        [String(body.type || ''), JSON.stringify(body.input ?? {}), dry, req.headers['idempotency-key'] || null]).then((x) => x.rows[0].r));
      return sendJson(res, dry || r.replayed ? 200 : 201, r);
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      return sendJson(res, e.code === '42501' ? 403 : 422, { error: um });
    }
  }

  // HR-004: POST /bp/{event id}/correct with {"changes": {...}} and POST /bp/{event id}/rescind with {"reason": "..."}.
  // ?dry_run=true (the default) previews the change, later events and exported payroll periods; dry_run=false applies it.
  const fx = p.match(/^\/bp\/(\d+)\/(correct|rescind)$/);
  if (fx && req.method === 'POST') {
    if (!/^application\/json\b/.test(req.headers['content-type'] || '')) return sendJson(res, 415, { error: 'send application/json' });
    let body;
    try { body = await readJson(req); } catch { return sendJson(res, 400, { error: 'the body is not JSON' }); }
    const dry = url.searchParams.get('dry_run') !== 'false';
    try {
      const r = await asPerson(personId, (c) => (fx[2] === 'correct'
        ? c.query('select hr_correct($1, $2::jsonb, $3) as r', [fx[1], JSON.stringify(body.changes ?? {}), dry])
        : c.query('select hr_rescind($1, $2, $3) as r', [fx[1], body.reason ?? null, dry])).then((x) => x.rows[0].r));
      return sendJson(res, dry ? 200 : 201, r);
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      return sendJson(res, e.code === '42501' ? 403 : 422, { error: um });
    }
  }
  const tl = p.match(/^\/workers\/([^/]+)\/timeline$/);
  if (tl && req.method === 'GET') {
    if (!UUID.test(tl[1])) return sendJson(res, 404, { error: 'not found' });
    const known = url.searchParams.get('known_at');
    const rows = await asPerson(personId, (c) => c.query('select * from hr_timeline($1, coalesce($2::timestamptz, now()))',
      [tl[1], known || null]).then((x) => x.rows));
    return sendJson(res, 200, rows);
  }

  // HR-005: GET /balance?date=YYYY-MM-DD (JSON projection, line by line), GET /leave/{id}/overlap (the team's
  // overlapping absences, for the approver), POST /leave/{id}/cancel (form, or JSON with ?dry_run=true|false).
  if (p === '/balance' && req.method === 'GET') {
    const r = await asPerson(personId, (c) => c.query('select leave_projection(coalesce($1::date, current_date)) as r',
      [url.searchParams.get('date') || null]).then((x) => x.rows[0].r)).catch((e) => ({ error: userError(e) || 'error' }));
    return sendJson(res, r.error ? 422 : 200, r);
  }
  const ov = p.match(/^\/leave\/([^/]+)\/overlap$/);
  if (ov && req.method === 'GET') {
    if (!UUID.test(ov[1])) return sendJson(res, 404, { error: 'not found' });
    try {
      return sendJson(res, 200, await asPerson(personId, (c) => c.query('select * from leave_team_overlap($1)', [ov[1]]).then((x) => x.rows)));
    } catch (e) { const um = userError(e); if (!um) throw e; return sendJson(res, e.code === '42501' ? 403 : 422, { error: um }); }
  }
  const cx = p.match(/^\/leave\/([^/]+)\/cancel$/);
  if (cx && req.method === 'POST') {
    if (!UUID.test(cx[1])) return sendJson(res, 404, { error: 'not found' });
    const json = /^application\/json\b/.test(req.headers['content-type'] || '');
    const body = json ? await readJson(req).catch(() => ({})) : {};
    const dry = json && url.searchParams.get('dry_run') !== 'false';
    try {
      const r = await asPerson(personId, (c) => c.query('select leave_cancel($1, $2, $3) as r', [cx[1], body.reason ?? null, dry]).then((x) => x.rows[0].r));
      return json ? sendJson(res, dry ? 200 : 201, r) : redirect(res, '/leave?ok=' + encodeURIComponent('Leave cancelled.'));
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      return json ? sendJson(res, e.code === '42501' ? 403 : 422, { error: um }) : redirect(res, '/leave?err=' + encodeURIComponent(um));
    }
  }
  if (p === '/leave/lines' && req.method === 'GET') {
    const on = /^\d{4}-\d{2}-\d{2}$/.test(url.searchParams.get('date') || '') ? url.searchParams.get('date') : new Date().toISOString().slice(0, 10);
    const [me, proj] = await asPerson(personId, async (c) => [(await c.query('select leave_me() as me')).rows[0].me,
      (await c.query('select leave_projection($1::date) as r', [on])).rows[0].r]);
    return send(res, 200, linesPage(me, on, proj));
  }

  // HR-007: headcount page, its figures' rows, and the metric definitions.
  if ((p === '/reports/headcount' || p === '/reports/headcount.json' || p === '/reports/rows.json' || p === '/reports/metrics') && req.method === 'GET') {
    const on = /^\d{4}-\d{2}-\d{2}$/.test(url.searchParams.get('on') || '') ? url.searchParams.get('on') : new Date().toISOString().slice(0, 10);
    const by = REPORT_BY[url.searchParams.get('by')] ? url.searchParams.get('by') : 'company';
    const col = REPORT_BY[by];
    if (p === '/reports/rows.json') {
      const metric = url.searchParams.get('metric');
      const key = url.searchParams.get('key');
      const sql = REPORT_SQL[metric]?.(col);
      if (!sql || !(key === 'none' || UUID.test(key || ''))) return sendJson(res, 404, { error: 'not found' });
      const rows = await asPerson(personId, (c) => c.query(sql, [on, key === 'none' ? null : key]).then((x) => x.rows));
      return sendJson(res, 200, { metric, on, by, key, source: sql.replace(/\s+/g, ' '), parameters: [on, key === 'none' ? null : key], count: rows.length, rows });
    }
    const r = await asPerson(personId, async (c) => {
      const me = (await c.query('select leave_me() as me')).rows[0].me;
      const metrics = (await c.query('select * from rpt_metric order by code')).rows;
      if (p === '/reports/metrics') return { me, metrics };
      // One call each to the headcount and movement functions (row security makes them the costly part).
      const hc = (await c.query(`select ${col} as key, fte from rpt_headcount_on($1::date)`, [on])).rows;
      const mv = (await c.query(`select movement, case when movement = 'hire' and '${col}' = 'supervisory_org_id' then to_supervisory_org_id
          when '${col}' = 'supervisory_org_id' then from_supervisory_org_id else ${col === 'supervisory_org_id' ? 'null::uuid' : col} end as key
        from rpt_movements_between(date_trunc('month', $1::date)::date, $1::date) where movement in ('hire', 'termination')`, [on])).rows;
      const op = (await c.query('select supervisory_org_id as key from rpt_open_positions')).rows;
      const g = new Map();
      const at = (key) => { const k = key ?? ''; if (!g.has(k)) g.set(k, { key, headcount: 0, fte: 0, joiners: 0, leavers: 0, open_positions: by === 'supervisory_org' ? 0 : null }); return g.get(k); };
      for (const r of hc) { const x = at(r.key); x.headcount += 1; x.fte += Number(r.fte); }
      for (const r of mv) at(r.key)[r.movement === 'hire' ? 'joiners' : 'leavers'] += 1;
      if (by === 'supervisory_org') for (const r of op) at(r.key).open_positions += 1;
      const names = new Map((await c.query('select id, name from org_unit where id = any($1::uuid[])', [[...g.values()].map((x) => x.key).filter(Boolean)])).rows.map((r) => [r.id, r.name]));
      const groups = [...g.values()].map((x) => ({ ...x, fte: Math.round(x.fte * 100) / 100, name: names.get(x.key) }))
        .sort((a, b) => (a.name ?? '\uffff').localeCompare(b.name ?? '\uffff'));
      const total = { headcount: hc.length, fte: Math.round(hc.reduce((t, r) => t + Number(r.fte), 0) * 100) / 100,
        joiners: mv.filter((r) => r.movement === 'hire').length, leavers: mv.filter((r) => r.movement === 'termination').length, open_positions: op.length };
      const data_date = (await c.query(`select to_char(greatest((select max(recorded_at) from event_log), (select max(lower(recorded_during)) from employment_status)) at time zone 'UTC', 'YYYY-MM-DD HH24:MI "UTC"') as d`)).rows[0].d;
      return { me, metrics: metrics.filter((x) => ['headcount', 'fte', 'joiners', 'leavers', 'open_positions'].includes(x.code)), groups, total, on, by, data_date };
    });
    if (p === '/reports/metrics') return send(res, 200, metricsPage(r.me, r.metrics));
    if (p === '/reports/headcount.json') { const { me, ...rest } = r; return sendJson(res, 200, rest); }
    return send(res, 200, headcountPage(r.me, r));
  }

  // AI-009: GET /ask (saved=<id> or mine=<n> reruns a saved question), POST /ask (form), POST /ask/save, and
  // POST /ask.json {question, sql?, saved?} for tools. The SQL runs as the signed-in person (sub = their id, run.sh).
  if (p === '/ask' || p === '/ask/save' || p === '/ask.json') {
    // One question in flight per person, so one person's slow questions cannot hold the pool everyone else uses.
    if (ASKING.has(personId)) return p === '/ask.json' ? sendJson(res, 429, { error: 'one question at a time' })
      : send(res, 429, 'One question at a time: wait for your last question to finish.');
    ASKING.add(personId);
    let done;
    try { done = await askRoute(); } finally { ASKING.delete(personId); }
    if (done !== NOT_ASK) return done;
  }
  async function askRoute() {
    const mine = MY_SAVED.get(personId) ?? [];
    const meOf = () => asPerson(personId, async (c) => (await c.query('select leave_me() as me')).rows[0].me);
    const ask = async ({ question = '', sql = '', saved = '' }) => {
      if (saved) {
        const lib = LIBRARY.find((q) => q.id === saved);
        return lib ? rerun(askDb, personId, lib, { sub: personId, signed_in_at: request.getStore()?.signedInAt }) : { status: 'out_of_scope', question, reason: 'There is no saved question with that name.' };
      }
      return answer(askDb, { person_id: personId, sub: personId, signed_in_at: request.getStore()?.signedInAt, question: String(question).slice(0, 500), sql: String(sql || '').trim() || null });
    };
    if (p === '/ask.json' && req.method === 'POST') {
      if (!/^application\/json\b/.test(req.headers['content-type'] || '')) return sendJson(res, 415, { error: 'send application/json' });
      let body; try { body = await readJson(req); } catch { return sendJson(res, 400, { error: 'the body is not JSON' }); }
      if (!body || typeof body !== 'object' || Array.isArray(body)) return sendJson(res, 400, { error: 'send a JSON object' });
      if (!body.saved && !String(body.question || '').trim()) return sendJson(res, 400, { error: 'ask a question' });
      return sendJson(res, 200, await ask({ question: body.question, sql: body.sql, saved: body.saved }));
    }
    if (p === '/ask' && req.method === 'GET') {
      const saved = url.searchParams.get('saved'), n = url.searchParams.get('mine');
      const pick = saved ? LIBRARY.find((q) => q.id === saved) : (n != null && /^\d+$/.test(n) ? mine[Number(n)] : null);
      const a = pick ? await rerun(askDb, personId, pick, { sub: personId, signed_in_at: request.getStore()?.signedInAt }) : null;
      return send(res, 200, askPage(await meOf(), { a, mine, saved: pick ? 'yes' : '' }));
    }
    if (p === '/ask' && req.method === 'POST') {
      const f = await readBody(req);
      if (!String(f.question || '').trim()) return send(res, 400, askPage(await meOf(), { mine }));
      const a = await ask(f);
      return send(res, 200, askPage(await meOf(), { a, question: f.question, sql: f.sql || '', mine }));
    }
    if (p === '/ask/save' && req.method === 'POST') {
      let f;
      try { f = await readBody(req, 40_000); } catch (e) { if (e.tooLarge) return send(res, 413, 'That question and its SQL are too long to save.'); throw e; }
      const a = await ask({ question: f.question, sql: f.sql });
      if (a.status !== 'answered') return send(res, 422, askPage(await meOf(), { a, question: f.question, sql: f.sql || '', mine }));
      MY_SAVED.set(personId, [...mine, saveQuestion(a, { person_id: personId })].slice(-20));
      return redirect(res, `/ask?mine=${Math.min(mine.length, 19)}`);
    }
    return NOT_ASK;   // another method on these paths: fall through to the rest of the app, as before
  }

  // HR-014: reorganisation scenarios and their before and after.
  if (p === '/reorg' && req.method === 'GET') {
    const [me, rows] = await asPerson(personId, async (c) => [(await c.query('select leave_me() as me')).rows[0].me,
      (await c.query('select id, name, effective_date, status from hr_reorg_scenario order by effective_date desc, name')).rows]);
    return send(res, 200, reorgListPage(me, rows));
  }
  const ro = p.match(/^\/reorg\/([^/]+?)(\.json)?$/);
  if (ro && req.method === 'GET') {
    if (!UUID.test(ro[1])) return send(res, 404, 'not found');
    try {
      const [me, cmp] = await asPerson(personId, async (c) => [(await c.query('select leave_me() as me')).rows[0].me,
        (await c.query('select hr_reorg_compare($1) as r', [ro[1]])).rows[0].r]);
      return ro[2] ? sendJson(res, 200, cmp) : send(res, 200, reorgPage(me, cmp));
    } catch (e) {
      if (e.code === 'P0002') return ro[2] ? sendJson(res, 404, { error: 'not found' }) : send(res, 404, 'not found');
      throw e;
    }
  }

  // HR-011: the employee's own page. A re-authentication cookie (signed, 10 minutes) stands in for the identity
  // provider's auth_time claim in this demo; the database checks the claim, never a form field.
  const reauth = Number(unsign(cookies(req).leave_reauth)?.split(':')[1] || 0);
  const reauthClaims = unsign(cookies(req).leave_reauth)?.split(':')[0] === personId && Date.now() / 1000 - reauth < 600 ? { auth_time: reauth } : {};
  const meData = () => asPerson(personId, async (c) => [(await c.query('select leave_me() as me')).rows[0].me,
    (await c.query('select me_overview() as o')).rows[0].o]);
  if (p === '/me' && req.method === 'GET') {
    const fl = url.searchParams.get('ok') ? msg(url.searchParams.get('ok'), 'ok') : (url.searchParams.get('err') ? msg(url.searchParams.get('err')) : '');
    const [me, o] = await meData();
    return send(res, 200, mePage(me, o, fl));
  }
  if (p === '/me.json' && req.method === 'GET') {
    const q = url.searchParams.get('person');
    const o = await asPerson(personId, (c) => c.query('select me_overview($1::uuid) as o', [q && UUID.test(q) ? q : null]).then((x) => x.rows[0].o));
    return o ? sendJson(res, 200, o) : sendJson(res, 404, { error: 'not found' });
  }
  if ((p === '/me/data' || p === '/me/data.json') && req.method === 'GET') {
    const [me, d] = await asPerson(personId, async (c) => [(await c.query('select leave_me() as me')).rows[0].me,
      (await c.query('select my_data() as d')).rows[0].d]);
    if (p === '/me/data') return send(res, 200, myDataPage(me, d));
    res.setHeader('content-disposition', 'attachment; filename="my-data.json"');
    return sendJson(res, 200, d);
  }
  if (p === '/me/contact' && req.method === 'POST') {
    const f = await readBody(req);
    const form = { personal_email: f.personal_email ?? '', phone: f.phone ?? '' };
    let claims = reauthClaims;
    if (f.confirm && f.email) {                  // signing in again on the confirm step (same check as /me/bank/reauth)
      const who = await asPerson(null, (c) => c.query('select person_id from leave_demo_sign_in($1)', [f.email]).then((x) => x.rows));
      if (who.length === 1 && who[0].person_id === personId) claims = { auth_time: Math.floor(Date.now() / 1000) };
    }
    try {
      const r = await asPerson(personId, (c) => c.query('select me_change_contact(null, $1, $2, $3) as r', [form.personal_email, form.phone, !f.confirm]).then((x) => x.rows[0].r), claims);
      if (r.nothing_to_change) return redirect(res, '/me?ok=' + encodeURIComponent('Nothing to change.'));
      if (r.dry_run) { const [me, o] = await meData(); return send(res, 200, mePage(me, o, '', { ...r, form, fresh: !!claims.auth_time })); }
      return redirect(res, '/me?ok=' + encodeURIComponent('Contact details saved.'));
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      const [me, o] = await meData();
      return send(res, 422, mePage(me, o, msg(um)));
    }
  }
  if (p === '/me/bank' && req.method === 'GET') {
    const [me, o] = await meData();
    const fl = url.searchParams.get('ok') ? msg(url.searchParams.get('ok'), 'ok') : (url.searchParams.get('err') ? msg(url.searchParams.get('err')) : '');
    return send(res, 200, bankPage(me, o, fl));
  }
  if ((p === '/me/bank' || p === '/me/bank/reauth') && req.method === 'POST') {
    const f = await readBody(req);
    const form = { iban: f.iban || '', sort_code: f.sort_code || '', account_no: f.account_no || '', from: f.from || '' };
    let claims = reauthClaims, setCookie = {};
    if (p === '/me/bank/reauth') {
      // DEMO ONLY: like /sign-in, this demo takes the typed work email. A real deployment signs in again with the
      // identity provider (password, passkey or SSO with max_age) and passes the verified token's auth_time instead.
      const who = await asPerson(null, (c) => c.query('select person_id from leave_demo_sign_in($1)', [f.email || '']).then((x) => x.rows));
      if (who.length !== 1 || who[0].person_id !== personId) {
        const [me, o] = await meData();
        return send(res, 401, bankPage(me, o, msg('That is not your work email. Sign in again as yourself.')));
      }
      const now = Math.floor(Date.now() / 1000);
      claims = { auth_time: now };
      setCookie = { 'set-cookie': `leave_reauth=${encodeURIComponent(sign(`${personId}:${now}`))}; HttpOnly; SameSite=Strict; Path=/me; Max-Age=600` };
    }
    try {
      const submit = p === '/me/bank' && f.submit === '1';
      const r = await asPerson(personId, (c) => c.query('select me_bank_change($1, $2, $3, $4::date, $5) as r',
        [form.iban || null, form.sort_code || null, form.account_no || null, form.from || null, !submit]).then((x) => x.rows[0].r), claims);
      const [me, o] = await meData();
      if (!r.dry_run) { res.setHeader('set-cookie', setCookie['set-cookie'] || 'leave_reauth=; Path=/me; Max-Age=0'); return send(res, 201, bankPage(me, o, msg('We sent you a code.', 'ok'))); }
      return send(res, 200, bankPage(me, o, '', { preview: r, form, fresh: !!claims.auth_time }), setCookie);
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      const [me, o] = await meData();
      return send(res, 422, bankPage(me, o, msg(um)));
    }
  }
  if ((p === '/me/bank/confirm' || p === '/me/bank/cancel') && req.method === 'POST') {
    const f = await readBody(req);
    if (!UUID.test(f.request_id || '')) return send(res, 404, 'not found');
    try {
      const r = await asPerson(personId, (c) => (p.endsWith('confirm')
        ? c.query('select me_bank_change_confirm($1, $2) as r', [f.request_id, f.code || ''])
        : c.query('select me_bank_change_cancel($1) as r', [f.request_id])).then((x) => x.rows[0].r));
      if (r.status === 'confirmed') return redirect(res, '/me?ok=' + encodeURIComponent(`Your pay account changes on ${r.effective_from}.`));
      if (r.status === 'cancelled') return redirect(res, '/me/bank?ok=' + encodeURIComponent('Change cancelled.'));
      return redirect(res, '/me/bank?err=' + encodeURIComponent(r.reason || 'That did not work.'));
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      return redirect(res, '/me/bank?err=' + encodeURIComponent(um));
    }
  }

  const flash = url.searchParams.get('ok') ? msg(url.searchParams.get('ok'), 'ok') : (url.searchParams.get('err') ? msg(url.searchParams.get('err')) : '');
  if (p === '/leave' && req.method === 'GET') {
    const [me, requests] = await asPerson(personId, async (c) => [
      (await c.query('select leave_me() as me')).rows[0].me,
      (await c.query('select * from leave_my_requests()')).rows]);
    return send(res, 200, await leavePage(me, { requests }, flash));
  }
  if (p === '/leave' && req.method === 'POST') {
    const f = await readBody(req);
    try {
      await asPerson(personId, (c) => c.query('select leave_submit($1, $2, $3, $4, $5) as r',
        ['ANNUAL', f.start || null, f.end || null, f.reason || null, f.key || null]));
      return redirect(res, '/leave?ok=' + encodeURIComponent('Request sent to your manager.'));
    } catch (e) {
      const m = userError(e); if (!m) throw e;
      const [me, requests] = await asPerson(personId, async (c) => [
        (await c.query('select leave_me() as me')).rows[0].me, (await c.query('select * from leave_my_requests()')).rows]);
      return send(res, 422, await leavePage(me, { requests }, msg(m)));
    }
  }
  if (p === '/approvals' && req.method === 'GET') {
    const [me, rows, overlaps] = await asPerson(personId, async (c) => {
      const list = (await c.query('select * from leave_my_approvals()')).rows;
      const o = {};
      for (const r of list.filter((x) => x.task_status === 'open')) o[r.leave_request_id] = (await c.query('select * from leave_team_overlap($1)', [r.leave_request_id])).rows;
      return [(await c.query('select leave_me() as me')).rows[0].me, list, o];
    });
    return send(res, 200, approvalsPage(me, rows, flash, overlaps));
  }
  const m = p.match(/^\/approvals\/([^/]+)$/);
  if (m && req.method === 'POST') {
    const f = await readBody(req);
    if (!UUID.test(m[1])) return send(res, 404, 'not found');
    try {
      const r = await asPerson(personId, (c) => c.query('select leave_decide($1, $2, $3, $4) as r',
        [m[1], f.decision || null, f.comment || null, f.key || null]).then((x) => x.rows[0].r));
      return redirect(res, '/approvals?ok=' + encodeURIComponent(`Request ${r.status}.`));
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      const [me, rows] = await asPerson(personId, async (c) => [
        (await c.query('select leave_me() as me')).rows[0].me, (await c.query('select * from leave_my_approvals()')).rows]);
      return send(res, 422, approvalsPage(me, rows, msg(um)));
    }
  }
  if (p === '/inbox' && req.method === 'GET') {
    const [me, rows, dels] = await inboxData(personId);
    return send(res, 200, inboxPage(me, rows, dels, flash));
  }
  const ti = p.match(/^\/inbox\/([^/]+)$/);
  if (ti && req.method === 'POST') {
    const f = await readBody(req);
    if (!UUID.test(ti[1])) return send(res, 404, 'not found');
    try {
      const r = await asPerson(personId, (c) => c.query('select inbox_decide($1, $2, $3) as r',
        [ti[1], f.decision || null, f.comment || null]).then((x) => x.rows[0].r));
      return redirect(res, '/inbox?ok=' + encodeURIComponent(`Done: ${r.decision.replace('_', ' ')}.`));
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      const [me, rows, dels] = await inboxData(personId);
      return send(res, 422, inboxPage(me, rows, dels, msg(um)));
    }
  }
  if (p === '/delegate' && req.method === 'POST') {
    const f = await readBody(req);
    try {
      await asPerson(personId, async (c) => {
        const who = (await c.query('select person_id from leave_demo_sign_in($1)', [f.email || ''])).rows;
        if (who.length !== 1) throw Object.assign(new Error('No seeded person has that work email.'), { code: '22023' });
        await c.query('select inbox_delegate($1, $2, $3)', [who[0].person_id, f.from || null, f.to || null]);
      });
      return redirect(res, '/inbox?ok=' + encodeURIComponent('Delegated.'));
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      const [me, rows, dels] = await inboxData(personId);
      return send(res, 422, inboxPage(me, rows, dels, msg(um)));
    }
  }
  const rv = p.match(/^\/delegate\/(\d+)\/revoke$/);
  if (rv && req.method === 'POST') {
    try {
      await asPerson(personId, (c) => c.query('select inbox_revoke_delegation($1)', [rv[1]]));
    } catch (e) {
      const um = userError(e); if (!um) throw e;
      const [me, rows, dels] = await inboxData(personId);
      return send(res, 422, inboxPage(me, rows, dels, msg(um)));
    }
    return redirect(res, '/inbox?ok=' + encodeURIComponent('Delegation stopped.'));
  }
  return send(res, 404, page('Not found', null, '<h1>Not found</h1><p><a href="/">Start again</a></p>'));
}

http.createServer((req, res) => handle(req, res).catch((e) => {
  console.error(e);
  if (!res.headersSent) send(res, 500, page('Error', null, '<h1>Something went wrong</h1><p class="mut">The server log has the details.</p>'));
})).listen(PORT, HOST, () => console.log(`leave slice on http://${HOST}:${PORT}/ (sign in as person42@demo.invalid, then person18@demo.invalid)`));
