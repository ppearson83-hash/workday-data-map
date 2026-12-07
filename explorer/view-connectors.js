// INT-037: the connectors page in the Move section. One card per target the migration can load, built from
// migrate/connectors.json (node migrate/tools/build_connectors.mjs writes it from the connector packs), so a new pack
// appears here without touching this file. Public page (SEC-003): types and field names only, never tenant data.
import { $, esc, registerView } from './core.js';

let data = null;
const load = () => data ||= fetch(new URL('../migrate/connectors.json', import.meta.url))
  .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
  .catch(e => { data = null; throw e; });

const STATUS = { live: ['Live', 'good'], built: ['Built, not yet loaded', 'warning'] };
const AUTH = { oauth2_client_credentials: 'OAuth 2.0 client credentials', bearer_token: 'A provisioning token the app issues', private_app_token: 'A private app access token' };

function entity(e) {
  const rows = e.fields.map(f => `<tr><td><code>${esc(f.field)}</code>${f.field === e.key ? ' <span class="ds-badge">match key</span>' : ''}</td><td><code>${esc(f.from)}</code></td></tr>`).join('');
  return `<details class="conn-entity"><summary><b>${esc(e.label || e.id)}</b> to <code>${esc(e.writes)}</code> (${e.fields.length} fields)</summary>
    <table class="ds-table"><thead><tr><th>Writes</th><th>From the staged column</th></tr></thead><tbody>${rows}</tbody></table></details>`;
}

function card(c) {
  const [label, tone] = STATUS[c.status] || [c.status, 'info'];
  const setup = c.setup?.length ? `<p class="desc"><b>Set up once in the target:</b> ${c.setup.map(s => `<code>${esc(s.object)}.${esc(s.field)}</code>`).join(', ')}</p>` : '';
  return `<article class="ds-module ds-sec--move conn-card" data-id="${esc(c.id)}">
    <h3>${esc(c.name)} <span class="ds-badge ds-badge--${tone}">${esc(label)}</span></h3>
    <p class="desc">${esc(c.kind === 'migration target' ? 'The first migration target.' : 'A prebuilt connector.')} ${esc(c.api)}.</p>
    <dl class="conn-facts"><dt>Signs in with</dt><dd>${esc(AUTH[c.auth] || c.auth)}</dd><dt>Proved on</dt><dd>${esc(c.test_org)}</dd>
      <dt>Worker data</dt><dd>${c.people_scope_signed ? 'Signed off for our own test load' : 'Needs the customer\'s HR owner to sign off its people scope first'}</dd></dl>
    ${c.entities.map(entity).join('')}${setup}
    <p class="desc"><b>Does not carry:</b></p><ul>${c.cannot.map(x => `<li>${esc(x)}</li>`).join('')}</ul></article>`;
}

async function render() {
  const el = $('#v-connectors');
  if (el.dataset.done) return;
  let d;
  try { d = await load(); } catch (e) { el.innerHTML = `<p class="desc">Couldn't load the connector list (${esc(e.message)}). Reload the page to try again.</p>`; return; }
  el.innerHTML = `<section class="ds-hero hub-hero ds-sec--move"><span class="ds-eyebrow">Move</span><h1 class="ds-title">Connectors</h1>
      <p class="ds-lede">Every system the migration can load, what each one writes, the staged column every field comes from and what it cannot carry. Each connector is the same five calls plus one pack file, and is matched on a key so a rerun never duplicates a record.</p></section>
    <div class="hub-grid">${d.connectors.map(card).join('')}</div>`;
  el.dataset.done = '1';
}

registerView({ id: 'connectors', label: 'Connectors', route: () => render() });
// Like the hub pages, this needs only one JSON file, not DuckDB, so it renders as soon as it is opened.
const now = () => { if (location.hash.slice(1).split('/')[0] === 'connectors') render(); };
window.addEventListener('hashchange', now);
now();
