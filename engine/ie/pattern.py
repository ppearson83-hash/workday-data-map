"""Stage 3: pick the cheapest Workday integration pattern that fits the spec.
The rules and their reasoning live in knowledge/patterns.yaml (prose, researched). This module holds the
executable twin of each rule, in the same order; `check()` fails loudly if the two lists drift apart.
Facts the spec can't express (licences, packaged connectors) come from the spec's optional `context:` block."""

def facts(spec):
    c = spec.get('context') or {}
    recs = spec['records']
    return dict(
        direction=spec.get('direction', 'outbound'), domain=spec.get('domain', 'other'),
        fmt=spec['format']['type'], mode=spec.get('mode', 'full'), transport=spec.get('transport', {}).get('method', 'sftp'),
        n_records=len(recs), per_period=any(r.get('occurs') == 'per_worker_per_period' for r in recs),
        supplier_connector=bool(c.get('supplier_connector')), external_payroll=bool(c.get('external_payroll_engine')),
        idp_connector=bool(c.get('idp_native_connector')), orchestrate=bool(c.get('orchestrate_licensed')),
        single_op=bool(c.get('single_target_operation')), population=c.get('population_object', 'workers'),
    )

RULES = [
    ('cloud_connect_benefits', lambda f: f['direction'] == 'outbound' and f['domain'] == 'benefits' and f['supplier_connector']),
    ('peci_payroll', lambda f: f['direction'] == 'outbound' and f['domain'] == 'payroll' and f['external_payroll']
        and (f['mode'] != 'full' or f['per_period'])),
    ('public_api_external_middleware', lambda f: f['direction'] == 'outbound' and f['domain'] == 'identity' and f['idp_connector']),
    ('eib_inbound', lambda f: f['direction'] == 'inbound' and f['n_records'] == 1 and f['single_op']
        and f['fmt'] in ('csv', 'xml') and f['transport'] in ('sftp', 'portal_upload', 'email')),
    ('public_api_external_middleware', lambda f: f['direction'] == 'inbound' and f['transport'] == 'https_api'),
    ('workday_studio', lambda f: f['direction'] == 'inbound'),
    ('workday_orchestrate', lambda f: f['direction'] == 'outbound' and f['transport'] == 'https_api' and f['orchestrate']),
    ('raas_external_pull', lambda f: f['direction'] == 'outbound' and f['transport'] == 'https_api'),
    ('core_connector_worker', lambda f: f['direction'] == 'outbound' and f['mode'] != 'full' and f['population'] == 'workers'),
    ('core_connector_other', lambda f: f['direction'] == 'outbound' and f['mode'] != 'full'),
    ('eib_outbound', lambda f: f['direction'] == 'outbound' and f['mode'] == 'full' and f['transport'] in ('sftp', 'email', 'portal_upload')),
    ('workday_studio', lambda f: True),
]


def check(kb):
    picks = [r['pick'] for r in kb['selection_rules']]
    assert picks == [p for p, _ in RULES], f'patterns.yaml rules {picks} != pattern.py rules'


def choose(spec, kb):
    check(kb)
    f = facts(spec)
    pats = {p['id']: p for p in kb['patterns']}
    for i, (pick, test) in enumerate(RULES):
        if test(f):
            rule = kb['selection_rules'][i]
            res = {'primary': pick, 'rule_no': i + 1, 'rule': rule['when'], 'why': rule['why'], 'facts': f,
                   'add_ons': [], 'alternatives': []}
            # Delivered connectors and EIBs emit Workday-shaped XML; any supplier layout needs an XSLT step.
            if pick in ('eib_outbound', 'core_connector_worker', 'core_connector_other', 'peci_payroll'):
                res['add_ons'].append('document_transformation')
            # Same mapping, external runtime: always offered as the portable alternative.
            if pick != 'raas_external_pull' and f['direction'] == 'outbound':
                res['alternatives'].append('raas_external_pull')
            if pick == 'eib_outbound':
                res['alternatives'].append('core_connector_worker')
            res['pattern'] = pats[pick]
            res['add_on_patterns'] = [pats[a] for a in res['add_ons']]
            res['alternative_patterns'] = [pats[a] for a in res['alternatives']]
            return res
