#!/usr/bin/env node
// HR-021: the first usable slice. A seeded employee signs in, asks for leave, their manager approves or denies it.
// Start it with apps/leave/run.sh (README.md next to this file). Binds 127.0.0.1 only: demo sign-in, never deploy it.
//
// Every read and write is a call to a database function from blueprint/core/migrations/0010_leave_request.sql,
// made as a login role that holds only core_app, with app.person_id set for that one transaction. The server never
// touches a table directly, so what a person can see and do is decided in the database.
import http from 'node:http';
import crypto from 'node:crypto';
import pg from 'pg';

const PORT = Number(process.env.LEAVE_PORT || 4100);
const HOST = process.env.LEAVE_HOST || '127.0.0.1';
const SECRET = crypto.randomBytes(32);         // sessions end when the server restarts
const pool = new pg.Pool({ connectionString: process.env.LEAVE_DATABASE_URL, max: 5 });
pg.types.setTypeParser(1082, (v) => v);         // date stays YYYY-MM-DD
pg.types.setTypeParser(1700, (v) => Number(v)); // numeric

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

// Run fn(client) in one transaction as the signed-in person.
async function asPerson(personId, fn) {
  const c = await pool.connect();
  try {
    await c.query('begin');
    await c.query("select set_config('app.person_id', $1, true)", [personId || '']);
    // The core stamps the actor from token claims (SEC-028), and a core_app login without them cannot write an
    // event (FIN-023). run.sh gives each demo person auth_user_id = id, so the subject is the person id.
    await c.query("select set_config('request.jwt.claims', $1, true)", [personId ? JSON.stringify({ sub: personId }) : '']);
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
    ? `<nav><a href="/leave">My leave</a><a href="/inbox">Inbox</a><a href="/approvals">Approvals${me.open_approvals ? ` (${me.open_approvals})` : ''}</a>
       <span class="mut">${esc(me.name)}</span><form class="inline" method="post" action="/sign-out"><button class="ghost" type="submit">Sign out</button></form></nav>`
    : '';
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)}</title><style>${CSS}</style></head><body><header><strong>Leave</strong>${nav}</header><main>${body}</main></body></html>`;
}
const fmtDays = (n) => `${Number(n)} day${Number(n) === 1 ? '' : 's'}`;
const range = (a, b) => (a === b ? esc(a) : `${esc(a)} to ${esc(b)}`);
const msg = (m, kind = 'err') => (m ? `<div class="msg ${kind}" role="${kind === 'err' ? 'alert' : 'status'}">${esc(m)}</div>` : '');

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

async function readBody(req) {
  let s = '';
  for await (const chunk of req) { s += chunk; if (s.length > 10_000) throw new Error('body too large'); }
  return Object.fromEntries(new URLSearchParams(s));
}
async function readJson(req) {
  let s = '';
  for await (const chunk of req) { s += chunk; if (s.length > 50_000) throw new Error('body too large'); }
  return JSON.parse(s || '{}');
}
const sendJson = (res, status, obj) => { res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' }); res.end(JSON.stringify(obj)); };
const send = (res, status, html, headers = {}) => { res.writeHead(status, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', ...headers }); res.end(html); };
const redirect = (res, to, headers = {}) => { res.writeHead(303, { location: to, ...headers }); res.end(); };
const sessionCookie = (v, maxAge) => `leave_session=${encodeURIComponent(v)}; HttpOnly; SameSite=Strict; Path=/; Max-Age=${maxAge}`;

async function handle(req, res) {
  const url = new URL(req.url, 'http://local');
  const p = url.pathname;
  if (p === '/healthz') return send(res, 200, 'ok');
  const personId = unsign(cookies(req).leave_session);

  if (p === '/' ) return redirect(res, personId ? '/leave' : '/sign-in');
  if (p === '/sign-in' && req.method === 'GET') return send(res, 200, signInPage());
  if (p === '/sign-in' && req.method === 'POST') {
    const { email } = await readBody(req);
    const rows = await asPerson(null, (c) => c.query('select person_id from leave_demo_sign_in($1)', [email || '']).then((r) => r.rows));
    if (rows.length !== 1) return send(res, 401, signInPage('No seeded person has that work email.'));
    return redirect(res, '/leave', { 'set-cookie': sessionCookie(sign(rows[0].person_id), 8 * 3600) });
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
