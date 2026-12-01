"""Render blueprint/*.md into data/blueprint.json for the Blueprint tab (markdown is pinned in requirements.lock)."""
import markdown, json, os, html, glob
md = lambda p: markdown.markdown(open(p).read(), extensions=['tables', 'fenced_code', 'sane_lists'])
AREAS = [('hr','HR'), ('finance','Finance'), ('psa','PSA')]
tabs = ['<div class="tabs2" id="bptabs"><button data-k="overview" class="on">Overview</button><button data-k="core">Core</button>' + ''.join(f'<button data-k="{k}">{n}</button>' for k, n in AREAS) + '</div>']
panes = [f'<div class="bp-pane md" data-k="overview">{md("blueprint/README.md")}</div>']
core_sql = ''.join(f'-- ==== {os.path.basename(f)} ====\n' + open(f).read() + '\n'
                   for f in sorted(glob.glob('blueprint/core/migrations/*.sql')))
panes.append(f'''<div class="bp-pane md" data-k="core" hidden>
  <div class="note">Shared core (HR-001): the canonical tables HR, Finance and PSA load on top of.</div>
  {md("blueprint/core/design.md")}
  <details><summary><b>Core migrations ({core_sql.lower().count("create table")} tables)</b></summary><pre class="mono">{html.escape(core_sql)}</pre></details></div>''')
for k, n in AREAS:
    others = sorted(f for f in glob.glob(f'blueprint/{k}/*.md') if not f.endswith('design.md'))
    links = ' · '.join(f'<a class="tl" href="{f}" target="_blank">{os.path.basename(f)}</a>' for f in others)
    sql = open(f'blueprint/{k}/schema.sql').read()
    panes.append(f'''<div class="bp-pane md" data-k="{k}" hidden>
      <div class="note">{n} design by its research thread. More detail: {links} · <a class="tl" href="blueprint/{k}/schema.sql" download>schema.sql</a>
      · <a class="tl" href="#processes/{n}">{n} business processes</a></div>
      {md(f"blueprint/{k}/design.md")}
      <details><summary><b>Proposed Postgres schema ({sql.lower().count("create table")} tables)</b></summary><pre class="mono">{html.escape(sql)}</pre></details></div>''')
json.dump({'html': ''.join(tabs + panes)}, open('data/blueprint.json', 'w'))
print('ok', sum(len(p) for p in panes))
