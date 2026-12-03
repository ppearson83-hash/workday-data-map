// PSA-006: the project page. A pure function from get_project_health(project, as_of) JSON to HTML, so the page can be
// tested without a database. It leads with what to do and why the margin moved, then the figures behind them.
// Every value is escaped; nothing here computes a figure the database did not return.

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const num = (v) => (v === null || v === undefined || v === '' ? null : Number(v));
export const money = (v, cur) => {
  const n = num(v);
  if (n === null) return '–';
  const s = Math.abs(n).toLocaleString('en-GB', { minimumFractionDigits: 0, maximumFractionDigits: 0 });
  return `${n < 0 ? '−' : ''}${cur ? `${cur} ` : ''}${s}`;
};
export const pct = (v) => (num(v) === null ? '–' : `${Number(v).toFixed(1)}%`);
const hours = (v) => (num(v) === null ? '–' : `${Number(v).toLocaleString('en-GB', { maximumFractionDigits: 1 })} h`);

// One sentence on how the margin moved over the last four weeks.
export function headline(h) {
  const cur = h.last_4_weeks || {}, pre = h.prior_4_weeks || {};
  if (num(cur.hours) === 0 || num(cur.hours) === null) {
    return `No time was booked in the four weeks to ${h.as_of}. To date the margin is ${pct(h.to_date?.margin_pct)}.`;
  }
  if (num(h.margin_change_pts) === null) {
    return `Margin over the last four weeks is ${pct(cur.margin_pct)}; there is no earlier period to compare with.`;
  }
  const d = Number(h.margin_change_pts);
  if (Math.abs(d) < 0.5) return `Margin held at ${pct(cur.margin_pct)} over the last four weeks (${pct(pre.margin_pct)} the four weeks before).`;
  const lead = h.drivers && h.drivers[0] ? ` Biggest reason: ${h.drivers[0].text.replace(/\.$/, '').replace(/^./, (c) => c.toLowerCase())}.` : '';
  return `Margin ${d < 0 ? 'fell' : 'rose'} ${Math.abs(d).toFixed(1)} points to ${pct(cur.margin_pct)} over the last four weeks (from ${pct(pre.margin_pct)}).${lead}`;
}

function tile(label, value, note, testid) {
  return `<div class="tile"${testid ? ` data-testid="${testid}"` : ''}><span class="mut">${esc(label)}</span><b>${esc(value)}</b>${note ? `<small class="mut">${esc(note)}</small>` : ''}</div>`;
}

// Hours used against schedule gone: two bars on one scale.
function burn(h) {
  const used = num(h.to_date?.hours_used_pct), gone = num(h.schedule_elapsed_pct);
  if (used === null || gone === null) return '';
  const w = (v) => Math.max(0, Math.min(100, v));
  const ahead = used > gone + 10;
  return `<div class="burn" role="img" aria-label="${esc(`${pct(used)} of budget hours used with ${pct(gone)} of the schedule gone`)}">
<div class="bar"><span class="lbl">Budget hours used</span><span class="track"><span class="fill${ahead ? ' hot' : ''}" style="width:${w(used)}%"></span></span><span class="val">${pct(used)}</span></div>
<div class="bar"><span class="lbl">Schedule gone</span><span class="track"><span class="fill time" style="width:${w(gone)}%"></span></span><span class="val">${pct(gone)}</span></div></div>`;
}

export function renderProject(h) {
  const t = h.to_date || {}, cur = t.currency || h.last_4_weeks?.currency || '';
  const actions = (h.actions || []).map((a) => `<li data-action="${esc(a.action)}">${esc(a.text)}</li>`).join('');
  const drivers = (h.drivers || []).map((d) => {
    const n = num(d.impact);
    return `<li data-driver="${esc(d.driver)}"><span class="impact ${n < 0 ? 'neg' : 'pos'}">${n < 0 ? '' : '+'}${esc(money(n, cur))}</span> ${esc(d.text)}</li>`;
  }).join('');
  const versions = (h.budget_versions || []).map((v) => `<li>Version ${esc(v.version)} from ${esc(v.from)}: ${esc(v.reason)}</li>`).join('');
  const p = h.project || {};
  const row = (label, a, b, fmt) => `<tr><th scope="row">${esc(label)}</th><td>${esc(fmt(a))}</td><td>${esc(fmt(b))}</td></tr>`;
  const pre = h.prior_4_weeks || {}, now = h.last_4_weeks || {};
  return `<section class="project" data-project="${esc(p.code)}">
<h1>${esc(p.code)} ${esc(p.name)}</h1>
<p class="mut">${esc(p.customer || 'Internal')} · ${esc(String(p.billing_type || '').replace(/_/g, ' '))} · ${esc(p.start_date)} to ${esc(p.end_date)} · as of ${esc(h.as_of)}</p>
<div class="card lead"><p data-testid="headline">${esc(headline(h))}</p></div>
<h2>What to do</h2>
${actions ? `<ol class="actions" data-testid="actions">${actions}</ol>` : '<p class="mut" data-testid="actions">Nothing needs action.</p>'}
<h2>Why the margin moved</h2>
${drivers ? `<ul class="drivers" data-testid="drivers">${drivers}</ul><p class="mut">Each effect is in money on the last four weeks' hours, largest first.</p>`
    : '<p class="mut" data-testid="drivers">Rates, mix and billable share were steady against the four weeks before.</p>'}
<h2>To date</h2>
<div class="tiles">
${tile('Revenue', money(t.revenue, cur), `${money(t.billed, cur)} billed`, 'revenue')}
${tile('Cost', money(t.cost, cur), h.cost_basis === 'actual' ? 'actual cost' : 'standard cost', 'cost')}
${tile('Margin', pct(t.margin_pct), money(t.margin, cur), 'margin')}
${tile('Utilisation', pct(t.utilisation_pct), `${hours(t.billable_hours)} of ${hours(t.hours)} billable`, 'utilisation')}
${tile('Forecast margin', pct(t.eac_margin_pct), h.budget_margin_pct != null ? `budget ${pct(h.budget_margin_pct)}` : 'at completion', 'eac')}
${tile('Budget hours', hours(t.budget_hours), t.budget_version ? `version ${t.budget_version}` : 'no budget', 'budget')}
</div>
${burn(h)}
<table class="cmp"><caption>Four weeks against the four before</caption><thead><tr><th></th><th scope="col">From ${esc(pre.from)}</th><th scope="col">From ${esc(now.from)}</th></tr></thead><tbody>
${row('Hours', pre.hours, now.hours, hours)}${row('Billable', pre.billable_hours, now.billable_hours, hours)}
${row('Revenue', pre.revenue, now.revenue, (v) => money(v, cur))}${row('Cost', pre.cost, now.cost, (v) => money(v, cur))}
${row('Margin', pre.margin_pct, now.margin_pct, pct)}</tbody></table>
<p class="mut" data-testid="basis">${esc(h.cost_basis_text)} Forecast: the hours left in the budget at the cost and revenue per hour so far.</p>
${versions ? `<h2>Budget versions</h2><ul class="versions">${versions}</ul>` : ''}
</section>`;
}

export const CSS = `
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin:8px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;display:flex;flex-direction:column}
.tile b{font-size:1.25rem;white-space:nowrap;font-variant-numeric:tabular-nums}.tile small{font-size:.8rem}
.lead p{margin:0;font-size:1.05rem}ol.actions,ul.drivers,ul.versions{padding-left:20px}ol.actions li,ul.drivers li{margin:6px 0}
.impact{display:inline-block;min-width:7em;font-variant-numeric:tabular-nums;font-weight:600}.impact.neg{color:var(--bad)}.impact.pos{color:var(--ok)}
.burn{margin:12px 0}.bar{display:grid;grid-template-columns:9.5em 1fr 4em;gap:8px;align-items:center;margin:4px 0}
.track{height:10px;background:var(--line);border-radius:5px;overflow:hidden;display:block}.fill{display:block;height:100%;background:var(--acc)}
.fill.hot{background:var(--bad)}.fill.time{background:var(--mut)}.val{text-align:right;font-variant-numeric:tabular-nums}
table.cmp{border-collapse:collapse;width:100%;margin:12px 0;font-variant-numeric:tabular-nums}table.cmp caption{text-align:left;font-weight:600;padding:4px 0}
table.cmp th,table.cmp td{border-top:1px solid var(--line);padding:6px 8px;text-align:right}table.cmp th[scope=row]{text-align:left}
@media (max-width:420px){.bar{grid-template-columns:1fr 3.5em}.bar .lbl{grid-column:1/-1}}
.switch.on p{color:var(--bad);font-weight:600}.sr{position:absolute;left:-9999px}form.pb{display:flex;flex-wrap:wrap;gap:4px}form.pb input{width:auto;flex:1 1 10em;padding:4px 6px}form.pb button{margin:0;padding:4px 10px}
table.near td{text-align:left}`;

// PSA-019: the weekly digest of time approved by rule. A read with one action (pull an entry back); nothing to clear.
const THRESHOLD_FMT = { amount_limit: (v) => money(v), daily_hours: (v) => hours(v), planned_hours: (v) => hours(v) };
export function renderDigest(d) {
  const ks = d.kill_switch || {};
  const rules = (d.rules || []).map((r) => {
    const th = (r.thresholds || []).map((t) => {
      const fmt = THRESHOLD_FMT[t.threshold] || ((v) => String(v));
      const rows = (t.nearest || []).map((x) => `<tr data-entry="${esc(x.time_entry_id)}"><td>${esc(x.worker)}</td><td>${esc(x.project)}</td><td>${esc(x.date)}</td>
<td>${esc(fmt(x.observed))} of ${esc(fmt(x.limit))}</td><td>${x.pulled_back ? '<span class="mut">pulled back</span>'
        : `<form method="post" action="/digest/pull-back" class="pb"><input type="hidden" name="entry" value="${esc(x.time_entry_id)}"><input type="hidden" name="week" value="${esc(d.week)}">
<label class="sr" for="r-${esc(t.threshold)}-${esc(x.time_entry_id)}">Why</label><input id="r-${esc(t.threshold)}-${esc(x.time_entry_id)}" name="reason" required minlength="3" placeholder="Why a person should look">
<label class="sr" for="to-${esc(t.threshold)}-${esc(x.time_entry_id)}">Who decides (work email)</label><input id="to-${esc(t.threshold)}-${esc(x.time_entry_id)}" name="to" type="email" placeholder="Who decides (work email)"><button type="submit">Pull back</button></form>`}</td></tr>`).join('');
      return `<h3>${esc(t.label)}: nearest three</h3><table class="cmp near" data-threshold="${esc(t.threshold)}"><thead><tr><th scope="col">Who</th><th scope="col">Project</th><th scope="col">Date</th><th scope="col">Against the limit</th><th scope="col"></th></tr></thead><tbody>${rows}</tbody></table>`;
    }).join('');
    return `<section class="rule" data-rule="${esc(r.rule_id)}"><h2>Rule ${esc(r.rule_id)} v${esc(r.rule_version)}</h2>
<div class="tiles">${tile('Entries', String(r.entries), r.pulled_back ? `${r.pulled_back} pulled back` : '', 'entries')}${tile('Hours', hours(r.hours), '', 'hours')}${tile('Amount', money(r.amount), 'billable value', 'amount')}</div>${th}</section>`;
  }).join('');
  return `<section class="digest" data-week="${esc(d.week)}">
<h1>Time approved by rule, week of ${esc(d.week)}</h1>
<p class="mut">For ${esc(d.approver?.name)}. This is a read: nothing here needs clearing. Pull an entry back only if a person should decide it.</p>
<div class="card lead switch ${ks.on ? 'on' : 'off'}" data-testid="kill-switch"><p>${esc(ks.text)}</p></div>
${rules || '<p class="mut" data-testid="none">No time was approved by rule this week.</p>'}
</section>`;
}
