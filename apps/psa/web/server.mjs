#!/usr/bin/env node
// PSA-006: the project budget, actuals and margin page. Start it with apps/psa/web/run.sh (README.md next to this file).
// Binds 127.0.0.1 only: demo sign-in, never deploy it.
//
// Every read is a database call made as a login role that holds only core_app, with the signed-in person's token
// claims set for that one transaction: get_project_health decides who may see a project and whether cost shows at
// actual or standard. The server never computes a figure.
import http from 'node:http';
import crypto from 'node:crypto';
import pg from 'pg';
import { sessionClaims } from '../../../mcp/act/claims.mjs';
import { CSS as PAGE_CSS, esc, renderDigest, renderProject } from './render.mjs';

const PORT = Number(process.env.PSA_WEB_PORT || 4200);
const HOST = process.env.PSA_WEB_HOST || '127.0.0.1';
const SECRET = crypto.randomBytes(32);
const pool = new pg.Pool({ connectionString: process.env.PSA_DATABASE_URL, max: 5 });
pg.types.setTypeParser(1082, (v) => v);

const sign = (v) => `${v}.${crypto.createHmac('sha256', SECRET).update(v).digest('base64url')}`;
const unsign = (s) => {
  const i = s?.lastIndexOf('.') ?? -1;
  if (i < 1) return null;
  const v = s.slice(0, i);
  const want = Buffer.from(sign(v)), got = Buffer.from(s);
  return want.length === got.length && crypto.timingSafeEqual(want, got) ? v : null;
};
const cookies = (req) => Object.fromEntries((req.headers.cookie || '').split(';').map((c) => c.trim().split('=')).filter((p) => p[0]).map(([k, ...v]) => [k, decodeURIComponent(v.join('='))]));
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const CODE = /^[A-Z]{2,5}-\d{3}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

// The session cookie holds '<person id>|<epoch seconds the session started>', signed. The start time goes to the
// database as iat (SEC-016): a session that began before the person's sessions were revoked is refused there.
const sessionOf = (cookie) => {
  const [id, at] = (unsign(cookie) || '').split('|');
  return UUID.test(id || '') && /^\d{9,11}$/.test(at || '') ? { me: id, signedInAt: Number(at) } : { me: null, signedInAt: null };
};

async function asPerson(session, fn) {
  const personId = session?.me ?? null;
  const c = await pool.connect();
  try {
    await c.query('begin');
    await c.query("select set_config('search_path', 'psa, public', true)");
    await c.query("select set_config('request.jwt.claims', $1, true)", [personId ? JSON.stringify(sessionClaims(personId, { signed_in_at: session.signedInAt })) : '']);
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

const BASE_CSS = `
:root{--bg:#fafaf9;--card:#fff;--fg:#1c1917;--mut:#57534e;--line:#e7e5e4;--acc:#1d4ed8;--acc-fg:#fff;--ok:#15803d;--bad:#b91c1c}
@media (prefers-color-scheme:dark){:root{--bg:#0c0a09;--card:#1c1917;--fg:#f5f5f4;--mut:#a8a29e;--line:#292524;--acc:#93b4ff;--acc-fg:#0c0a09;--ok:#4ade80;--bad:#f87171}}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
header{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between;padding:12px 16px;border-bottom:1px solid var(--line);background:var(--card)}
header a{color:var(--acc)}main{max-width:820px;margin:0 auto;padding:16px}h1{font-size:1.4rem;margin:.2em 0}h2{font-size:1.1rem;margin:1.4em 0 .4em}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin:12px 0}.mut{color:var(--mut)}
input{font:inherit;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);width:100%}
button{font:inherit;padding:8px 16px;border-radius:8px;border:1px solid var(--acc);background:var(--acc);color:var(--acc-fg);cursor:pointer;margin-top:12px}
.msg{padding:10px 12px;border-radius:8px;border:1px solid var(--bad);color:var(--bad)}.msg.ok{border-color:var(--ok);color:var(--ok)}h3{font-size:1rem;margin:1em 0 .3em}ul.projects{list-style:none;padding:0}ul.projects li{padding:8px 0;border-top:1px solid var(--line)}`;

const page = (title, body, signedIn) => `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)}</title><style>${BASE_CSS}${PAGE_CSS}</style></head><body><header><strong>Projects</strong>${signedIn
  ? '<nav><a href="/projects">My projects</a> <a href="/digest">Time approved by rule</a> <form style="display:inline" method="post" action="/sign-out"><button style="margin:0" type="submit">Sign out</button></form></nav>' : ''}</header><main>${body}</main></body></html>`;

const signInPage = (err) => page('Sign in', `${err ? `<p class="msg">${esc(err)}</p>` : ''}<form class="card" method="post" action="/sign-in">
<label for="email">Work email</label><input id="email" name="email" type="email" required placeholder="consultant56@demo-consulting.invalid">
<button type="submit">Sign in</button></form><p class="mut">Demo sign-in for the fictional consulting practice; no password.
Try <code>consultant56@demo-consulting.invalid</code> (manages PRJ-002) or <code>consultant55@demo-consulting.invalid</code> (the resource manager, who sees every project).</p>`);

const send = (res, code, html, headers = {}) => { res.writeHead(code, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', 'x-frame-options': 'DENY', ...headers }); res.end(html); };
const redirect = (res, to, headers = {}) => { res.writeHead(303, { location: to, ...headers }); res.end(); };
const readBody = (req) => new Promise((ok) => { let b = ''; req.on('data', (c) => { b += c; if (b.length > 1e4) req.destroy(); }); req.on('end', () => ok(Object.fromEntries(new URLSearchParams(b)))); });
const sessionCookie = (v, age) => `psa_s=${encodeURIComponent(v ? sign(v) : '')}; HttpOnly; SameSite=Strict; Path=/; Max-Age=${age}`;

async function handle(req, res) {
  const url = new URL(req.url, 'http://x');
  let session = sessionOf(cookies(req).psa_s), me = session.me;
  // SEC-016: a session the database no longer takes for a person (revoked since it began, or refused by the sign-in
  // policy) is signed out.
  if (me && !(await asPerson(session, (c) => c.query('select core_person_id() is not null as ok'))).rows[0].ok) {
    if (url.pathname !== '/sign-in') return redirect(res, '/sign-in', { 'set-cookie': sessionCookie('', 0) });
    session = { me: null, signedInAt: null }; me = null;
  }
  if (url.pathname === '/') return redirect(res, me ? '/projects' : '/sign-in');
  if (url.pathname === '/sign-in' && req.method === 'GET') return send(res, 200, signInPage());
  if (url.pathname === '/sign-in' && req.method === 'POST') {
    const { email } = await readBody(req);
    const rows = await asPerson(null, (c) => c.query('select person_id from leave_demo_sign_in($1)', [email || '']).then((r) => r.rows));
    if (rows.length !== 1) return send(res, 401, signInPage('No seeded person has that work email.'));
    return redirect(res, '/projects', { 'set-cookie': sessionCookie(`${rows[0].person_id}|${Math.floor(Date.now() / 1000)}`, 8 * 3600) });
  }
  if (url.pathname === '/sign-out' && req.method === 'POST') return redirect(res, '/sign-in', { 'set-cookie': sessionCookie('', 0) });
  if (!me) return redirect(res, '/sign-in');
  if (url.pathname === '/projects') {
    const rows = await asPerson(session, (c) => c.query('select code, name from my_health_projects()').then((r) => r.rows));
    const list = rows.map((r) => `<li><a href="/projects/${esc(r.code)}">${esc(r.code)} ${esc(r.name)}</a></li>`).join('');
    return send(res, 200, page('My projects', `<h1>Projects you run or bill</h1>${list ? `<ul class="projects">${list}</ul>` : '<p class="mut">None.</p>'}`, true));
  }
  if (url.pathname === '/digest' && req.method === 'GET') {
    const week = url.searchParams.get('week');
    if (week && !DATE.test(week)) return send(res, 400, page('Bad date', '<p class="msg">Give the week as YYYY-MM-DD.</p>', true));
    const d = await asPerson(session, (c) => c.query("select time_rule_digest(coalesce($1::date, current_date - 7)) as d", [week]).then((r) => r.rows[0].d));
    const note = url.searchParams.get('done') ? '<p class="msg ok">Pulled back: it is now in the inbox of the person you named.</p>' : '';
    return send(res, 200, page('Time approved by rule', note + renderDigest(d), true));
  }
  if (url.pathname === '/digest/pull-back' && req.method === 'POST') {
    const { entry, reason, to, week } = await readBody(req);
    if (!UUID.test(entry || '') || (week && !DATE.test(week))) return send(res, 400, page('Bad request', '<p class="msg">Bad request.</p>', true));
    try {
      await asPerson(session, async (c) => {
        let toId = null;
        if (to) {
          const r = await c.query('select person_id from leave_demo_sign_in($1)', [to]);
          if (r.rows.length !== 1) { const e = new Error('No seeded person has that work email.'); e.code = '22023'; throw e; }
          toId = r.rows[0].person_id;
        }
        await c.query('select pull_back_time($1, $2, $3)', [entry, reason || '', toId]);
      });
      return redirect(res, `/digest?week=${encodeURIComponent(week || '')}&done=1`);
    } catch (e) {
      if (e.code && /^(22|42501)/.test(e.code)) return send(res, 400, page('Not pulled back', `<p class="msg">${esc(e.message)}</p><p><a href="/digest?week=${esc(week || '')}">Back to the digest</a></p>`, true));
      throw e;
    }
  }
  const m = url.pathname.match(/^\/projects\/([^/]+)$/);
  if (m && CODE.test(m[1])) {
    const asOf = url.searchParams.get('as_of');
    if (asOf && !DATE.test(asOf)) return send(res, 400, page('Bad date', '<p class="msg">Give the date as YYYY-MM-DD.</p>', true));
    try {
      const h = await asPerson(session, (c) => c.query(`select get_project_health(p.id, coalesce($2::date, current_date)) as h
        from project p where p.code = $1`, [m[1], asOf]).then((r) => r.rows[0]?.h));
      if (!h) return send(res, 404, page('Not found', '<p class="msg">No such project.</p>', true));
      return send(res, 200, page(`${h.project.code} health`, renderProject(h), true));
    } catch (e) {
      if (e.code === '42501') return send(res, 403, page('Not yours', '<p class="msg">You neither run nor bill this project.</p>', true));
      throw e;
    }
  }
  return send(res, 404, page('Not found', '<p class="msg">Not found.</p>', true));
}

http.createServer((req, res) => handle(req, res).catch((e) => { console.error(e); send(res, 500, page('Error', '<p class="msg">Something went wrong.</p>')); }))
  .listen(PORT, HOST, () => console.log(`project pages on http://${HOST}:${PORT}/`));
