// Tenant timeline page (TH-024). Reads <store>/daily/timeline.json (built by `python3 timeline/tl.py diff <store>`)
// and writes <store>/daily/timeline.html: a private, local-only page. It never goes to public/ (SEC-003).
//   node timeline/render.mjs <store>
// timelineBody(t) is also used to render the synthetic mockup in the design page.
import { readFileSync, writeFileSync } from 'node:fs';
import { css, uiJs, statTile, lineChart, columnChart, dataTable, insight, badge } from '../design/dist/design.mjs';

export const DOMAINS = {
  security: { label: 'Security and access', color: 's1', status: 'serious',
    why: 'A change to a domain policy or group changes who can see or do what, often for many people at once.',
    todo: 'Check each change has an approved request, and rerun who_can_see for the domains it touches.' },
  agents: { label: 'Agents and API clients', color: 's2', status: 'warning',
    why: 'A new or changed agent or token can act in the tenant without a person in the loop.',
    todo: 'Confirm the agent is approved, has an owner, and uses a constrained proxy policy.' },
  integration: { label: 'Integrations', color: 's3', status: 'warning',
    why: 'Disabled or changed integrations stop data reaching payroll, finance or downstream systems.',
    todo: 'Check the integration owner knows, and compare the next run of events with the day before.' },
  business_process: { label: 'Business processes', color: 's4', status: 'info',
    why: 'Steps, approvers and conditions decide controls. A change can remove an approval without anyone noticing.',
    todo: 'Open the process map for this process and compare the old and new steps.' },
  finance_setup: { label: 'Finance setup', color: 's5', status: 'info',
    why: 'Companies, cost centers and ledger accounts drive posting and the migration value maps.',
    todo: 'Refresh the integration engine value maps and the Dynamics reconciliation for the changed values.' },
  people: { label: 'People data (hashed)', color: 's6', status: 'info',
    why: 'Joiners, leavers and moves are expected. Only the volume and the kept fields are visible; personal values are hashed.',
    todo: 'Use the counts for trend and reconciliation. Read the person in Workday if you need detail.' },
  health: { label: 'Delivered audits', color: 's7', status: 'warning',
    why: 'Exceptions that grow day by day are a health score input and usually a process that has stopped being followed.',
    todo: 'Look at the newest exceptions first and fix the cause, not the row.' },
  usage: { label: 'Module usage and API volume', color: 's3', status: 'info',
    why: 'Usage and API volume per month drive licence and API forecasts and show which modules are really in use.',
    todo: 'Read the trend on the module usage page before a renewal or a new integration.' },
  activity: { label: 'Sign-ons and activity', color: 's8', status: 'info',
    why: 'Who signed in, how, and from which client is the base for the per-user and per-agent audit timeline.',
    todo: 'Use the agent usage page to read it by account or API client.' },
};
const dom = (d) => DOMAINS[d] || { label: d, color: 's8', status: 'info', why: 'Unclassified source.', todo: 'Give the source a domain in timeline/requests/daily.json.' };
const day = (id) => `${id.slice(6, 8)} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][+id.slice(4, 6) - 1]}`;
const CONFIG = ['security', 'agents', 'integration', 'business_process', 'finance_setup', 'health'];

function sum(counts, domains, ops = ['added', 'removed', 'changed']) {
  let n = 0;
  for (const d of domains) for (const s of Object.values(counts[d] || {})) for (const o of ops) n += s[o] || 0;
  return n;
}

// TH-031: hourly runs read event sources only. Their pairs fold into the next daily pair (or a trailing "since the
// last daily run" pair), and source status comes from the newest daily snapshot.
export function dailyPairs(pairs) {
  const out = [];
  let held = null;
  const add = (into, from) => {
    for (const [d, srcs] of Object.entries(from.counts || {})) {
      for (const [s, ops] of Object.entries(srcs)) {
        const c = ((into.counts[d] ||= {})[s] ||= {});
        for (const [o, n] of Object.entries(ops)) c[o] = (c[o] || 0) + n;
      }
    }
  };
  for (const p of pairs) {
    if ((p.frequency || 'daily') === 'hourly') {
      held ||= { ...p, counts: {}, changes: [] };
      add(held, p);
      held.to = p.to; held.at = p.at;
      continue;
    }
    const q = { ...p, counts: JSON.parse(JSON.stringify(p.counts || {})) };
    if (held) { add(q, held); held = null; }
    out.push(q);
  }
  if (held) out.push(held);
  return out;
}

export function timelineBody(t, { sample = false } = {}) {
  const pairs = dailyPairs(t.pairs || []);
  const last = pairs[pairs.length - 1];
  const dailySnaps = t.snapshots.filter((s) => (s.frequency || 'daily') === 'daily');
  const snap = dailySnaps[dailySnaps.length - 1] || t.snapshots[t.snapshots.length - 1];
  const okSources = snap ? Object.values(snap.sources).filter((s) => s.status === 'ok').length : 0;
  const nSources = snap ? Object.keys(snap.sources).length : 0;
  const labels = pairs.map((p) => day(p.to));
  const cfg = pairs.map((p) => sum(p.counts, CONFIG));
  const sec = pairs.map((p) => sum(p.counts, ['security', 'agents']));
  const ppl = pairs.map((p) => sum(p.counts, ['people']));
  const events = pairs.map((p) => sum(p.counts, ['activity', 'integration'], ['event']));
  const schema = pairs.reduce((n, p) => n + sum(p.counts, Object.keys(p.counts), ['schema']), 0);
  const notCompared = last ? sum(last.counts, Object.keys(last.counts), ['not_compared']) : 0;

  const tiles = [
    statTile({ label: 'Config changes, last run', value: last ? cfg.at(-1) : 0, delta: cfg.length > 1 ? cfg.at(-1) - cfg.at(-2) : undefined, deltaGood: false, trend: cfg }),
    statTile({ label: 'Security and agent changes', value: sec.reduce((a, b) => a + b, 0), period: `${pairs.length} runs`, trend: sec, color: 's1' }),
    statTile({ label: 'Sign-ons and events captured', value: events.reduce((a, b) => a + b, 0), trend: events, color: 's8' }),
    statTile({ label: 'Sources captured', value: `${okSources}/${nSources}`, note: schema ? `${schema} schema change${schema > 1 ? 's' : ''} seen` : 'No schema drift', color: 's3' }),
  ].join('');

  // Insights: one per domain that changed in the last run, ranked security first.
  const order = Object.keys(DOMAINS);
  const ins = last ? Object.keys(last.counts).filter((d) => sum(last.counts, [d]) > 0)
    .sort((a, b) => order.indexOf(a) - order.indexOf(b)).map((d) => {
      const ch = last.changes.filter((c) => c.domain === d && c.op !== 'schema');
      const n = sum(last.counts, [d]);
      const ex = ch.slice(0, 3).map((c) => `${c.op} ${c.label}${c.fields ? ` (${c.fields.join(', ')})` : ''}`).join('; ');
      return insight({ status: dom(d).status, title: `${dom(d).label}: ${n} change${n > 1 ? 's' : ''} since ${day(last.from)}`,
        found: ex || `${n} records changed.`, why: dom(d).why, todo: dom(d).todo, tags: [d], evidence: `ledger/${last.to}.jsonl` });
    }) : [];
  if (notCompared) {
    ins.push(insight({ status: 'warning', title: `${notCompared} source${notCompared > 1 ? 's' : ''} not compared`, found: 'A source failed or was missing in one of the last two snapshots.',
      why: 'No change shown is not the same as no change. The gap is recorded so trends are not misread.', todo: 'Check the run status for that source and add it to the next request if it timed out.' }));
  }

  // Drift grid: domain x run, number of changed records.
  const gridRows = Object.keys(DOMAINS).filter((d) => pairs.some((p) => p.counts[d])).map((d) => [
    dom(d).label, ...pairs.map((p) => sum(p.counts, [d], d === 'activity' ? ['event'] : ['added', 'removed', 'changed', 'event'])),
  ]);

  const changeRows = (last ? last.changes : []).slice(0, 40).map((c) => [day(c.to || last.to), dom(c.domain).label, c.source, c.op,
    c.label, c.fields ? c.fields.join(', ') : c.added_fields ? `+ ${c.added_fields.join(', ')}` : '']);

  return `
<section class="ds-section" aria-labelledby="h-now">
  <div class="ds-section__head"><h2 id="h-now">Since the last snapshot</h2><p>${last ? `${day(last.from)} to ${day(last.to)}` : 'One snapshot so far. Changes appear after the second run.'}${sample ? ' · sample data' : ''}</p></div>
  <div class="ds-grid ds-grid--stats">${tiles}</div>
  <div class="ds-stack">${ins.join('') || '<p class="ds-empty">Nothing changed.</p>'}</div>
</section>
<section class="ds-section" aria-labelledby="h-trend">
  <div class="ds-section__head"><h2 id="h-trend">Change over time</h2><p>One point per snapshot. Daily now; the same ledger takes hourly runs.</p></div>
  <div class="ds-grid ds-grid--2">
    <div class="ds-card">${lineChart({ title: 'Changes per run', sub: 'Records added, removed or changed', labels, takeaway: 'Configuration changes in bursts; people data moves every day.',
      series: [{ name: 'Configuration', values: cfg, color: 's4' }, { name: 'Security and agents', values: sec, color: 's1' }, { name: 'People (hashed)', values: ppl, color: 's6' }] })}</div>
    <div class="ds-card">${columnChart({ title: 'Sign-ons and integration events', sub: 'Append-only events captured per run', takeaway: 'Feeds the per-user and per-agent audit timeline.',
      rows: pairs.map((p, i) => ({ label: labels[i], value: events[i] })), color: 's2' })}</div>
  </div>
</section>
<section class="ds-section" aria-labelledby="h-drift">
  <div class="ds-section__head"><h2 id="h-drift">Config drift by area</h2><p>Records changed per area per run. A cell that is never zero is churn worth asking about.</p></div>
  ${dataTable({ caption: 'Changes per area per run', columns: [{ label: 'Area' }, ...labels.map((l) => ({ label: l, num: true }))], rows: gridRows })}
</section>
<section class="ds-section" aria-labelledby="h-diff">
  <div class="ds-section__head"><h2 id="h-diff">What changed in the last run</h2><p>From the change ledger. Every row records the two snapshots it compares.</p></div>
  ${dataTable({ caption: 'Changes in the last run', columns: [{ label: 'Run' }, { label: 'Area' }, { label: 'Source' }, { label: 'Change' }, { label: 'Record' }, { label: 'Fields' }], rows: changeRows })}
</section>`;
}

// TH-015: release runs, failed runs, and what changed at each Workday release.
function releaseRows(ht) {
  const pts = (ht && ht.points) || [];
  const runs = pts.filter((p) => p.release || p.run_status === 'error').map((p) => [day(p.snapshot), p.run_status === 'error' ? 'Failed run' : 'Release run',
    p.release || '', p.run_status === 'error' ? `${p.error}; previous score kept${p.carried_from ? ` (${day(p.carried_from)})` : ''}` : `${p.score ?? p.band}`]);
  const rel = ((ht && ht.releases) || []).map((r) => [r.release, `${day(r.from)} to ${day(r.to)}`, r.changed.length,
    r.changed.map((c) => `${c.id} ${c.from || 'none'} to ${c.to || 'none'}`).join('; ') || 'no check changed status']);
  return (runs.length ? dataTable({ caption: 'Release and failed runs', columns: [{ label: 'Run' }, { label: 'Kind' }, { label: 'Release' }, { label: 'Score or note' }], rows: runs }) : '')
    + (rel.length ? dataTable({ caption: 'What changed at each Workday release', columns: [{ label: 'Release' }, { label: 'Runs compared' }, { label: 'Checks changed', num: true }, { label: 'Checks' }], rows: rel }) : '');
}

// TH-026: the Tenant Health Score per snapshot (timeline/health_trend.py writes <store>/daily/health_trend.json).
export function healthBody(ht) {
  const pts = (ht && ht.points) || [];
  if (!pts.length) return '';
  const labels = pts.map((p) => day(p.snapshot));
  const num = (v) => (v == null ? null : v);
  const last = pts[pts.length - 1];
  const moves = (ht.moves || []).map((m) => [day(m.to), m.measure === 'score' ? 'Whole catalogue' : 'Checks that ran',
    `${m.delta > 0 ? '+' : ''}${m.delta}${m.coverage_changed ? ' (checks that ran changed)' : ''}`, m.checks.map((c) => `${c.id} ${c.from || 'none'} to ${c.to || 'none'}`).join('; '),
    Object.entries(m.ledger_rows || {}).map(([s, n]) => `${s} ${n}`).join(', ') || 'no ledger rows on the sources these checks read', m.ledger]);
  return `
<section class="ds-section" aria-labelledby="h-health">
  <div class="ds-section__head"><h2 id="h-health">Tenant Health Score over time</h2><p>Every snapshot rescored with today's checks (scoring ${last.scoring_version}, catalogue ${last.catalogue_version}), so the line is comparable end to end.</p></div>
  <div class="ds-grid ds-grid--stats">
    ${statTile({ label: 'Score, checks that ran', value: last.score_runnable ?? last.band_runnable, trend: pts.map((p) => p.score_runnable).filter((v) => v != null), color: 's4' })}
    ${statTile({ label: 'Score, whole catalogue', value: last.score ?? last.band, note: last.coverage != null ? `${Math.round(100 * last.coverage)}% of checks ran` : '', color: 's3' })}
  </div>
  ${!pts.some((p) => p.score != null || p.score_runnable != null) ? `<p class="ds-empty">No snapshot could be scored yet: ${Math.round(100 * (last.coverage || 0))}% of checks ran in the last one, below the minimum. Snapshots taken from now on keep the fields the checks read.</p>`
    : `<div class="ds-card">${lineChart({ title: 'Health score per snapshot', sub: '300 to 850. A gap is a snapshot that could not be scored.', labels, min: 300,
    takeaway: 'A move of 5 points or more is listed below with the ledger rows behind it.',
    series: [{ name: 'Checks that ran', values: pts.map((p) => num(p.score_runnable)), color: 's4' }, { name: 'Whole catalogue', values: pts.map((p) => num(p.score)), color: 's3' }] })}</div>`}
  ${releaseRows(ht)}
  ${moves.length ? dataTable({ caption: 'Moves of 5 points or more', columns: [{ label: 'Run' }, { label: 'Measure' }, { label: 'Change', num: true }, { label: 'Checks that changed' }, { label: 'Ledger rows' }, { label: 'Ledger' }], rows: moves })
    : '<p class="ds-empty">No move of 5 points or more yet.</p>'}
</section>`;
}

// TH-027: who gained or lost access to each security domain (timeline/access_drift.py writes <store>/daily/access_drift.json).
export function accessBody(ad) {
  const pairs = (ad && ad.pairs) || [];
  if (!pairs.length) return '';
  const list = (v) => (v || []).join(', ');
  const rows = [];
  for (const p of pairs.slice().reverse()) {
    if (p.status !== 'ok') { rows.push([day(p.to), '', 'not compared', '', '', '', p.why]); continue; }
    for (const [d, c] of Object.entries(p.domains || {})) {
      rows.push([day(p.to), d, list(c.view_gained), list(c.view_lost), list(c.modify_gained), list(c.modify_lost),
        c.reach ? Object.entries(c.reach).map(([k, n]) => `${k.replace('_', ' ')} ${n}`).join(', ') : '']);
    }
    if (rows.length >= 200) break;
  }
  const n = pairs.filter((p) => p.status === 'ok').reduce((a, p) => a + Object.keys(p.domains || {}).length, 0);
  return `
<section class="ds-section" aria-labelledby="h-access">
  <div class="ds-section__head"><h2 id="h-access">Who-can-see drift</h2><p>Security groups that gained or lost view or modify on each domain, per run. ${n} domain change${n === 1 ? '' : 's'} in ${pairs.length} runs. Ask who could see a domain on a given day with <code>python3 timeline/access_drift.py who-can-see &lt;store&gt; &lt;domain&gt; --as-of YYYY-MM-DD</code>.</p></div>
  ${rows.length ? dataTable({ caption: 'Access gained and lost by domain', columns: [{ label: 'Run' }, { label: 'Domain' }, { label: 'View gained' }, { label: 'View lost' }, { label: 'Modify gained' }, { label: 'Modify lost' }, { label: 'Members reached' }], rows })
    : '<p class="ds-empty">No group gained or lost access in these runs.</p>'}
</section>`;
}

export function page(t, { title = 'Tenant timeline', sample = false, health = null, access = null } = {}) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title><style>${css}</style></head><body class="ds"><main class="ds-page">
<section class="ds-hero"><span class="ds-eyebrow">Check · Private · local only</span><h1 class="ds-title">${title}</h1>
<p class="ds-lede">What changed in the tenant, run by run, from read-only daily snapshots.</p>
<p class="ds-meta">${t.snapshots.length} snapshots · built ${t.built_at} ${badge('info', 'Never published')}</p></section>
${timelineBody(t, { sample })}
${healthBody(health)}
${accessBody(access)}
<footer class="ds-footer">timeline/tl.py · TH-024</footer></main><script>${uiJs}</script></body></html>`;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const store = process.argv[2];
  if (!store) { console.error('usage: node timeline/render.mjs <store>'); process.exit(2); }
  const t = JSON.parse(readFileSync(`${store}/daily/timeline.json`, 'utf8'));
  let health = null;
  try { health = JSON.parse(readFileSync(`${store}/daily/health_trend.json`, 'utf8')); } catch { /* not scored yet */ }
  let access = null;
  try { access = JSON.parse(readFileSync(`${store}/daily/access_drift.json`, 'utf8')); } catch { /* drift not built yet */ }
  writeFileSync(`${store}/daily/timeline.html`, page(t, { health, access }));
  console.log(`${store}/daily/timeline.html`);
}
