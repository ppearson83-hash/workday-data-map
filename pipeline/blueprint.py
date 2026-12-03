"""Render blueprint/*.md into data/blueprint/<pane>.json for the Blueprint tab (markdown is pinned in requirements.lock).

AI-042: one file per pane (overview, core, hr, finance, psa), each built only from its own part of blueprint/, so pull
requests that change different areas change different files and merge without a rebuild. The tab bar is drawn by
explorer/view-blueprint.js from PANES."""
import markdown, json, os, html, glob
md = lambda p: markdown.markdown(open(p).read(), extensions=['tables', 'fenced_code', 'sane_lists'])
AREAS = [('hr','HR'), ('finance','Finance'), ('psa','PSA')]
panes = {'overview': f'<div class="bp-pane md" data-k="overview">{md("blueprint/README.md")}</div>'}
core_sql = ''.join(f'-- ==== {os.path.basename(f)} ====\n' + open(f).read() + '\n'
                   for f in sorted(glob.glob('blueprint/core/migrations/*.sql')))
panes['core'] = (f'''<div class="bp-pane md" data-k="core" hidden>
  <div class="note">Shared core (HR-001): the canonical tables HR, Finance and PSA load on top of.</div>
  {md("blueprint/core/design.md")}
  <details><summary><b>Core migrations ({core_sql.lower().count("create table")} tables)</b></summary><pre class="mono">{html.escape(core_sql)}</pre></details></div>''')
for k, n in AREAS:
    others = sorted(f for f in glob.glob(f'blueprint/{k}/*.md') if not f.endswith('design.md'))
    links = ' · '.join(f'<a class="tl" href="{f}" target="_blank">{os.path.basename(f)}</a>' for f in others)
    sql = open(f'blueprint/{k}/schema.sql').read()
    panes[k] = (f'''<div class="bp-pane md" data-k="{k}" hidden>
      <div class="note">{n} design by its research thread. More detail: {links} · <a class="tl" href="blueprint/{k}/schema.sql" download>schema.sql</a>
      · <a class="tl" href="#processes/{n}">{n} business processes</a></div>
      {md(f"blueprint/{k}/design.md")}
      <details><summary><b>Proposed Postgres schema ({sql.lower().count("create table")} tables)</b></summary><pre class="mono">{html.escape(sql)}</pre></details></div>''')
os.makedirs('data/blueprint', exist_ok=True)
for old in glob.glob('data/blueprint/*.json'):
    if os.path.basename(old)[:-5] not in panes: os.remove(old)
for k, pane in panes.items():
    json.dump({'html': pane}, open(f'data/blueprint/{k}.json', 'w'))
if os.path.exists('data/blueprint.json'): os.remove('data/blueprint.json')  # the single-file form before AI-042
print('ok', sum(len(p) for p in panes.values()))
