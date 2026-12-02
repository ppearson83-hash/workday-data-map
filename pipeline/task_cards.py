"""MAP-022: data/task_cards.json, one printable card per manager task, generated from the published map.

Input: the committed task file pipeline/manager_tasks.json (task -> bp_ids and the groups a manager holds) and
data/ (processes, process_tables, chain, security_groups, tables, process_model.json). Every line on a card comes from
those files and carries its source; no step or approver text is written by hand.

A card shows, per process:
  steps in order, each with who acts and, on approval and review steps, who approves. An approval step whose approver
    is not documented prints 'approver not documented' with the MAP-023 reason; an empty approver fails the build.
  the data the manager is asked for (business objects at the first step)
  'probably outside your access': security domains the process touches that none of the manager's groups typically holds

Deterministic (sorted keys, no timestamps).  Usage: python3 pipeline/task_cards.py data
"""
import hashlib, json, os, sys
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = sys.argv[1] if len(sys.argv) > 1 else 'data'
TASKS = os.path.join(ROOT, 'pipeline', 'manager_tasks.json')
INPUTS = ['processes.parquet', 'process_tables.parquet', 'process_steps.parquet', 'chain.parquet',
          'security_groups.parquet', 'tables.parquet', 'process_model.json']
WHY = {'no_documentation_source': 'no Workday documentation source names one',
       'tenant_only_not_published': "only a tenant's own configuration has one, and that is not published"}
BANNER = "Based on Workday as delivered and on inference, not on your company's configuration."
APPROVAL_KINDS = {'approval', 'review'}
MAX_LIST = 8


def clean(v):
    return '' if v is None or (isinstance(v, float) and v != v) else str(v).strip()


def split(s):
    return [x.strip() for x in clean(s).split(';') if x.strip()]


def mark(source):
    """Every value on a card says where it came from; only a tenant read is not inferred."""
    return {'source': source or 'inferred', 'inferred': source != 'tenant'}


def map_version():
    h = hashlib.sha256()
    for f in INPUTS:
        with open(os.path.join(out, f), 'rb') as fh:
            h.update(f.encode() + b'\0' + hashlib.sha256(fh.read()).digest())
    # Same date as data/manifest.json's export_date, read from its source so the cards never lag the manifest.
    src = json.load(open(os.path.join(ROOT, 'pipeline', 'source', 'SOURCES.json')))
    return f"sources of {max(v['export_date'] for v in src.values())}, data {h.hexdigest()[:12]}"


def build():
    rd = lambda n: pd.read_parquet(os.path.join(out, n))
    P = rd('processes.parquet').set_index('bp_id')
    PT, PS, CH, SG, TB = rd('process_tables.parquet'), rd('process_steps.parquet'), rd('chain.parquet'), rd('security_groups.parquet'), rd('tables.parquet')
    model = {b['id']: b for b in json.load(open(os.path.join(out, 'process_model.json')))['bps']}
    bo = dict(zip(TB.table_name, TB.business_object))
    tasks = json.load(open(TASKS))['tasks']
    cards = []
    for t in tasks:
        held, held_src = set(), set()
        for area, name in t['manager_groups']:
            g = SG[(SG.area == area) & (SG.group_name == name)]
            if g.empty:
                raise SystemExit(f"task_cards: {t['id']}: manager group {area}/{name} is not in security_groups.parquet")
            held |= {d for v in g.typical_domains for d in split(v)}
            held_src |= set(g.source)
        procs = []
        for bp in t['bp_ids']:
            if bp not in P.index or bp not in model:
                raise SystemExit(f"task_cards: {t['id']}: bp_id {bp} is not in processes.parquet / process_model.json")
            p, m = P.loc[bp], model[bp]
            hr_steps = PS[PS.bp_id == bp]
            step_src = hr_steps.source.iloc[0] if len(hr_steps) else (p.source if clean(p.steps) else 'inferred')
            # Lanes come from the KB's step group for HR and are read from the step text for PSA and Finance.
            lane_src = hr_steps.source.iloc[0] if len(hr_steps) else 'inferred'
            steps = []
            for i, s in enumerate(m['steps'], 1):
                lane = clean(s.get('lane'))
                step = {'n': i, 'name': clean(s['name']), 'kind': s.get('kind', ''), 'verb': clean(s.get('l5', {}).get('verb')),
                        **{'step_' + k: v for k, v in mark(step_src).items()}}
                step['actor'] = {'groups': [lane], **mark(lane_src)} if lane else {
                    'not_documented': 'actor not documented', 'reason': 'no_documentation_source', 'why': WHY['no_documentation_source']}
                if step['kind'] in APPROVAL_KINDS:
                    documented = split(p.approvers)
                    if clean(p.approvers_status) != 'known':
                        r = clean(p.approvers_reason) or 'no_documentation_source'
                        step['approver'] = {'not_documented': 'approver not documented', 'reason': r, 'why': WHY.get(r, r)}
                    elif lane and 'policy' not in lane.lower():
                        step['approver'] = {'groups': [lane], **mark(lane_src)}
                    elif documented:
                        # The step names no group, so fall back to the process's documented approving groups.
                        step['approver'] = {'groups': documented, **mark(clean(p.source))}
                    else:
                        # Approvers are marked known but the cell is empty: a data error, never a blank on a card (MAP-022).
                        raise SystemExit(f"task_cards: {t['id']}: {bp} step {i} has an empty approver (approvers_status is known)")
                steps.append(step)
            first = m['steps'][0]['l5'].get('tables', []) if m['steps'] else []
            src = PT[PT.bp_id == bp].set_index('table_name').source.to_dict()
            asked = sorted({(clean(bo.get(x)) or x, src.get(x, 'inferred')) for x in first})
            doms = sorted({d for v in CH[CH.bp_id == bp].domain_ids for d in (list(v) if v is not None else [])})
            # A held domain covers its sub-domains: 'Process: Requisition' covers 'Process: Requisition - View'.
            hidden = [d for d in doms if not any(d == h or d.startswith(h + ' - ') for h in held)]
            procs.append({
                'bp_id': bp, 'name': clean(p['name']), 'area': clean(p.area), **mark(clean(p.source)),
                'confidence': clean(p.confidence),
                'approvers': ({'groups': split(p.approvers), **mark(clean(p.source))} if clean(p.approvers_status) == 'known'
                              else {'not_documented': 'approver not documented', 'reason': clean(p.approvers_reason),
                                    'why': WHY.get(clean(p.approvers_reason), clean(p.approvers_reason))}),
                'steps': steps,
                'asked_for': [{'object': o, **mark(s)} for o, s in asked[:MAX_LIST]], 'asked_for_more': max(0, len(asked) - MAX_LIST),
                'not_visible': {'domains': hidden[:MAX_LIST], 'more': max(0, len(hidden) - MAX_LIST), 'of': len(doms),
                                'basis': 'catalog domains of the tables it touches, minus the typical domains of '
                                          + ', '.join(f'{a} {n}' for a, n in t['manager_groups']),
                                'inferred': True, 'groups_source': sorted(held_src)},
            })
        tenant_read = all(not pr['inferred'] for pr in procs)
        cards.append({'id': t['id'], 'title': t['title'], 'question': t['question'],
                      'manager_groups': [f'{a} {n}' for a, n in t['manager_groups']],
                      'banner': '' if tenant_read else BANNER, 'processes': procs})
    return {'version': map_version(), 'cards': cards}


ALLOWED_SOURCES = {'workday_docs', 'inferred', 'course manual'}


def check_sources(v, path='cards'):
    """SEC-003: cards are published, so a value read from a tenant export fails the build instead of publishing an access map."""
    if isinstance(v, dict):
        for k, x in v.items():
            vals = x if k == 'groups_source' else [x] if k in ('source', 'step_source') else None
            if vals is None:
                check_sources(x, f'{path}.{k}')
            elif set(vals) - ALLOWED_SOURCES:
                raise SystemExit(f'task_cards: {path}.{k} has source {sorted(set(vals) - ALLOWED_SOURCES)}; only map-derived sources may be published')
    elif isinstance(v, list):
        for i, x in enumerate(v):
            check_sources(x, f'{path}[{i}]')


if __name__ == '__main__':
    data = build()
    check_sources(data)
    with open(os.path.join(out, 'task_cards.json'), 'w') as f:
        json.dump(data, f, indent=1, sort_keys=True, ensure_ascii=False)
        f.write('\n')
    print(f"task_cards: {len(data['cards'])} cards, {sum(len(p['steps']) for c in data['cards'] for p in c['processes'])} steps ({data['version']})")
