// HTML for the Connections page (CONN-001), on the shared design system's CSS (design/dist/design.mjs) under the
// response's CSP nonce. Plain forms, no script: every action is a POST with a sealed form token, answered by a
// redirect back here with a message code from MESSAGES (never text taken from the request). Secret fields are
// write-only: the page never holds a stored secret, only whether one is stored.
import { css, siteHeader, siteFooter } from '../design/dist/design.mjs';
import { METHODS, KINDS } from './store.mjs';
import { suggestServicesHost } from './workday.mjs';
import { jobEligibility, BROKER_WORKFLOWS } from './eligibility.mjs';

const esc = (s) => String(s ?? '').replace(/[<>&"']/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&#39;' }[c]));

export const MESSAGES = Object.freeze({
  saved: ['good', 'Saved.'],
  signed_in: ['good', 'Signed in.'],
  saved_tested: ['good', 'Saved, and the connection test passed.'],
  saved_test_failed: ['critical', 'Saved, but the connection test failed. See the note on the connection.'],
  saved_authorise: ['info', 'Saved. Now press Authorise to sign in to Workday.'],
  test_passed: ['good', 'Connection test passed.'],
  test_failed: ['critical', 'Connection test failed. See the note on the connection.'],
  authorised: ['good', 'Authorised. Workday issued a refresh token, stored encrypted.'],
  authorise_refused: ['critical', 'Workday sign-in did not complete.'],
  authorise_token_failed: ['critical', 'Workday did not issue a token. Check the API client\'s redirect URI, grant type and secret.'],
  no_refresh_token: ['critical', 'Workday issued no refresh token. Enable refresh tokens on the API client and authorise again.'],
  changed_during_sign_in: ['warning', 'The connection changed during sign-in. Authorise again.'],
  needs_client: ['warning', 'Add the API client id and secret first.'],
  not_oauth: ['warning', 'Only "Authorise (Workday sign-in)" connections use the Authorise button.'],
  made_default: ['good', 'Default connection changed.'],
  deleted: ['good', 'Connection deleted, with its stored secrets.'],
  delete_confirm: ['warning', 'To delete, type the tenant name exactly.'],
  form_expired: ['warning', 'The page was open too long. Try again.'],
  not_found: ['warning', 'That connection no longer exists.'],
  bad_request: ['critical', 'The form could not be read.'],
  bad_label: ['critical', 'Name: 1 to 80 letters, numbers, spaces or simple punctuation.'],
  bad_host: ['critical', 'Hosts must be Workday tenant hosts, such as name.wd5.myworkday.com or wd2-impl.workday.com.'],
  bad_host_pair: ['critical', 'The sign-in host and the services host must be in the same data centre (for example name.wd5.myworkday.com and name-services1.wd5.myworkday.com).'],
  bad_report_owner: ['critical', 'The report owner must be one Workday user name (letters, digits, _ $ ~ @ -).'],
  needs_owner_of_record: ['critical', 'Name the person or role accountable for this service account (owner of record).'],
  needs_grant: ['critical', 'Say what this service account is granted (its security group or domains), in 3 to 400 characters.'],
  changed_meanwhile: ['warning', 'Someone or something changed this connection while you were editing it. Nothing was saved; check it and try again.'],
  resealed: ['good', 'Every stored secret is now sealed under the current key. CONNECTIONS_SEALING_KEY_OLD can be removed.'],
  resealed_some_unreadable: ['warning', 'Re-sealed what could be opened. Some connections hold secrets no key opens: set them up again.'],
  bad_tenant: ['critical', 'Tenant name: letters, numbers and underscores only.'],
  bad_method: ['critical', 'Pick a sign-in method.'],
  bad_kind: ['critical', 'Pick what kind of tenant this is.'],
  bad_secret: ['critical', 'A secret was too long or had line breaks.'],
  bad_username: ['critical', 'User name: letters, numbers and . _ @ + - only.'],
  bad_client_id: ['critical', 'Client id: letters, numbers and . _ ~ - only.'],
  worker_client_mismatch: ['critical', 'The site\'s own API client only works for its own tenant and hosts.'],
});

const STATUS = {
  ready: ['good', 'Ready'], untested: ['info', 'Not tested'], needs_authorise: ['warning', 'Needs Authorise'],
  needs_credentials: ['warning', 'Needs credentials'], failing: ['critical', 'Failing'],
};

const PAGE_CSS = `
.cn-form{display:grid;gap:var(--space-3);grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
.cn-form label{display:grid;gap:var(--space-1);font-size:var(--fs-sm);color:var(--ink-2)}
.cn-form input,.cn-form select{font:inherit;padding:var(--space-2);border:1px solid var(--line-strong);border-radius:var(--radius-sm);background:var(--surface);color:var(--ink)}
.cn-form .cn-wide{grid-column:1/-1}
.cn-form fieldset{grid-column:1/-1;border:1px solid var(--line);border-radius:var(--radius-md);padding:var(--space-3);display:grid;gap:var(--space-3);grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
.cn-form legend{font-size:var(--fs-sm);color:var(--ink-2);padding:0 var(--space-1)}
.cn-check{display:flex!important;align-items:center;gap:var(--space-2)}
.cn-actions{display:flex;flex-wrap:wrap;gap:var(--space-2);align-items:center;margin-top:var(--space-3)}
.cn-actions form{display:flex;gap:var(--space-2);align-items:center}
.cn-actions input[type=text]{font:inherit;padding:var(--space-1) var(--space-2);border:1px solid var(--line-strong);border-radius:var(--radius-sm);width:12ch}
.cn-meta{color:var(--ink-2);font-size:var(--fs-sm);overflow-wrap:anywhere}
.cn-focus{outline:2px solid var(--focus);outline-offset:2px}
details>summary{cursor:pointer;color:var(--accent);margin-top:var(--space-3)}
code{font-family:var(--font-mono);font-size:var(--fs-sm);overflow-wrap:anywhere}
`;

function hidden(form, id) { return `<input type="hidden" name="form" value="${esc(form)}">${id ? `<input type="hidden" name="id" value="${esc(id)}">` : ''}`; }

function connForm(form, c, workerClient) {
  const s = c?.settings || {};
  const v = (k) => esc(c?.[k] ?? '');
  const stored = (k) => (c?.has_creds ? 'stored; leave blank to keep' : '');
  const methodOpts = Object.entries(METHODS).map(([k, m]) => `<option value="${k}"${c?.method === k ? ' selected' : ''}>${esc(m.label)}</option>`).join('');
  const kindOpts = KINDS.map((k) => `<option value="${k}"${(c?.env_kind || 'sandbox') === k ? ' selected' : ''}>${k}</option>`).join('');
  const wc = workerClient ? `<label class="cn-check cn-wide"><input type="checkbox" name="worker_client"${s.worker_client ? ' checked' : ''}> Use this site's own API client (only for ${esc(workerClient.tenant)} on ${esc(workerClient.ui_host)})</label>` : '';
  return `<form method="post" action="/connections/save" class="cn-form" autocomplete="off">${hidden(form, c?.id)}
<label>Name<input name="label" required maxlength="80" value="${v('label')}" placeholder="Acme sandbox"></label>
<label>Kind<select name="env_kind">${kindOpts}</select></label>
<label>Sign-in host<input name="ui_host" required value="${v('ui_host')}" placeholder="name.wd5.myworkday.com"></label>
<label>Services host<input name="services_host" required value="${v('services_host') || esc(suggestServicesHost(c?.ui_host))}" placeholder="name-services1.wd5.myworkday.com"></label>
<label>Tenant name<input name="tenant" required value="${v('tenant')}" placeholder="acme_preview"></label>
<label>Sign-in method<select name="method">${methodOpts}</select></label>
<fieldset><legend>Authorise or refresh token: an API client registered in the tenant</legend>
${wc}<label>Client id<input name="client_id" value="${esc(s.client_id || '')}" spellcheck="false"></label>
<label>Client secret<input type="password" name="client_secret" autocomplete="new-password" placeholder="${stored()}"></label>
<label>Refresh token (refresh token method only)<input type="password" name="refresh_token" autocomplete="new-password" placeholder="${stored()}"></label>
<label class="cn-check"><input type="checkbox" name="pkce"${s.pkce ? ' checked' : ''}> Send PKCE (if the API client asks for it)</label>
<label class="cn-check cn-wide"><input type="checkbox" name="live"${s.live ? ' checked' : ''}> Offer to the live tenant tools (Authorise only): each person signs in to Workday as themselves; the stored refresh token is never used for them</label></fieldset>
<fieldset><legend>Refresh token or direct login: an unattended service account, so it needs an owner and a grant on record</legend>
<label>Owner of record (person or role)<input name="owner_of_record" maxlength="80" value="${esc(s.owner_of_record || '')}" placeholder="Integration owner: HR systems lead"></label>
<label class="cn-wide">Grant (security group or domains it holds)<input name="grant" maxlength="400" value="${esc(s.grant || '')}" placeholder="ISSG_Data_Map: Get on Worker Data: Public Worker Reports, Job Information"></label>
<label class="cn-check cn-wide"><input type="checkbox" name="service_account"${s.service_account ? ' checked' : ''}> This credential belongs to an Integration System User, not a person (needed before any job may use it)</label>
<label>Report owner (user name that owns the custom reports jobs run)<input name="report_owner" maxlength="100" value="${esc(s.report_owner || '')}" spellcheck="false" placeholder="wd-implementer01"></label>
<p class="cn-wide cn-meta">Jobs on main that may read through the broker with this connection (read only; refresh token method):</p>
${BROKER_WORKFLOWS.map((w) => `<label class="cn-check"><input type="checkbox" name="job_${esc(w)}"${(s.jobs || []).includes(w) ? ' checked' : ''}> ${esc(w)}</label>`).join('\n')}</fieldset>
<fieldset><legend>Direct login: an Integration System User (SOAP and reports)</legend>
<label>User name<input name="username" value="${esc(s.username || '')}" spellcheck="false" placeholder="ISU_Data_Map"></label>
<label>Password<input type="password" name="password" autocomplete="new-password" placeholder="${stored()}"></label></fieldset>
<div class="cn-wide"><button class="ds-btn ds-btn--primary" type="submit">${c ? 'Save changes' : 'Add connection'}</button></div>
</form>`;
}

function card(c, form, focus, workerClient, base) {
  const [tone, label] = STATUS[c.status] || ['info', c.status];
  const m = METHODS[c.method];
  const who = c.method === 'isu_password' ? (c.settings.username ? `user ${c.settings.username}` : 'no user') : c.settings.worker_client ? "this site's API client" : c.settings.client_id ? `client …${c.settings.client_id.slice(-4)}` : 'no client';
  const act = (path, text, extra = '', cls = 'ds-btn') => `<form method="post" action="/connections/${path}">${hidden(form, c.id)}${extra}<button class="${cls}" type="submit">${text}</button></form>`;
  return `<article class="ds-card${focus === c.id ? ' cn-focus' : ''}" id="${esc(c.id)}">
<div class="ds-row ds-row--between"><h3 class="ds-title">${esc(c.label)}${c.is_default ? ' <span class="ds-tag ds-tag--plain">default</span>' : ''}</h3><span class="ds-badge ds-badge--${tone}">${esc(label)}</span></div>
<p class="cn-meta">${esc(c.env_kind)} · tenant <code>${esc(c.tenant)}</code> · <code>${esc(c.ui_host)}</code> / <code>${esc(c.services_host)}</code></p>
${c.method === 'oauth_code' && c.settings.live ? `<p class="cn-meta">Live tenant tools: add <code>${esc(`${base}/t/${c.id}/live/mcp`)}</code> as a connector in Claude. Tenant health: <a href="${esc(`${base}/t/${c.id}/health`)}">${esc(`${base}/t/${c.id}/health`)}</a>. Each person signs in as themselves. The API client's redirect URI must be <code>${esc(`${base}/oauth/workday/callback`)}</code>.</p>` : ''}
${c.settings.owner_of_record ? `<p class="cn-meta">Owner of record: ${esc(c.settings.owner_of_record)} · grant: ${esc(c.settings.grant || '')}</p>` : ''}
${(c.settings.jobs || []).length ? `<p class="cn-meta">Jobs that may read through the broker: ${c.settings.jobs.map(esc).join(', ')}${c.settings.report_owner ? ` · report owner ${esc(c.settings.report_owner)}` : ''}</p>` : ''}
${c.pin ? `<p class="cn-meta">Tenant pin for job requests: <code>${esc(c.pin)}</code> (request files name this connection and pin, never the tenant; it changes when the sealing key is rotated)</p>` : ''}
<p class="cn-meta">${(() => { const j = jobEligibility(c); return j.eligible ? 'Eligible for unattended jobs' : `Not for unattended jobs: ${esc(j.reason)}`; })()}</p>
<p class="cn-meta">${esc(m?.label || c.method)} · ${m?.use === 'interactive' ? 'interactive use only' : 'unattended service account'} · ${esc(who)} · secrets ${c.has_creds ? 'stored (encrypted)' : 'none stored'}${c.last_test_at ? ` · last test ${esc(c.last_test_at.slice(0, 16).replace('T', ' '))} UTC: ${esc(c.last_test_note)}` : ''}</p>
<div class="cn-actions">
${c.method === 'oauth_code' ? act('authorise', c.has_creds && c.status === 'ready' ? 'Authorise again' : 'Authorise', '', 'ds-btn ds-btn--primary') : ''}
${act('test', 'Test connection')}
${c.is_default ? '' : act('default', 'Make default')}
${act('delete', 'Delete', `<input type="text" name="confirm" placeholder="tenant name" aria-label="Type the tenant name to delete">`, 'ds-btn ds-btn--ghost')}
</div>
<details><summary>Edit</summary>${connForm(form, c, workerClient)}</details>
</article>`;
}

export function pageHtml({ list, history, nonce, form, email, message, focus, callback, workerClient, rotating, signout = false, base = '' }) {
  const msg = message && MESSAGES[message] ? `<div class="ds-callout ds-callout--${MESSAGES[message][0] === 'info' ? 'warning' : MESSAGES[message][0]}" role="status">${esc(MESSAGES[message][1])}</div>` : '';
  const cards = list.length ? list.map((c) => card(c, form, focus, workerClient, base)).join('\n') : '<p class="ds-empty">No connections yet. Add one below.</p>';
  const hist = history.length ? `<div class="ds-table-wrap"><table class="ds-table"><thead><tr><th>When (UTC)</th><th>Connection</th><th>What</th><th>Who</th></tr></thead><tbody>${history.map((h) => `<tr><td>${esc(String(h.at).slice(0, 16).replace('T', ' '))}</td><td><code>${esc(h.conn)}</code></td><td>${esc(String(h.action).replace(/_/g, ' '))}${h.note ? ` (${esc(h.note)})` : ''}</td><td>${esc(h.by || '')}</td></tr>`).join('')}</tbody></table></div>` : '<p class="ds-empty">Nothing yet.</p>';
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>Tenant connections</title><style nonce="${esc(nonce)}">${css}${PAGE_CSS}</style></head>
<body class="ds">${siteHeader({ section: 'platform', page: 'Tenant connections', toggle: false })}<main class="ds-page ds-stack">
<header class="ds-stack--tight"><p class="ds-eyebrow">Platform · owner only</p><h1 class="ds-title">Tenant connections</h1>
<p class="ds-lede">Choose which Workday tenants this site can reach and how each one signs in. Secrets you type here are encrypted on the server at once and never shown again. Signed in as ${esc(email)}.</p>${signout ? `<form method="post" action="/connections/signout">${hidden(form)}<button class="ds-btn" type="submit">Sign out</button></form>` : ''}</header>
${msg}
${rotating ? `<div class="ds-callout ds-callout--warning">A sealing key rotation is in progress (CONNECTIONS_SEALING_KEY_OLD is set). <form method="post" action="/connections/reseal">${hidden(form)}<button class="ds-btn" type="submit">Re-seal all now</button></form></div>` : ''}
<section class="ds-section ds-stack"><h2 class="ds-title">Connections</h2>${cards}</section>
<section class="ds-section ds-stack"><h2 class="ds-title">Add a connection</h2>
<p class="cn-meta">For <b>Authorise</b>, register an API client in the tenant (Register API Client, Authorization Code Grant, refresh tokens on) with redirect URI <code>${esc(callback)}</code>. For <b>refresh token</b>, use an API Client for Integrations and its refresh token. For <b>direct login</b>, use an Integration System User; it is used for SOAP and reports only. An Authorise token is the signed-in person's and is for interactive use only; jobs may use only the two service-account kinds, which need an owner of record and their grant. Every owner listed for this site sees and can change every connection.</p>
${connForm(form, null, workerClient)}</section>
<section class="ds-section ds-stack"><h2 class="ds-title">Recent changes</h2>${hist}</section>
</main>${siteFooter({ local: true })}</body></html>`;
}

export function messagePage(title, msg, nonce) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>${esc(title)}</title><style nonce="${esc(nonce)}">${css}</style></head>
<body class="ds"><main class="ds-page ds-stack"><h1 class="ds-title">${esc(title)}</h1><p>${esc(msg)}</p><p><a href="/connections">Back to Tenant connections</a></p></main></body></html>`;
}

/** The sign-in page for GitHub mode: one link, no script, no form. */
export function signinPage(nonce, note = '') {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Sign in</title><style nonce="${esc(nonce)}">${css}</style></head>
<body class="ds"><main class="ds-page ds-stack"><h1 class="ds-title">Tenant connections</h1><p>This page is only for the deployment's owners.${note ? ` ${esc(note)}` : ''}</p>
<p><a class="ds-btn" href="/connections/signin">Sign in with GitHub</a></p></main></body></html>`;
}
