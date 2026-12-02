"""Render the activity model as one self-contained page on the shared design system (design/dist/design.css inlined).

Three parts, insight first: which Workday agents the customer uses, which API clients act as people (delegated agents),
and one person's timeline, navigable by person, day and event type. Per-person data: private views only (SEC-003).
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from design.chrome import SITE, site_footer, site_header  # noqa: E402  (AI-036: the shared header and footer)
CSS = (ROOT / "design/dist/design.css").read_text()
UI_JS = (ROOT / "design/dist/ui.js").read_text()
STATUSES = {"good", "warning", "serious", "critical", "info", "neutral"}
LABEL = {"good": "Good", "warning": "Warning", "serious": "Serious", "critical": "Critical", "info": "Info", "neutral": "Not scored"}
AGENT_STATUS = {"active": ("good", "Active"), "registered_inactive": ("warning", "Registered, inactive"), "available": ("neutral", "Available")}
e = html.escape

# Timeline styling uses design tokens only (no hex), so light and dark both work.
EXTRA_CSS = """
.act-controls{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.75rem 0}
.act-controls select{font:inherit;padding:.35rem .5rem;border:1px solid var(--line-strong);border-radius:6px;background:var(--bg);color:var(--ink);max-width:100%}
.act-chip{font:inherit;font-size:var(--fs-sm);padding:.25rem .6rem;border-radius:999px;border:1px solid var(--line-strong);background:transparent;color:var(--ink-2);cursor:pointer}
.act-chip[aria-pressed=true]{background:var(--accent-soft);color:var(--accent-ink);border-color:var(--accent)}
.act-day{margin:1rem 0 .25rem;font-size:var(--fs-sm);font-weight:var(--fw-semibold);color:var(--ink-2)}
.act-ev{display:grid;grid-template-columns:4.5rem 1fr;gap:.5rem;padding:.4rem 0;border-top:1px solid var(--line)}
.act-ev time{font-family:var(--font-mono);font-size:var(--fs-sm);color:var(--ink-3)}
.act-ev b{font-weight:var(--fw-medium)}
.act-ev .act-k{display:inline-block;width:.6rem;height:.6rem;border-radius:50%;margin-right:.4rem;background:var(--neutral)}
.act-ev .act-k--delegated,.act-ev .act-k--agent_process{background:var(--warning)}
.act-ev .act-k--grant{background:var(--serious)}
.act-ev .act-k--failed{background:var(--critical)}
.act-ev .act-k--signon,.act-ev .act-k--process{background:var(--info)}
.act-ev .act-k--change{background:var(--accent)}
.act-ev small{display:block;color:var(--ink-3)}
.act-gaps code{overflow-wrap:anywhere}
.act-sum{font-size:var(--fs-sm);color:var(--ink-2)}
"""

KINDS = [("signon", "Signed in"), ("delegated", "API client as them"), ("grant", "Access granted or removed"),
         ("change", "Data changes"), ("activity", "Sessions"), ("process", "Processes"), ("agent_process", "Agent processes"),
         ("failed", "Failed sign-ons")]

TIMELINE_JS = """
(function(){
  const M = JSON.parse(document.getElementById('act-data').textContent);
  const kinds = %s;
  const sel = document.getElementById('act-person'), list = document.getElementById('act-list'), chips = document.getElementById('act-kinds'), sum = document.getElementById('act-sum');
  const on = new Set(kinds.map(k => k[0]));
  Object.keys(M).forEach(a => { const o = document.createElement('option'); o.value = a; o.textContent = a + ' (' + M[a].length + ')'; sel.appendChild(o); });
  kinds.forEach(([k, label]) => { const b = document.createElement('button'); b.type = 'button'; b.className = 'act-chip'; b.textContent = label; b.setAttribute('aria-pressed', 'true');
    b.addEventListener('click', () => { on.has(k) ? on.delete(k) : on.add(k); b.setAttribute('aria-pressed', on.has(k)); draw(); }); chips.appendChild(b); });
  function el(tag, cls, text){ const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  function draw(){
    const evs = (M[sel.value] || []).filter(ev => on.has(ev.kind));
    list.replaceChildren();
    const counts = {}; evs.forEach(ev => counts[ev.kind] = (counts[ev.kind] || 0) + 1);
    sum.textContent = evs.length + ' events' + (evs.length ? ': ' + kinds.filter(k => counts[k[0]]).map(k => counts[k[0]] + ' ' + k[1].toLowerCase()).join(', ') : '');
    let day = null;
    evs.forEach(ev => {
      const d = ev.at.slice(0, 10);
      if (d !== day) { day = d; list.appendChild(el('h3', 'act-day', new Date(d + 'T00:00:00Z').toLocaleDateString(undefined, {weekday:'short', year:'numeric', month:'short', day:'numeric', timeZone:'UTC'}))); }
      const row = el('div', 'act-ev'); row.dataset.kind = ev.kind;
      const t = el('time', null, ev.at.slice(11, 16)); t.dateTime = ev.at; row.appendChild(t);
      const body = el('div'); const k = el('span', 'act-k act-k--' + ev.kind); k.setAttribute('aria-hidden', 'true');
      body.appendChild(k); body.appendChild(el('b', null, ev.title)); if (ev.detail) body.appendChild(el('small', null, ev.detail)); row.appendChild(body);
      list.appendChild(row);
    });
    if (!evs.length) list.appendChild(el('p', 'ds-empty', 'No events of these types for this person in the capture window.'));
  }
  const hash = decodeURIComponent(location.hash.slice(1)); if (hash && M[hash]) sel.value = hash;
  sel.addEventListener('change', () => { history.replaceState(null, '', '#' + encodeURIComponent(sel.value)); draw(); });
  draw();
})();
"""


def badge(status: str, label: str | None = None) -> str:
    if status not in STATUSES:
        raise ValueError(f"unknown status {status}")
    return f'<span class="ds-badge ds-badge--{status}">{e(label or LABEL[status])}</span>'


def insight(f: dict) -> str:
    for k in ("title", "found", "why", "todo"):
        if not f.get(k):
            raise ValueError(f"insight {f.get('id')}: '{k}' is required (design rule: insight first)")
    return (f'<article class="ds-insight ds-insight--{e(f["status"])}"><div class="ds-insight__head">{badge(f["status"])}'
            f'<span class="ds-insight__id">{e(f.get("id", ""))}</span><h3 class="ds-insight__title">{e(f["title"])}</h3></div>'
            '<div class="ds-insight__body">'
            f'<div class="ds-insight__part ds-insight__part--found"><span class="ds-insight__label">What we found</span><p>{e(f["found"])}</p></div>'
            f'<div class="ds-insight__part ds-insight__part--why"><span class="ds-insight__label">Why it matters</span><p>{e(f["why"])}</p></div>'
            f'<div class="ds-insight__part ds-insight__part--do"><span class="ds-insight__label">What to do</span><p>{e(f["todo"])}</p></div>'
            '</div></article>')


def table(cols: list[tuple[str, str, bool]], rows: list[dict], caption: str) -> str:
    num_cls = ' class="ds-num"'
    head = "".join(f'<th scope="col"{num_cls if num else ""}>{e(label)}</th>' for _, label, num in cols)
    body = "".join("<tr>" + "".join(f'<td{num_cls if num else ""}>{r.get(key, "")}</td>' for key, _, num in cols) + "</tr>" for r in rows)
    return f'<div class="ds-table-wrap"><table class="ds-table"><caption class="ds-sr">{e(caption)}</caption><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def stat(label: str, value, note: str = "") -> str:
    return (f'<div class="ds-stat"><span class="ds-stat__label">{e(label)}</span><span class="ds-stat__value">{e(str(value))}</span>'
            + (f'<span class="ds-stat__note">{e(note)}</span>' if note else "") + "</div>")


def render(m: dict) -> str:
    agents = m["agents"]
    ext = [c for c in m["clients"] if not c["delivered"]]
    deleg_accts = [a for a in m["accounts"] if a["delegated"]]
    agent_rows = [{"agent": e(a["agent"]), "status": badge(*AGENT_STATUS[a["status"]]), "since": e(a["available_since"]),
                   "reg": e(a["registered_on"] or ""), "skills": a["skills"], "on": len(a["skills_enabled"]),
                   "enabled": e(", ".join(a["skills_enabled"]))} for a in agents]
    client_rows = [{"client": e(c["api_client"]), "kind": badge("neutral", "Workday internal") if c["delivered"] else badge("warning", "Customer client"),
                    "people": len(c["accounts"]), "tokens": c["tokens"], "never": c["non_expiring"],
                    "last": e((c["last_grant"] or "")[:10])} for c in m["clients"]]
    kind_label = {"person_and_agent": ("warning", "Person and agent"), "agent_only": ("serious", "Agent only"),
                  "interactive": ("info", "Person only"), "failed_only": ("critical", "Failed only"), "system": ("neutral", "System")}
    acct_rows = [{"acct": f'<a href="#{e(a["account"])}" data-person="{e(a["account"])}">{e(a["account"])}</a>', "kind": badge(*kind_label[a["kind"]]),
                  "ui": a["interactive"], "api": a["delegated"], "fail": a["failed"], "clients": e(", ".join(a["api_clients"])),
                  "last": e((a["last"] or "")[:16].replace("T", " "))} for a in m["accounts"]]
    adoption = "".join(f"<li>{e(r['name'] or '')} <span class=\"ds-meta\">{e(r['status'] or '')}, {e(r['release'] or '')}</span></li>" for r in m["adoption"])
    blocked = "".join(f"<li><code>{e(str(k))}</code>: {e(str(v))}</li>" for k, v in m["blocked"].items())
    data = json.dumps(m["timelines"]).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    banner = ("Synthetic sample data: every name, account and client here is made up." if m.get("synthetic")
              else "PRIVATE: tenant data, including named people. Do not publish or commit this page (SEC-003).")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Agent and activity audit</title><style>{CSS}{EXTRA_CSS}</style></head>
<body class="ds">{site_header("check", "Agents and activity", base=SITE)}<main class="ds-page">
<section class="ds-hero"><p class="ds-eyebrow">Check · Agents and activity</p><h1 class="ds-title">Who and what is acting in Workday</h1>
<p class="ds-lede">Workday's own agents the customer switched on, the API clients that act as named people (delegated agents), and a timeline for any one person. Captured {e(str(m.get('captured_at') or ''))}.</p>
<div class="ds-callout ds-callout--{'good' if m.get('synthetic') else 'critical'}">{e(banner)}</div></section>
<section class="ds-section" aria-labelledby="h-top"><div class="ds-section__head"><h2 id="h-top">What we found</h2></div>
<div class="ds-grid ds-grid--stats">{stat('Workday agents active', sum(a['status'] == 'active' for a in agents), f"of {len(agents)} the tenant offers")}
{stat('Customer API clients', len(ext), 'acting as people through OAuth')}{stat('People with delegated sign-ons', len(deleg_accts), 'signed in by an API client')}
{stat('Tokens that never expire', sum(c['non_expiring'] for c in ext), 'on customer clients')}</div>
<div class="ds-stack">{''.join(insight(f) for f in m['findings'])}</div></section>
<section class="ds-section" aria-labelledby="h-agents"><div class="ds-section__head"><h2 id="h-agents">1. Workday agents</h2><p>From All Agent Definitions and All Agent Registrations. Skills on shows the skills switched on in the registration.</p></div>
{table([('agent','Agent',False),('status','Status',False),('since','Available since',False),('reg','Registered',False),('skills','Skills',True),('on','Skills on',True),('enabled','Skills switched on',False)], agent_rows, 'Workday agents')}
<details><summary>Adoption items the customer tracks ({len(m['adoption'])})</summary><ul>{adoption}</ul></details></section>
<section class="ds-section" aria-labelledby="h-deleg"><div class="ds-section__head"><h2 id="h-deleg">2. Delegated agents: API clients acting as people</h2><p>A refresh token means a person let that client sign in as them. Sign-ons with OAuth 2.0 are those clients at work.</p></div>
{table([('client','API client',False),('kind','Kind',False),('people','People',True),('tokens','Tokens',True),('never','Never expire',True),('last','Latest grant',False)], client_rows, 'API clients with refresh tokens')}
<h3>Sign-ons by account</h3>
{table([('acct','Account',False),('kind','Pattern',False),('ui','In person',True),('api','By API client',True),('fail','Failed',True),('clients','Customer clients granted',False),('last','Last sign-on (UTC)',False)], acct_rows, 'Sign-ons by account')}</section>
<section class="ds-section" aria-labelledby="h-time"><div class="ds-section__head"><h2 id="h-time">3. One person's timeline</h2><p>Sign-ons, access grants, data changes, sessions and business processes, newest first, grouped by day (UTC). Pick a person or click one above; switch event types on and off.</p></div>
<div class="act-controls"><label for="act-person">Person</label><select id="act-person"></select></div>
<div class="act-controls" id="act-kinds" role="group" aria-label="Event types"></div>
<p class="act-sum" id="act-sum" aria-live="polite"></p><div id="act-list"></div></section>
{('<p class="act-sum">Names shared by more than one account, so their business processes are left off the timeline: ' + e(', '.join(m.get('ambiguous_names', []))) + '</p>') if m.get('ambiguous_names') else ''}
<section class="ds-section" aria-labelledby="h-gaps"><div class="ds-section__head"><h2 id="h-gaps">Not in this capture yet</h2><p>Sources that exist but the capture account could not read. Each needs a security domain or tenant setting first.</p></div><ul class="act-gaps">{blocked or '<li>None</li>'}</ul></section>
<footer class="ds-footer">Built by activity/build.py from a tenant capture. Sources and queries: activity/sources.json.</footer>
</main>{site_footer(base=SITE, local=True)}
<script type="application/json" id="act-data">{data}</script>
<script>{TIMELINE_JS % json.dumps(KINDS)}
document.querySelectorAll('a[data-person]').forEach(a => a.addEventListener('click', () => {{ const s = document.getElementById('act-person'); s.value = a.dataset.person; s.dispatchEvent(new Event('change')); }}));</script>
<script>{UI_JS}</script></body></html>"""
