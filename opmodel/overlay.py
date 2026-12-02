"""Private tenant overlay for the operating model (OPM-002).

The public page (opmodel/operating_model.json) shows who runs each process from Workday documentation and inference.
This compares it with what a tenant actually routed: business process step history (WQL `businessProcessSteps`), one
row per step of every process instance, with the security group each step was routed to.

Inputs, all in a private store (never this repository):
  - a gated pull's extract: `<pull store>/extract/wql_any-*.jsonl` (assessment connector, security/pull_gate), or
  - a demo-tenant capture: `<capture>/bulk/<run>/bp_step_routing_order.*.jsonl.gz` (capture/ workflow, GET only).
A row needs `businessProcessDefinition` (or `businessProcessName`) and `stepType`. Who a step went to comes from
`workflowStepSecurityGroup` (the capture) or, in a gated pull, from `awaitingRoles` (SEC-043, OPM-004). A role or group
becomes a team through teams.json's group names or aliases.json (team ids only); failing that, a whole-word role word
from the event shaper (assessment/events/mappings/bp_step_steps_wql.json step_roles, through teams.json's role_codes,
leaving out words that name no one team) gives a "role word only" team. An extract with neither
field still gives which step types each process really runs, and the "who" columns say "not read".

A gated pull's role names never reach the output (SEC-043 condition 3): only team ids, counts and the process types
are written, and process names lose any ' for <organization>' suffix. Roles no team claims are counted, not named;
read them from the pull's raw extract in the private store to write aliases.json. A role matched only by a role word
is reported apart ("role word only") and never confirms or contradicts the documented model. A gated extract and a
capture cannot be read in one run.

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
STEP_MAPPING = ROOT / 'assessment' / 'events' / 'mappings' / 'bp_step_steps_wql.json'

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


def role_words():
    """[(word, team id)] from the event shaper's role words and teams.json's role_codes, most specific first."""
    codes = json.loads((ROOT / 'opmodel' / 'teams.json').read_text())['role_codes']
    rules = json.loads(STEP_MAPPING.read_text()).get('step_roles') or []
    return [(w.lower(), codes[c]) for w, c in rules if c in codes]


def key(name):
    n = re.sub(r'\s*\([^()]*\)', '', name)  # map names carry notes such as '(Benefit Event)' or '(DO NOT USE)'
    n = re.sub(r'[^a-z0-9]+', ' ', n.lower()).strip()
    return re.sub(r'\s+(event|business process)$', '', n)


FOR_ORG = re.compile(r'\s+for\s+.+$')
# Role words that name no one team (a "Security Manager" is not a people manager): never used to claim a role.
AMBIGUOUS_WORDS = {'manager', 'employee', 'worker', 'finance', 'initiator'}


def build(rows, model, teams_cfg, aliases, words=None):
    ids = {t['id'] for t in teams_cfg['teams']} | set(RELATIONAL.values())
    bad = sorted(v for v in aliases.values() if v not in ids)
    if bad:
        raise ValueError(f'aliases.json: not a team id: {", ".join(map(str, bad))}')
    g2t = {g.lower(): t['id'] for t in teams_cfg['teams'] for g in t['groups']}
    g2t.update({k.lower(): v for k, v in aliases.items()})
    words = role_words() if words is None else words
    words = [(re.compile(r'\b' + re.escape(w) + r'\b'), t) for w, t in words if w not in AMBIGUOUS_WORDS]
    cache = {}

    def team_of(g):
        """(team, how): how is 'group' for a group name, alias or relationship, 'word' for a role word only."""
        gl = g.lower()
        if gl not in cache:
            t = RELATIONAL.get(gl) or g2t.get(gl) or next((g2t[n.lower()] for n in norm(g) if n.lower() in g2t), None)
            if t:
                cache[gl] = (t, 'group')
            else:
                t = next((tid for w, tid in words if w.search(gl)), None)
                cache[gl] = (t, 'word') if t else (None, None)
        return cache[gl]
    by_name = {}
    for b in model['processes']:
        by_name.setdefault(key(b['name']), b)
    doc = collections.defaultdict(lambda: collections.defaultdict(set))  # bp_id -> role -> teams
    for l in model['links']:
        doc[l['bp_id']][l['role']].add(l['team'])

    steps = collections.defaultdict(collections.Counter)        # process -> step type -> rows
    routed = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))  # process -> role -> team
    raw_groups = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))  # process -> role -> group
    by_word = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))  # role word only
    word_steps = collections.Counter()
    unmapped, group_read, sources = collections.Counter(), False, set()
    for r in rows:
        p = process_name(r)
        if 'awaitingRoles' in r:            # a gated pull: '<type> for <organization>' names the organisation
            p = FOR_ORG.sub('', p)
        st = label(r.get('stepType')).lower()
        steps[p][st or 'unknown'] += 1
        role = ROLE.get(st)
        field = next((f for f in ('workflowStepSecurityGroup', 'awaitingRoles') if f in r), None)
        if field:
            group_read = True
            sources.add(field)
        if not role or not field:
            continue
        for g in labels(r.get(field)):
            raw_groups[p][role][g] += 1
            team, how = team_of(g)
            if how == 'group':
                routed[p][role][team] += 1
            elif how == 'word':                 # less certain: reported apart, never confirms or contradicts
                by_word[p][role][team] += 1
                word_steps[team] += 1
            else:
                unmapped[g] += 1

    if len(sources) > 1:
        # A gated pull's role names are never written; a capture's group names are. Mixed, one would leak the other.
        raise ValueError('the inputs mix a gated pull (awaitingRoles) with a capture (workflowStepSecurityGroup): '
                         'run the overlay on each separately')
    gated = sources == {'awaitingRoles'}
    procs, matched = [], 0
    for p in sorted(steps):
        b = by_name.get(key(p)) or by_name.get(key(FOR_ORG.sub('', p)))  # '<type> for <organization>'
        matched += bool(b)
        row = {'process': p, 'bp_id': b['bp_id'] if b else None, 'area': b['area'] if b else None,
               'steps': dict(steps[p].most_common()),
               'approval_steps': sum(n for s, n in steps[p].items() if ROLE.get(s) == 'approves')}
        if group_read:
            row['tenant'] = {role: dict(c.most_common()) for role, c in routed[p].items()}
            if by_word[p]:
                row['tenant_role_word_only'] = {role: dict(c.most_common()) for role, c in by_word[p].items()}
            if not gated:
                row['groups'] = {role: dict(c.most_common()) for role, c in raw_groups[p].items()}
            if b:
                cmp = {}  # teams by group name, alias or relationship only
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
                low = {g.lower(): g for g in raw_groups[p]['approves']}
                same = [g for g in raw_groups[p]['initiates'] if g.lower() in low]   # case aside
                # a gated pull's role names stay out of the output: the teams they belong to, or a count
                row['same_group_start_and_approve'] = sorted(
                    {(team_of(g)[0] if team_of(g)[1] == 'group' else 'unclaimed') for g in same}) if gated \
                    else sorted(same)
        if b and doc[b['bp_id']]['approves'] and not row['approval_steps']:
            row['documented_approval_never_ran'] = True
        procs.append(row)

    out = {'_comment': 'Private (SEC-003): tenant routing. Never commit or publish.',
           'group_read': group_read, 'rows': sum(sum(c.values()) for c in steps.values()),
           'processes': len(procs), 'matched_to_map': matched,
           'who_from': 'awaiting roles (gated pull)' if gated else 'routed group' if group_read else None,
           'unmapped_groups': ({'roles': len(unmapped), 'steps': sum(unmapped.values())} if gated
                               else dict(unmapped.most_common())),
           'teams_by_role_word': dict(word_steps.most_common()),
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
        if o.get('who_from') == 'awaiting roles (gated pull)':
            u = o['unmapped_groups']
            L += ['', '## Roles no team claims', '',
                  f"{u.get('roles', 0)} roles on {u.get('steps', 0)} steps. Their names are not written here (SEC-043): read them "
                  'from the raw extract in the private store, add each to aliases.json beside this report, then run again.']
        elif o['unmapped_groups']:
            L += ['', '## Groups no team claims', '', 'Add each to aliases.json beside this report, then run again.', '']
            L += [f'- {g} ({n} steps)' for g, n in o['unmapped_groups'].items()]
        if o.get('teams_by_role_word'):
            L += ['', f"Matched by a role word only (less certain): "
                  f"{', '.join(f'{tn.get(t, t)} {n}' for t, n in o['teams_by_role_word'].items())} steps."]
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
          f"who from: {o['who_from'] or 'not read'}. Written to the private store.")


if __name__ == '__main__':
    main(sys.argv[1:])
