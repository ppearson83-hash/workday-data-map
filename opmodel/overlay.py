"""Private tenant overlay for the operating model (OPM-002).

The public page (opmodel/operating_model.json) shows who runs each process from Workday documentation and inference.
This compares it with what a tenant actually routed: business process step history (WQL `businessProcessSteps`), one
row per step of every process instance, with the security group each step was routed to.

Inputs, all in a private store (never this repository):
  - a gated pull's extract: `<pull store>/extract/wql_any-*.jsonl` (assessment connector, security/pull_gate), or
  - a demo-tenant capture: `<capture>/bulk/<run>/bp_step_routing_order.*.jsonl.gz` (capture/ workflow, GET only).
A row needs `businessProcessDefinition` (or `businessProcessName`) and `stepType`; `workflowStepSecurityGroup` gives
who it was routed to. A gated pull reads the group only once the pull plan names a field for it (see README), so an
extract without it still gives which step types each process really runs, and the "who" columns say "not read".

Output (to `<out>/`, which store.root() refuses inside a git work tree or a public/ folder):
  overlay.json   per process: tenant step counts by step type, tenant teams by role, and the comparison with the
                 documented links (confirmed, documented only, tenant only); tenant RACI per area; same-group start
                 and approve; groups no team claims
  overlay.md     the same as a short report

Group names a tenant uses that teams.json does not hold go in `<out>/aliases.json` ({"<tenant group>": "<team id>"}),
kept in the private store with the overlay because the names are tenant data (SEC-003).

    python3 opmodel/overlay.py <out dir> <input> [<input> ...]
"""
import collections
import gzip
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import importlib.util  # noqa: E402


def _load(name, path):
    # Loaded by path under a unique name: other folders have their own build.py and store.py on sys.path in a full
    # pytest run, so a plain `import build` can pick up the wrong one.
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


storemod = _load('opmodel_store_guard', ROOT / 'assessment' / 'snapshots' / 'store.py')  # private-store guard
opbuild = _load('opmodel_build', ROOT / 'opmodel' / 'build.py')
norm = opbuild.norm

ROLE = {  # Workday step type -> the role the routed group plays in the process
    'initiation': 'initiates', 'approval': 'approves', 'approval chain': 'approves', 'consolidated approval': 'approves',
    'to do': 'consulted', 'review documents': 'consulted', 'action': 'consulted', 'tasks': 'consulted',
    'shared participation': 'consulted',
}
AUTOMATED = {'service', 'batch/job', 'integration', 'report'}
# Workday routes some steps to a relationship, not a group: the person who started it or their manager's manager.
RELATIONAL = {'initiator': 'initiator', "manager's manager": 'people_managers'}


def label(v):
    if isinstance(v, dict):
        return v.get('descriptor') or ''
    if isinstance(v, list):
        return '; '.join(label(x) for x in v if label(x))
    return str(v or '')


def labels(v):
    if isinstance(v, list):
        return [label(x) for x in v if label(x)]
    return [label(v)] if label(v) else []


def process_name(row):
    """'Supplier Invoice Event (Default Definition)' and 'Hire (Simplified for Data Entry)' -> the process type."""
    d = label(row.get('businessProcessDefinition')) or label(row.get('businessProcessName'))
    # The definition's note can sit before a ' for <organization>' suffix as well as at the end.
    return re.sub(r'\s*\((?:default definition|simplified[^)]*|[^)]*definition[^)]*)\)', '', d, flags=re.I).strip()


def read_rows(paths):
    for p in paths:
        p = Path(p)
        files = sorted(p.glob('extract/wql_any-*.jsonl')) + sorted(p.glob('*.jsonl')) + sorted(p.glob('*.jsonl.gz')) \
            if p.is_dir() else [p]
        for f in files:
            op = gzip.open if f.suffix == '.gz' else open
            with op(f, 'rt', encoding='utf-8') as fh:
                for line in fh:
                    line = line.strip()
                    if line and line != '{}':
                        r = json.loads(line)
                        if isinstance(r, dict) and (r.get('businessProcessDefinition') or r.get('businessProcessName')):
                            yield r


def key(name):
    n = re.sub(r'\s*\([^()]*\)', '', name)  # map names carry notes such as '(Benefit Event)' or '(DO NOT USE)'
    n = re.sub(r'[^a-z0-9]+', ' ', n.lower()).strip()
    return re.sub(r'\s+(event|business process)$', '', n)


def build(rows, model, teams_cfg, aliases):
    g2t = {g.lower(): t['id'] for t in teams_cfg['teams'] for g in t['groups']}
    g2t.update({k.lower(): v for k, v in aliases.items()})
    by_name = {}
    for b in model['processes']:
        by_name.setdefault(key(b['name']), b)
    doc = collections.defaultdict(lambda: collections.defaultdict(set))  # bp_id -> role -> teams
    for l in model['links']:
        doc[l['bp_id']][l['role']].add(l['team'])

    steps = collections.defaultdict(collections.Counter)        # process -> step type -> rows
    routed = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))  # process -> role -> team
    raw_groups = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))  # process -> role -> group
    unmapped, group_read = collections.Counter(), False
    for r in rows:
        p = process_name(r)
        st = label(r.get('stepType')).lower()
        steps[p][st or 'unknown'] += 1
        role = ROLE.get(st)
        if 'workflowStepSecurityGroup' in r:
            group_read = True
        if not role:
            continue
        for g in labels(r.get('workflowStepSecurityGroup')):
            raw_groups[p][role][g] += 1
            gl = g.lower()
            team = RELATIONAL.get(gl) or g2t.get(gl) or next((g2t[n.lower()] for n in norm(g) if n.lower() in g2t), None)
            if team:
                routed[p][role][team] += 1
            else:
                unmapped[g] += 1

    procs, matched = [], 0
    for p in sorted(steps):
        b = by_name.get(key(p)) or by_name.get(key(re.sub(r'\s+for\s+.+$', '', p)))  # '<type> for <organization>'
        matched += bool(b)
        row = {'process': p, 'bp_id': b['bp_id'] if b else None, 'area': b['area'] if b else None,
               'steps': dict(steps[p].most_common()),
               'approval_steps': sum(n for s, n in steps[p].items() if ROLE.get(s) == 'approves')}
        if group_read:
            row['tenant'] = {role: dict(c.most_common()) for role, c in routed[p].items()}
            row['groups'] = {role: dict(c.most_common()) for role, c in raw_groups[p].items()}
            if b:
                cmp = {}
                for role in ('initiates', 'approves'):
                    d, t = doc[b['bp_id']][role], set(routed[p][role]) - {'initiator'}
                    if not t:
                        # No step of this role carried a group that names a team (self-service starts usually carry
                        # none, or only the relational Initiator), so the tenant neither confirms nor contradicts.
                        if d:
                            cmp[role] = {'not_recorded': sorted(d)}
                        continue
                    if d or t:
                        cmp[role] = {'confirmed': sorted(d & t), 'documented_only': sorted(d - t), 'tenant_only': sorted(t - d)}
                row['compare'] = cmp
                same = set(raw_groups[p]['initiates']) & set(raw_groups[p]['approves'])
                row['same_group_start_and_approve'] = sorted(same)
        if b and doc[b['bp_id']]['approves'] and not row['approval_steps']:
            row['documented_approval_never_ran'] = True
        procs.append(row)

    out = {'_comment': 'Private (SEC-003): tenant routing. Never commit or publish.',
           'group_read': group_read, 'rows': sum(sum(c.values()) for c in steps.values()),
           'processes': len(procs), 'matched_to_map': matched, 'unmapped_groups': dict(unmapped.most_common()),
           'process_rows': procs}
    if group_read:
        out['summary'] = summary(procs, model)
    return out


def summary(procs, model):
    """Counts across processes matched to the map, and the tenant RACI per area (teams by routed steps)."""
    s = collections.Counter()
    area = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for p in procs:
        for role, c in (p.get('compare') or {}).items():
            for k in ('confirmed', 'documented_only', 'tenant_only', 'not_recorded'):
                s[f'{role}_{k}'] += len(c.get(k, []))
        if p.get('same_group_start_and_approve'):
            s['same_group_processes'] += 1
        if p.get('documented_approval_never_ran'):
            s['documented_approval_never_ran'] += 1
        if p['area']:
            for role, c in (p.get('tenant') or {}).items():
                area[p['area']][role].update(c)
    raci = []
    for a in sorted(area):
        def top(role):
            c = area[a][role]
            tot = sum(c.values())
            return [t for t, n in c.most_common() if tot and n / tot >= 0.2 and t != 'initiator']
        doc = next((r for r in model['raci'] if r['area'] == a), {})
        raci.append({'area': a, 'R': top('initiates'), 'A': top('approves'), 'C': top('consulted'),
                     'documented_R': doc.get('R', []), 'documented_A': doc.get('A', [])})
    return {'counts': dict(s), 'raci': raci}


def report(o, model):
    tn = {t['id']: t['name'] for t in model['teams']} | {'initiator': 'the person who started it'}
    names = lambda ids: ', '.join(tn.get(i, i) for i in ids) or '-'
    L = ['# Operating model: tenant overlay (private)', '',
         f"{o['rows']:,} step rows across {o['processes']} process types; {o['matched_to_map']} match a process on the map.", '']
    if not o['group_read']:
        L += ['The extract has no routed security group, so this shows only which step types each process runs.', '']
    else:
        c = o['summary']['counts']
        L += ['## How the documented model holds up', '',
              f"- Approving teams: {c.get('approves_confirmed', 0)} confirmed, {c.get('approves_documented_only', 0)} documented but never routed, "
              f"{c.get('approves_tenant_only', 0)} routed but not documented; {c.get('approves_not_recorded', 0)} on processes whose approvals carried no routed group.",
              f"- Starting teams: {c.get('initiates_confirmed', 0)} confirmed, {c.get('initiates_documented_only', 0)} documented only, "
              f"{c.get('initiates_tenant_only', 0)} tenant only.",
              f"- {c.get('documented_approval_never_ran', 0)} processes have a documented approver but no approval step ran.",
              f"- {c.get('same_group_processes', 0)} processes were started and approved by the same group.", '',
              '## Tenant RACI per area', '', '| Area | Starts (tenant) | Approves (tenant) | Approves (documented) |', '| --- | --- | --- | --- |']
        L += [f"| {r['area']} | {names(r['R'])} | {names(r['A'])} | {names(r['documented_A'])} |" for r in o['summary']['raci']]
        if o['unmapped_groups']:
            L += ['', '## Groups no team claims', '', 'Add each to aliases.json beside this report, then run again.', '']
            L += [f'- {g} ({n} steps)' for g, n in o['unmapped_groups'].items()]
    L += ['', '## Processes with the most approval steps', '', '| Process | Approval steps | Step types |', '| --- | --- | --- |']
    top = sorted(o['process_rows'], key=lambda p: -p['approval_steps'])[:25]
    L += [f"| {p['process']} | {p['approval_steps']} | {', '.join(f'{k} {v}' for k, v in list(p['steps'].items())[:4])} |" for p in top]
    return '\n'.join(L) + '\n'


def model_links():
    """The documented model with its links, rebuilt from the map (operating_model.json keeps only aggregates)."""
    return opbuild.build(with_links=True)


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    out = storemod.root(argv[0])
    aliases = json.loads((out / 'aliases.json').read_text()) if (out / 'aliases.json').exists() else {}
    teams_cfg = json.loads((ROOT / 'opmodel' / 'teams.json').read_text())
    model = model_links()
    o = build(read_rows(argv[1:]), model, teams_cfg, aliases)
    for name, text in (('overlay.json', json.dumps(o, indent=1, ensure_ascii=False) + '\n'), ('overlay.md', report(o, model))):
        p = out / name
        p.write_text(text, encoding='utf-8')
        os.chmod(p, 0o600)
    print(f"overlay: {o['rows']} rows, {o['processes']} process types, {o['matched_to_map']} on the map, "
          f"group read: {o['group_read']}, unmapped groups: {len(o['unmapped_groups'])}. Written to the private store.")


if __name__ == '__main__':
    main(sys.argv[1:])
