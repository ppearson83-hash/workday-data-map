"""Operating model layer (OPM-001): teams, overlaps, RACI, segregation of duties and agent slots on the process map.

Reads the published map (data/processes.parquet, data/sod_matrix.parquet, data/process_steps.parquet), the autonomy
policy (security/autonomy/commands.csv) and the hand-kept team list (opmodel/teams.json). Writes
opmodel/operating_model.json, which the explorer's Operating model page (explorer/view-opmodel.js) shows.

Every link keeps where it came from: `docs` (Workday documentation) or `inferred` (a knowledge base inferred it).
Nothing here is read from a tenant, so nothing is tenant-verified; the page says so.

    python3 opmodel/build.py            # rebuild
    python3 opmodel/build.py --check    # fail if the committed file is stale (CI, tests/test_opmodel.py)
"""
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict

import duckdb

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'opmodel', 'operating_model.json')
RANK = {'docs': 2, 'inferred': 1}
# A team counts in a RACI letter when it holds at least this share of that area's links of that kind.
SHARE = 0.2


def norm(g):
    """Group text from the knowledge bases to the names teams.json uses: drop notes in brackets, split 'A / B', 'A or B'."""
    g = g.strip()
    if g.startswith('(') and g.endswith(')'):  # a placeholder such as "(launched by Hire)"
        return [g[1:-1]]
    g = re.sub(r'\s*\([^()]*\)', '', g).strip()
    return [p.strip() for p in re.split(r'\s+/\s+|\s+or\s+', g) if p.strip()]


def load():
    con = duckdb.connect()
    d = lambda t: os.path.join(ROOT, 'data', t + '.parquet')
    procs = con.sql(f"select bp_id, name, area, subarea, initiators, approvers, source from '{d('processes')}'").fetchall()
    sod = con.sql(f"""select bp_id, bp_name, area, initiating_groups, approving_groups, both_groups, conflict,
                      initiate_source, approve_source, money_event from '{d('sod_matrix')}'""").fetchall()
    steps = con.sql(f"""select bp_id, step_type, "group", source from '{d('process_steps')}'""").fetchall()
    with open(os.path.join(ROOT, 'security/autonomy/commands.csv'), newline='') as f:
        tiers = {r['bp_id']: r['tier'] for r in csv.DictReader(f)}
    return procs, sod, steps, tiers


def build(with_links=False):
    cfg = json.load(open(os.path.join(ROOT, 'opmodel/teams.json')))
    procs, sod, steps, autonomy = load()
    g2t = {}
    for t in cfg['teams']:
        for g in t['groups']:
            assert g.lower() not in g2t, f'{g} is in two teams'
            g2t[g.lower()] = t['id']
    ignore = {x.lower() for x in cfg['ignore']}
    teams = {t['id']: t for t in cfg['teams']}
    unmapped = Counter()

    def to_teams(text, sep):
        out = []
        for raw in (text or '').split(sep):
            for g in norm(raw.strip()) if raw.strip() else []:
                k = g.lower()
                if k in ignore:
                    continue
                if k in g2t:
                    out.append(g2t[k])
                else:
                    unmapped[g] += 1
        return out

    # 1. Process areas.
    A = cfg['areas']
    rules = [(re.compile(rx), key) for rx, key in A['name_rules']]
    bp = {}
    for bp_id, name, area, sub, ini, app, src in procs:
        key, how = f'{area}|{sub}', 'catalogue'
        if not sub:
            key = next((k for rx, k in rules if rx.search(name)), f'{area}|')
            how = 'inferred'
        bp[bp_id] = {'name': name, 'function': area, 'key': key, 'area_source': how}
    for bp_id, name, area, *_ in sod:
        if bp_id not in bp:
            key = next((k for rx, k in rules if rx.search(name)), f'{area}|')
            bp[bp_id] = {'name': name, 'function': area, 'key': key, 'area_source': 'inferred'}
    for b in bp.values():
        b['area'] = A['labels'].get(b['key']) or f"Other {b['function'].lower()}"
        b['stream'] = A['streams'].get(b['area'], 'Other')

    # 2. Links: (bp, team, role) -> best source. Roles: initiates, approves, consulted (review / to-do steps), informed.
    links = {}

    def add(bp_id, team, role, src):
        k = (bp_id, team, role)
        if RANK.get(src, 0) > RANK.get(links.get(k), 0):
            links[k] = src

    src_of = lambda s: 'docs' if s in ('docs', 'workday_docs', 'catalog') else 'inferred'
    # The SoD matrix records the source of each side (FIN-024 approvers are inferred from group descriptions even
    # where the process itself is documented), so its side source wins over the process row's overall source.
    # A process can have one row per knowledge base: keep the better-ranked source of each side.
    side_src = {}
    best = lambda a, b: a if RANK.get(src_of(a), 0) >= RANK.get(src_of(b), 0) or not b else b
    for r in sod:
        si, sa = side_src.get(r[0], ('', ''))
        side_src[r[0]] = (best(si, r[7]) if si else r[7], best(sa, r[8]) if sa else r[8])
    for bp_id, name, area, sub, ini, app, src in procs:
        si, sa = side_src.get(bp_id, ('', ''))
        for t in to_teams(ini, ';'):
            add(bp_id, t, 'initiates', src_of(si or src))
        for t in to_teams(app, ';'):
            add(bp_id, t, 'approves', src_of(sa or src))
    sod_by = {}
    for bp_id, name, area, ig, ag, both, conflict, isrc, asrc, money in sod:
        # Several rows per process (one per knowledge base): a flag set in any row holds.
        pb, pc, pm = sod_by.get(bp_id, ('', '', 'no'))
        sod_by[bp_id] = (pb or both, 'yes' if 'yes' in (pc, conflict) else (pc or conflict), 'yes' if 'yes' in (pm, money) else money)
        for t in to_teams(ig, '|'):
            add(bp_id, t, 'initiates', src_of(isrc or 'inferred'))
        for t in to_teams(ag, '|'):
            add(bp_id, t, 'approves', src_of(asrc or 'inferred'))
    step_role = {'review': 'consulted', 'to-do': 'consulted', 'notification': 'informed'}
    for bp_id, stype, grp, src in steps:
        if stype in step_role:
            for t in to_teams(grp, ';'):
                add(bp_id, t, step_role[stype], src_of(src))

    # 3. Heat: team x area.
    heat = defaultdict(lambda: Counter())
    for (bp_id, team, role), src in links.items():
        heat[(team, bp[bp_id]['area'])][role] += 1
        heat[(team, bp[bp_id]['area'])]['inferred' if src == 'inferred' else 'docs'] += 1
    area_n = Counter(b['area'] for b in bp.values())
    areas = []
    for name, n in sorted(area_n.items()):
        bps = [b for b in bp.values() if b['area'] == name]
        areas.append({'area': name, 'stream': bps[0]['stream'], 'functions': sorted({b['function'] for b in bps}),
                      'processes': n, 'area_inferred': sum(b['area_source'] == 'inferred' for b in bps)})

    # 4. RACI per area.
    raci = []
    for a in areas:
        by_role = defaultdict(Counter)
        srcs = Counter()
        for (bp_id, team, role), src in links.items():
            if bp[bp_id]['area'] == a['area']:
                by_role[role][team] += 1
                srcs[src] += 1

        def top(role, share=SHARE):
            c = by_role[role]
            tot = sum(c.values())
            return [t for t, n in c.most_common() if tot and n / tot >= share]
        R, Acc = top('initiates'), top('approves')
        C = [t for t in top('consulted', 0) + [t for t in by_role['approves'] if t not in Acc] if t not in R + Acc]
        I = [t for t in top('informed', 0) if t not in R + Acc + C]
        raci.append({'area': a['area'], 'stream': a['stream'], 'R': R, 'A': Acc, 'C': sorted(set(C), key=C.index), 'I': I,
                     'links': sum(srcs.values()), 'inferred_share': round(srcs['inferred'] / max(1, sum(srcs.values())), 2)})

    # 5. Overlaps: teams that act on the same processes.
    by_bp = defaultdict(lambda: defaultdict(set))
    for (bp_id, team, role) in links:
        by_bp[bp_id][team].add(role)
    pair = defaultdict(lambda: {'processes': 0, 'handoffs': 0, 'areas': Counter()})
    for bp_id, tm in by_bp.items():
        ts = sorted(tm)
        for i, x in enumerate(ts):
            for y in ts[i + 1:]:
                p = pair[(x, y)]
                p['processes'] += 1
                p['areas'][bp[bp_id]['area']] += 1
                # A hand-off: one team starts, the other approves.
                if ('initiates' in tm[x] and 'approves' in tm[y]) or ('initiates' in tm[y] and 'approves' in tm[x]):
                    p['handoffs'] += 1
    overlaps = [{'a': x, 'b': y, 'processes': p['processes'], 'handoffs': p['handoffs'],
                 'areas': [k for k, _ in sorted(p['areas'].items(), key=lambda kv: (-kv[1], kv[0]))[:4]]}
                for (x, y), p in sorted(pair.items(), key=lambda kv: (-kv[1]['processes'], kv[0]))]

    # 6. Segregation of duties.
    same_team = []
    for bp_id, tm in sorted(by_bp.items()):
        both = sorted(t for t, roles in tm.items() if {'initiates', 'approves'} <= roles)
        if not both:
            continue
        sb = sod_by.get(bp_id, ('', '', 'no'))
        same_team.append({'bp_id': bp_id, 'process': bp[bp_id]['name'], 'area': bp[bp_id]['area'], 'teams': both,
                          'same_group': sb[1] == 'yes', 'money_event': sb[2] == 'yes',
                          'source': 'inferred' if any(links[(bp_id, t, r)] == 'inferred' for t in both for r in ('initiates', 'approves')) else 'docs'})
    S = cfg['sod_pairs']
    toxic = []
    for code, da, db, label in S['rules']:
        ta, tb = S['duties'][da], S['duties'][db]
        toxic.append({'rule': code, 'label': label, 'duty_a': da, 'duty_b': db, 'teams_a': ta, 'teams_b': tb,
                      'same_team': sorted(set(ta) & set(tb)), 'source': 'inferred'})

    # 7. Teams with their footprint and agent slots (autonomy tier of each process the team starts).
    out_teams = []
    for t in cfg['teams']:
        mine = {(b, r) for (b, tm, r) in links if tm == t['id']}
        ini = sorted({b for b, r in mine if r == 'initiates'})
        app = sorted({b for b, r in mine if r == 'approves'})
        tiers = Counter(autonomy.get(b, 'no_policy') for b in ini)
        foot = Counter(bp[b]['area'] for b, _ in mine)
        out_teams.append({**{k: t[k] for k in ('id', 'name', 'function', 'tier')}, 'groups': t['groups'],
                          'processes': len({b for b, _ in mine}), 'initiates': len(ini), 'approves': len(app),
                          'areas': [k for k, _ in sorted(foot.items(), key=lambda kv: (-kv[1], kv[0]))],
                          'agent': {'draft_only': tiers['draft_only'], 'human_only': tiers['human_only'],
                                    'rule_completed': tiers['rule_completed'], 'no_policy': tiers['no_policy']}})

    total_links = len(links)
    out = {
        '_comment': 'Generated by opmodel/build.py from data/ and opmodel/teams.json. Do not edit.',
        'basis': {'processes': len(bp), 'links': total_links,
                  'inferred_links': sum(1 for s in links.values() if s == 'inferred'),
                  'areas_inferred': sum(b['area_source'] == 'inferred' for b in bp.values()),
                  'links_verified_live': 0,
                  'note': 'Teams group delivered Workday security groups by role. Links come from Workday documentation or are inferred by the knowledge bases; none is verified against a tenant.'},
        'tiers': cfg['tiers'],
        'teams': out_teams,
        'areas': areas,
        'heat': [{'team': tm, 'area': ar, 'initiates': c['initiates'], 'approves': c['approves'],
                  'consulted': c['consulted'], 'informed': c['informed'], 'inferred': c['inferred']}
                 for (tm, ar), c in sorted(heat.items())],
        'raci': raci,
        'overlaps': overlaps,
        'sod': {'same_team': same_team, 'toxic_pairs': toxic},
        'unmapped': sorted(unmapped),
        'calendar': calendar(teams, {k: v['name'] for k, v in bp.items()}, autonomy, cfg['sod_pairs']['rules'], links),
    }
    if with_links:  # for opmodel/overlay.py only; never written to the published file
        out['processes'] = [{'bp_id': k, 'name': v['name'], 'area': v['area']} for k, v in sorted(bp.items())]
        out['links'] = [{'bp_id': b, 'team': t, 'role': r, 'source': s} for (b, t, r), s in sorted(links.items())]
    return out


WD_KINDS = ('task', 'setup', 'report')
ANCHORS = {'month_end', 'close_day', 'pay_date', 'quarter_end', 'year_end', 'month', 'weekday', 'daily', 'event'}
MODES = ('automate', 'agent_assist', 'human_only')
DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri')


def map_groups():
    """Security group names per business process from the map: who starts, approves or acts on a step."""
    con = duckdb.connect()
    d = lambda t: os.path.join(ROOT, 'data', t + '.parquet')
    out = defaultdict(set)
    for b, ini, app in con.sql(f"select bp_id, initiators, approvers from '{d('processes')}'").fetchall():
        for raw in (ini or '').split(';') + (app or '').split(';'):
            for g in norm(raw) if raw.strip() else []:
                out[b].add(g.lower())
    for b, g in con.sql(f"""select bp_id, "group" from '{d('process_steps')}'""").fetchall():
        for x in norm(g or '') if (g or '').strip() else []:
            out[b].add(x.lower())
    names = {r[0] for r in con.sql(f"select group_name from '{d('security_groups')}'").fetchall()}
    return out, names


def slug(name):
    return re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')


def lenses(tasks, group_doms):
    """OPM-008: the same tasks indexed by security group and by business role, so the page can show any one of them
    as a lens (month and team come from the tasks themselves). Each lens entry lists its tasks, the teams they sit in,
    and the business process steps (L5) whose lane is that group."""
    groups, roles = {}, {}
    for t in tasks:
        for g in t['groups']:
            e = groups.setdefault(g['slug'], {'slug': g['slug'], 'name': g['name'], 'teams': [], 'tasks': [], 'steps': [],
                                              'typical_domains': sorted(group_doms.get(g['name'], ()))})
            e['tasks'].append(t['id'])
            e['teams'] = sorted(set(e['teams']) | {t['team']})
            e['steps'] += [{'bp_id': p['bp_id'], 'bp': p['name'], 'id': st['id'], 'name': st['name'], 'task': t['id']}
                           for p in t['processes'] for st in p['steps'] if st['lane'].lower() == g['name'].lower()]
        r = roles.setdefault(t['role_slug'], {'slug': t['role_slug'], 'name': t['role'], 'teams': [], 'tasks': [], 'groups': []})
        r['tasks'].append(t['id'])
        r['teams'] = sorted(set(r['teams']) | {t['team']})
        for g in t['groups']:
            if g['slug'] not in [x['slug'] for x in r['groups']]:
                r['groups'].append({'slug': g['slug'], 'name': g['name'], 'in_map': g['in_map']})
            elif g['in_map']:
                next(x for x in r['groups'] if x['slug'] == g['slug'])['in_map'] = True
    for e in groups.values():
        e['steps'] = list({(x['bp_id'], x['id']): x for x in e['steps']}.values())
    for kind, names in (('group', {g['name'] for t in tasks for g in t['groups']}), ('role', {t['role'] for t in tasks})):
        seen = {}
        for n in sorted(names):
            if seen.setdefault(slug(n), n) != n:
                sys.exit(f'opmodel/tasks.json: {kind}s {seen[slug(n)]!r} and {n!r} have the same page address {slug(n)!r}; rename one')
    return {'groups': sorted(groups.values(), key=lambda x: x['name']), 'roles': sorted(roles.values(), key=lambda x: x['name'])}


def personas(tasks, teams, cycles, sod_rules, catalogue):
    """OPM-009: named personas from opmodel/personas.json. A persona holds several security groups, often across teams,
    so its tasks are every task done through one of its groups. Two checks show where a persona would break a control:
    it holds a group of the team that approves one of its own tasks, or its teams carry both duties of a toxic pair."""
    cfg = json.load(open(os.path.join(ROOT, 'opmodel/personas.json'), encoding='utf-8'))
    duties = json.load(open(os.path.join(ROOT, 'opmodel/teams.json'), encoding='utf-8'))['sod_pairs']['duties']
    group_team = {g: tid for tid, t in teams.items() for g in t['groups']}
    errors, out, ids = [], [], set()
    for p in cfg['personas']:
        e = lambda msg: errors.append(f"persona {p.get('id')}: {msg}")
        if not p.get('id') or not p.get('name') or not p.get('about') or not p.get('groups'):
            e('needs id, name, about and at least one group')
            continue
        if p['id'] in ids:
            e('duplicate id')
        ids.add(p['id'])
        for g in p['groups']:
            if g not in catalogue:
                e(f'security group {g!r} is not in the map (data/security_groups.parquet)')
            elif g not in group_team:
                e(f'security group {g!r} belongs to no team in teams.json')
        held = set(p['groups'])
        pteams = sorted({group_team[g] for g in held if g in group_team})
        ts = [t for t in tasks if held & {g['name'] for g in t['groups']}]
        if not ts:
            e('none of its groups does a task on the calendar')
        tids = {t['id'] for t in ts}
        own_approval = [{'task': t['id'], 'approver': t['approver']} for t in ts
                        if t.get('approver') in teams and held & set(teams[t['approver']]['groups'])]
        toxic = [{'rule': r[0], 'label': r[3]} for r in sod_rules
                 if set(duties.get(r[1], [])) & set(pteams) and set(duties.get(r[2], [])) & set(pteams)]
        out.append({'id': p['id'], 'name': p['name'], 'about': p['about'],
                    'groups': [{'name': g, 'slug': slug(g), 'team': group_team.get(g, '')} for g in p['groups']],
                    'teams': pteams, 'tasks': [t['id'] for t in ts],
                    'cycles': [c['id'] for c in cycles if tids & set(c['tasks'])],
                    'roles': sorted({t['role_slug'] for t in ts}),
                    'conflicts': {'approves_own': own_approval, 'toxic_pairs': toxic}})
    if errors:
        sys.exit('opmodel/personas.json:\n  ' + '\n  '.join(errors))
    return out


def calendar(teams, bp_names, autonomy, sod_rules, links=None):
    """OPM-005: the role task calendar from opmodel/tasks.json, every link checked against the map, the backlog, the
    close checklist and the autonomy policy. Dates are not computed here: the page does it from the assumptions."""
    cfg = json.load(open(os.path.join(ROOT, 'opmodel/tasks.json'), encoding='utf-8'))
    A = cfg['assumptions']
    backlog = {}
    for f in sorted(os.listdir(os.path.join(ROOT, 'backlog/areas'))):
        for i in json.load(open(os.path.join(ROOT, 'backlog/areas', f), encoding='utf-8'))['items']:
            backlog.setdefault(i['id'], {'id': i['id'], 'title': i['title'], 'status': i.get('status', '')})
    sql = open(os.path.join(ROOT, 'blueprint/finance/schema.sql'), encoding='utf-8').read()
    block = sql.split('insert into fin_close_task_kind', 1)[1].split(';', 1)[0]
    close_kinds = dict(re.findall(r"\('([a-z_]+)', '([^']+)'", block))
    sod = {r[0]: r[3] for r in sod_rules}
    con = duckdb.connect()
    conflict = {r[0] for r in con.sql(f"select distinct bp_id from '{os.path.join(ROOT, 'data/sod_matrix.parquet')}' where conflict = 'yes'").fetchall()}
    for k, lo, hi in (('close_days', 1, 15), ('payroll_input_cutoff', 1, 15), ('payroll_pay_day', 1, 31)):
        if not lo <= A[k]['value'] <= hi:
            sys.exit(f'opmodel/tasks.json: assumption {k} must be {lo} to {hi}')
    doms = defaultdict(set)
    for b, ds in con.sql(f"select bp_id, domain_ids from '{os.path.join(ROOT, 'data/chain.parquet')}'").fetchall():
        doms[b].update(ds or [])
    bp_groups, catalogue = map_groups()
    dom_names = {r[0] for r in con.sql(f"select distinct domain from '{os.path.join(ROOT, 'data/domains.parquet')}'").fetchall()}
    group_doms = defaultdict(set)
    for g, ds in con.sql(f"select group_name, typical_domains from '{os.path.join(ROOT, 'data/security_groups.parquet')}'").fetchall():
        group_doms[g].update(x.strip() for x in (ds or '').split(';') if x.strip())
    pm = json.load(open(os.path.join(ROOT, 'data/process_model.json'), encoding='utf-8'))
    pm_bp = {b['id']: (b['l1'], b['l2']) for b in pm['bps']}
    pm_steps = {b['id']: b.get('steps', []) for b in pm['bps']}
    l1_ids = {x['id']: x['name'] for x in pm['l1']}
    l2_names = {x['id']: x['name'] for x in pm['l2']}
    errors, out, ids = [], [], set()
    for t in cfg['tasks']:
        e = lambda msg: errors.append(f"{t['id']}: {msg}")
        if t['id'] in ids:
            e('duplicate id')
        ids.add(t['id'])
        for k in ('team', 'approver'):
            if k in t and t[k] not in teams:
                e(f'unknown team {t[k]}')
        at = t['at']
        if at['anchor'] not in ANCHORS:
            e(f"unknown anchor {at['anchor']}")
        if 'key' in at and at['key'] not in A:
            e(f"unknown assumption {at['key']}")
        if at.get('day') and at['day'] not in DAYS:
            e(f"unknown day {at['day']}")
        if at['anchor'] in ('month_end', 'quarter_end', 'year_end') and 0 in (at['from'], at.get('to', at['from'])):
            e('month_end offsets start at -1 or +1')
        if t['mode'] not in MODES:
            e(f"unknown mode {t['mode']}")
        for b in t['bps']:
            if b not in bp_names:
                e(f'unknown business process {b}')
        tiers = {b: autonomy.get(b, 'no_policy') for b in t['bps']}
        if t['mode'] == 'automate' and any(v != 'rule_completed' for v in tiers.values()):
            e(f'automate needs every process rule completed in the autonomy policy: {tiers}')
        for i in t['blueprint']:
            if i not in backlog:
                e(f'unknown backlog item {i}')
        if t.get('close_check') and t['close_check'] not in close_kinds:
            e(f"unknown close task {t['close_check']}")
        if t.get('sod') and t['sod'] not in sod:
            e(f"unknown separation of duties rule {t['sod']}")
        if t.get('sod') and t['mode'] == 'automate':
            e('a task under a separation of duties rule cannot be automated')
        clash = sorted(b for b in t['bps'] if b in conflict)
        if t['mode'] == 'automate' and clash and not t.get('sod_note'):
            e(f'automate on a process one group can start and approve ({clash}) needs a sod_note saying who approves instead')
        if t['mode'] == 'automate' and not t['bps'] and not t['mode_why']:
            e('automate with no business process must say why nothing needs a decision')
        if not t.get('role'):
            e('needs a business role')
        own = set(teams[t['team']]['groups']) if t['team'] in teams else set()
        for k in ('manual', 'workday', 'controls', 'blueprint'):
            if not isinstance(t.get(k), list):
                e(f'needs a list {k} (empty is fine)')
        for b in t['bps']:
            if b not in pm_bp:
                e(f'business process {b} is not in data/process_model.json, so it has no page in the process map')
        for g in t.get('groups', []):
            if g not in catalogue:
                e(f'security group {g!r} is not in the map (data/security_groups.parquet)')
            if g not in own:
                e(f'security group {g!r} does not belong to team {t["team"]} in teams.json')
        if not t.get('groups'):
            e('needs at least one security group')
        if any(not isinstance(t.get(k), list) for k in ('manual', 'workday', 'controls', 'blueprint')):
            continue
        for w in t['workday']:
            if not isinstance(w, dict) or not w.get('name') or w.get('kind') not in WD_KINDS:
                e(f'Workday item {w!r} needs a name and a kind ({", ".join(WD_KINDS)})')
            elif 'domain' in w and not isinstance(w['domain'], str):
                e(f"Workday item {w['name']!r}: domain must be one domain name")
            elif w.get('domain') and w['domain'] not in dom_names:
                e(f"Workday item {w['name']!r}: security domain {w['domain']!r} is not in the map (data/domains.parquet)")
        if errors and errors[-1].startswith(f"{t['id']}: Workday item"):
            continue
        tg = set(t.get('groups', []))
        t = {**t, 'workday': [{**w, **({'group_has_domain': any(w['domain'] in group_doms[g] for g in tg)} if w.get('domain') else {})}
                              for w in t['workday']]}
        own_doms = [w['domain'] for w in t['workday'] if w.get('domain')]
        d = list(dict.fromkeys(own_doms)) + sorted(set().union(*[doms[b] for b in t['bps']]) - set(own_doms)) if t['bps'] else list(dict.fromkeys(own_doms))
        mapped = set().union(*[bp_groups[b] for b in t['bps']]) if t['bps'] else set()
        mine = {g.lower() for g in t.get('groups', [])}
        t = {**t, 'groups': [{'name': g, 'slug': slug(g), 'in_map': g.lower() in mapped} for g in t.get('groups', [])]}
        out.append({**t, 'processes': [{'bp_id': b, 'name': bp_names.get(b, b), 'autonomy': tiers[b], 'start_and_approve': b in conflict,
                                        **({'l1': pm_bp[b][0], 'l1_name': l1_ids.get(pm_bp[b][0], ''), 'l2': pm_bp[b][1], 'l2_name': l2_names.get(pm_bp[b][1], '')} if b in pm_bp else {}),
                                        'steps': [{'id': st['id'], 'name': st['name'], 'lane': st.get('lane', ''), 'kind': st.get('kind', ''), 'auto': bool(st.get('auto')),
                                                   'mine': st.get('lane', '').lower() in mine} for st in pm_steps.get(b, [])]} for b in t['bps']],
                    'consulted': sorted({tm for (b, tm, r) in (links or {}) if b in t['bps'] and r == 'consulted'} - {t['team'], t.get('approver')}),
                    'informed': sorted({tm for (b, tm, r) in (links or {}) if b in t['bps'] and r == 'informed'} - {t['team'], t.get('approver')}),
                    'domains': d[:8], 'domains_more': max(0, len(d) - 8),
                    'blueprint': [backlog[i] for i in t['blueprint'] if i in backlog],
                    **({'close_check': {'code': t['close_check'], 'title': close_kinds.get(t['close_check'], '')}} if t.get('close_check') else {}),
                    **({'sod': {'rule': t['sod'], 'label': sod.get(t['sod'], '')}} if t.get('sod') else {})})
    task_by = {t['id']: t for t in out}
    cycles, cids = [], set()
    for c in cfg.get('cycles', []):
        e = lambda msg: errors.append(f"cycle {c.get('id')}: {msg}")
        if c.get('id') in cids:
            e('duplicate id')
        cids.add(c.get('id'))
        if any(not c.get(k) for k in ('id', 'name', 'apqc', 'trigger', 'outcome', 'tasks')) or set(c.get('sipoc') or {}) != {'suppliers', 'inputs', 'outputs', 'customers'}:
            e('needs id, name, apqc, trigger, outcome, a non-empty task list and a sipoc with suppliers, inputs, outputs and customers')
            continue
        if len(set(c['tasks'])) != len(c['tasks']):
            e('a task appears twice')
        if c.get('value_chain') and c['value_chain'] not in l1_ids:
            e(f"unknown value chain {c['value_chain']}")
        missing = [i for i in c['tasks'] if i not in task_by]
        if missing:
            e(f'unknown tasks {missing}')
            continue
        ts = [task_by[i] for i in c['tasks']]
        lanes = list(dict.fromkeys(t['team'] for t in ts))
        cycles.append({**c, 'value_chain_name': l1_ids.get(c.get('value_chain'), ''), 'lanes': lanes,
                       'handoffs': sum(a['team'] != b['team'] for a, b in zip(ts, ts[1:])),
                       'workday_steps': sum(len(t['processes']) + len(t['workday']) for t in ts),
                       'manual_steps': sum(len(t['manual']) for t in ts),
                       'by_mode': {m: sum(t['mode'] == m for t in ts) for m in MODES}})
    for t in out:
        t['cycles'] = [c['id'] for c in cycles if t['id'] in c['tasks']]
        t['role_slug'] = slug(t.get('role') or '')
    if errors:
        sys.exit('opmodel/tasks.json:\n  ' + '\n  '.join(errors))
    by_team = defaultdict(Counter)
    for t in out:
        by_team[t['team']][t['mode']] += 1
    L = lenses(out, group_doms)
    L['personas'] = personas(out, teams, cycles, sod_rules, catalogue)
    return {'modes': cfg['modes'], 'assumptions': A, 'tasks': out, 'cycles': cycles, 'lenses': L,
            'summary': {'tasks': len(out), 'by_mode': {m: sum(t['mode'] == m for t in out) for m in MODES},
                        'by_team': {k: dict(v) for k, v in sorted(by_team.items())},
                        'workday_items': {k: sum(w['kind'] == k for t in out for w in t['workday']) for k in WD_KINDS},
                        'outside_bps': sum(not t['bps'] for t in out)},
            'note': 'A designed, role-level calendar: timings come from the assumptions, Workday links from the map. '
                    'Workday task and report names are the delivered names as generally known, not read from a tenant and not in the map\'s '
                    'catalogue; each one\'s security domain is checked against the catalogue.'}


def stable(m):
    """The model without the backlog titles and statuses copied onto calendar tasks: those change in other areas' PRs,
    and a stale copy only shows an older status, so --check does not fail on them."""
    for t in m.get('calendar', {}).get('tasks', []):
        t['blueprint'] = [b['id'] for b in t['blueprint']]
    return m


def main():
    text = json.dumps(build(), indent=1, ensure_ascii=False) + '\n'
    if '--check' in sys.argv:
        cur = open(OUT, encoding='utf-8').read() if os.path.exists(OUT) else ''
        if not cur or stable(json.loads(cur)) != stable(json.loads(text)):
            sys.exit('opmodel/operating_model.json is stale: run python3 opmodel/build.py')
        return
    open(OUT, 'w', encoding='utf-8').write(text)
    m = json.loads(text)
    print(f"{len(m['teams'])} teams, {m['basis']['processes']} processes, {m['basis']['links']} links, "
          f"{len(m['overlaps'])} team pairs, {len(m['sod']['same_team'])} same-team start and approve, unmapped {m['unmapped']}")


if __name__ == '__main__':
    main()
