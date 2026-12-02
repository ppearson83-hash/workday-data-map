"""SEC-023: a least-privilege security design for each generated (outbound) integration, and a build that fails
when a control is missing.

  - Every field the integration sends carries one sensitivity class from the SEC-004 register
    (security/sensitivity/domain_classes.csv). A field with no domain, or a domain the crosswalk doesn't know, needs
    `security: {domain, class}` in decisions.yaml; a decision may raise a field's class, never lower it.
  - The domain set is the smallest Get-only set that covers the sent fields: a greedy set cover over each field's
    candidate domains (a Workday field is visible through any one of its domains), ties going to the domain that
    exposes fewer other columns. Each domain reports how many catalog columns it exposes (data/domains.parquet); above EXPOSURE_RATIO
    columns per mapped field it carries a warning.
  - decisions.yaml `security:` must name the group (constrained with a scope, or unconstrained with a reason), the
    transport's encryption and key owner, and every exception setting (such as ISU password expiry off) with a
    reason, a rotation rule and an owner. Owners are roles, never people.
  - Output: out/security/summary.json, read by the disclosure sign-off (INT-014/015) and minimisation (INT-016).
"""
import csv, os
from . import catalog, resolve

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
CROSSWALK = os.path.join(REPO, 'security', 'sensitivity', 'domain_classes.csv')
# Most sensitive last. When the crosswalk gives a domain two classes (HR and Finance knowledge bases), the higher wins.
CLASSES = ['public', 'internal', 'employment', 'contact', 'compensation', 'bank', 'gov_id', 'special_category']
RANK = {c: i for i, c in enumerate(CLASSES)}
EXPOSURE_RATIO = 10          # catalog columns a domain exposes per mapped field before the design warns
FILE_TRANSPORTS = {'sftp', 'email', 'portal_upload'}
FILE_ENCRYPTION = {'pgp', 'cms', 'age'}
API_TRANSPORTS = {'https_api'}   # payload encryption; sftp alone protects the channel, not the file at rest
EXCEPTION_KEYS = ('setting', 'reason', 'rotation', 'owner')
DATA_DOMAINS = ('Person Data:', 'Worker Data:', 'Public Reporting Items', 'Reports:')


class SecurityIncomplete(ValueError):
    """The integration's security design is missing a control. The message lists each one."""


def crosswalk():
    out = {}
    for r in csv.DictReader(open(CROSSWALK, encoding='utf-8')):
        c = r['sensitivity_class']
        if r['domain'] not in out or RANK[c] > RANK[out[r['domain']]]:
            out[r['domain']] = c
    return out


def exposure(domain):
    """Catalog columns a domain secures, from data/domains.parquet: its column-level grants plus every column of the
    tables it secures at table level."""
    return catalog.con().execute("""
        select count(*) from (
          select table_name, column_name from domains where domain = ? and level = 'column'
          union
          select c.table_name, c.column_name from columns c
            join domains d on d.table_name = c.table_name and d.domain = ? and d.level = 'table')""",
        [domain, domain]).fetchone()[0]


def catalog_domains(src):
    """Every domain the catalog lists for this column, plus the domain the resolver chose (path through a worker FK)."""
    c = catalog.column(src['table'], src['column']) if src.get('table') and src.get('column') else None
    return set((c or {}).get('domains') or []) | ({src['domain']} if src.get('domain') else set())


def role(v):
    """An owner or setting: a non-empty string."""
    return isinstance(v, str) and bool(v.strip())


def candidates(src):
    """Domains through which this field can be read. Fields reached through a worker FK use the FK's domain."""
    table, col = src.get('table'), src.get('column')
    if not table or not col:
        return [src['domain']] if src.get('domain') else []
    c = catalog.column(table, col)
    doms = [d for d in ((c or {}).get('domains') or []) if not catalog.NOISE.search(d)]
    if table != 'worker' or not doms:
        return [src['domain']] if src.get('domain') else doms
    # Data domains only, when the field has one: a set-up or functional-area domain (for example a payroll system or
    # time-off calculation domain) also secures the column but grants far more than an integration should hold.
    data = [d for d in doms if d.startswith(DATA_DOMAINS)]
    return data or doms


def cover(fields, xwalk):
    """Greedy smallest set of domains such that every field is readable through one of them."""
    todo = {f['key']: set(f['candidates']) for f in fields if f['candidates']}
    chosen, assign = [], {}
    cost = {}
    while todo:
        tally = {}
        for k, ds in todo.items():
            for d in ds:
                tally.setdefault(d, set()).add(k)
        for d in tally:
            if d not in cost:
                cost[d] = exposure(d)
        # Fewest domains first; among equals the least sensitive class, then the fewest exposed columns.
        best = min(tally, key=lambda d: (-len(tally[d]), RANK.get(xwalk.get(d), len(CLASSES)), cost[d], d))
        chosen.append(best)
        for k in tally[best]:
            assign[k] = best
            del todo[k]
    return chosen, assign, cost


def design(spec, mapping, decisions, name):
    """The security design and summary for one outbound integration. Raises SecurityIncomplete listing every gap."""
    xwalk = crosswalk()
    dfields = (decisions or {}).get('fields') or {}
    sec = (decisions or {}).get('security') or {}
    problems = []
    rows = []
    for r in mapping['fields']:
        kind = r['source']['kind']
        if kind == 'blank':
            continue                                  # nothing is sent
        override = (dfields.get(r['field_id']) or {}).get('security') or {}
        row = {'key': (r['record'], r['field_id']), 'record': r['record'], 'field_id': r['field_id'], 'name': r['name'], 'kind': kind}
        if kind == 'workday':
            dom = override.get('domain')
            if dom and r['source'].get('table') and dom not in catalog_domains(r['source']):
                problems.append(f"{r['name']}: decisions.yaml names domain {dom!r}, which does not secure "
                                f"{r['source']['table']}.{r['source'].get('column')} in the catalog")
                dom = None
            row['candidates'] = [dom] if dom else candidates(r['source'])
            if not row['candidates']:
                problems.append(f"{r['name']}: no security domain (give decisions.yaml fields.{r['field_id']}.security a domain and class)")
        else:
            row['candidates'] = []
            if kind == 'constant':
                row['class'] = 'public'
            elif kind == 'parameter':
                row['class'] = 'internal'
        # A concept outside the core catalog carries its own class (INT-010); a decision may still raise it.
        row['override_class'] = override.get('class')
        row['concept_class'] = r['source'].get('class') if kind == 'workday' else None
        rows.append(row)
        # A calculated field is limited by the security of every field it reads, so each extra column it reads needs
        # its own domain in the group, in addition to the one for its main column (review of #191).
        for extra in (r['source'].get('also_reads') or []) if kind == 'workday' else []:
            col = catalog.column(extra['table'], extra['column'])
            cand = candidates({'table': extra['table'], 'column': extra['column'],
                               'domain': resolve.path_domain(extra['table'], col['domains']) if col else None})
            label = f"{r['name']} (its calculated field also reads {extra['table']}.{extra['column']})"
            if not cand:
                problems.append(f"{label}: no security domain in the catalog")
            rows.append({'key': (r['record'], f"{r['field_id']}>{extra['table']}.{extra['column']}"), 'record': r['record'],
                         'field_id': r['field_id'], 'name': label, 'kind': 'workday', 'candidates': cand,
                         'override_class': None, 'concept_class': None, 'helper': True})
    chosen, assign, cost = cover([x for x in rows if x['candidates']], xwalk)
    for x in rows:
        if x['kind'] == 'workday' and x['key'] in assign:
            x['domain'] = assign[x['key']]
            x['class'] = xwalk.get(x['domain'])
    src_of_class = {}
    for x in rows:
        oc = x.pop('override_class')
        cc = x.pop('concept_class', None)
        # A concept outside the core catalog carries a class (INT-010). The higher of it and the crosswalk's applies,
        # and a decision is then checked against that: it may raise the class, never lower it.
        if cc in RANK and (not x.get('class') or RANK[cc] > RANK[x['class']]):
            x['class'] = cc
            src_of_class[x['key']] = 'concept library'
        if oc is not None:
            src_of_class[x['key']] = 'decisions.yaml'
            if x['kind'] == 'aggregate':
                x['class'] = oc if oc in RANK else None   # checked against what it sums below
                if oc not in RANK:
                    problems.append(f"{x['name']}: class {oc!r} is not one of {CLASSES}")
                continue
            if oc not in RANK:
                problems.append(f"{x['name']}: class {oc!r} is not one of {CLASSES}")
                continue
            if x.get('class') and RANK[oc] < RANK[x['class']]:
                problems.append(f"{x['name']}: decisions.yaml lowers the class from {x['class']} to {oc}; a decision may only raise it")
                continue
            x['class'] = oc
        if x['kind'] == 'workday' and x.get('domain') and not x.get('class'):
            problems.append(f"{x['name']}: domain {x['domain']!r} is not in the sensitivity crosswalk; "
                            + ("add it to security/sensitivity/domain_classes.csv" if x.get('helper') else "give it a class in decisions.yaml"))
    # A field is as sensitive as anything its calculated field reads (it may send that value).
    main = {x['key']: x for x in rows if not x.get('helper')}
    for x in rows:
        m = main.get((x['record'], x['field_id'])) if x.get('helper') else None
        if m and x.get('class') in RANK and (not m.get('class') or RANK[x['class']] > RANK[m['class']]):
            m['class'] = x['class']
    # Aggregates take the class of what they add up (after any raise on that field). A count is internal.
    recs = {rec['id']: rec for rec in spec['records']}
    for x in rows:
        if x['kind'] != 'aggregate':
            continue
        agg = next(f for f in recs[x['record']]['fields'] if f['id'] == x['field_id'])['aggregate']
        if agg['fn'] == 'count':
            base = 'internal'
        else:
            detail = next(r for r in spec['records'] if r.get('occurs', 'per_worker') != 'once')
            of = next((y for y in rows if y['record'] == detail['id'] and y['field_id'] == agg.get('of')), None)
            if of is None or not of.get('class'):
                problems.append(f"{x['name']}: sums {agg.get('of')!r}, which is not sent or has no class")
                continue
            base = of['class']
        if x.get('class') and RANK.get(x['class'], -1) > RANK[base]:
            continue                                   # raised by a decision
        x['class'] = base
    for x in rows:
        if not x.get('class') and x['kind'] not in ('workday', 'aggregate'):
            problems.append(f"{x['name']}: no sensitivity class")
    # ---- domains
    domains = []
    for d in chosen:
        fs = [x['name'] for x in rows if x.get('domain') == d and not x.get('helper')]
        inputs = [x['name'] for x in rows if x.get('domain') == d and x.get('helper')]
        in_catalog = cost[d] > 0
        exposed = cost[d] if in_catalog else None   # a custom or calculated-field domain: not in the catalog
        ratio = round(exposed / len(fs), 1) if fs and in_catalog else None
        dclass = max([c for c in [xwalk.get(d)] + [x['class'] for x in rows if x.get('domain') == d] if c in RANK],
                     key=lambda c: RANK[c], default=None)   # never below the class of a field it serves
        entry = {'domain': d, 'permission': 'Get', 'fields': fs, 'class': dclass, 'class_from': 'crosswalk' if d in xwalk else
                 ('concept library' if all(src_of_class.get(x['key']) == 'concept library' for x in rows if x.get('domain') == d)
                  else 'decisions.yaml'),
                 'exposes_columns': exposed, 'columns_per_mapped_field': ratio}
        if inputs:
            entry['calculated_field_inputs'] = inputs   # read by a calculated field, not sent as a field of their own
        if ratio is not None and ratio > EXPOSURE_RATIO:
            entry['warning'] = (f'{d} exposes {exposed} catalog columns for {len(fs)} mapped field(s), more than '
                                f'{EXPOSURE_RATIO} per field: check whether a narrower domain or a calculated field can serve them')
        domains.append(entry)
    # ---- group, transport, exceptions
    group = sec.get('group') if isinstance(sec.get('group'), dict) else {}
    if group.get('type') == 'constrained':
        if not role(group.get('scope')):
            problems.append('security.group is constrained but has no scope (the organisations or population it is limited to)')
    elif group.get('type') == 'unconstrained':
        if not role(group.get('reason')):
            problems.append('security.group is unconstrained without a reason: record why the population cannot be constrained')
    else:
        problems.append('security.group.type must be constrained (with scope) or unconstrained (with reason)')
    method = (spec.get('transport') or {}).get('method')
    tr = sec.get('transport') if isinstance(sec.get('transport'), dict) else {}
    if method not in FILE_TRANSPORTS | API_TRANSPORTS:
        problems.append(f"transport.method {method!r} is not one the security design knows ({sorted(FILE_TRANSPORTS | API_TRANSPORTS)}); "
                        "add its controls to ie/security.py before using it")
    elif method in FILE_TRANSPORTS:
        if tr.get('encryption') not in FILE_ENCRYPTION:
            problems.append(f"file transport {method} needs payload encryption: security.transport.encryption one of {sorted(FILE_ENCRYPTION)}")
        if not role(tr.get('key_owner')):
            problems.append(f'file transport {method} needs a named key owner (a role): security.transport.key_owner')
    elif method == 'https_api':
        if not role(tr.get('credential_owner')):
            problems.append('https_api transport needs a named credential owner (a role): security.transport.credential_owner')
    exceptions = sec.get('exceptions')
    if not isinstance(exceptions, list):
        problems.append('security.exceptions must be a list of exception settings (ISU password expiry and the like); '
                        'write [] and give security.no_exceptions_reason when there are none')
        exceptions = []
    elif not exceptions and not role(sec.get('no_exceptions_reason')):
        problems.append('security.exceptions is empty: give security.no_exceptions_reason (for example how the ISU password is rotated)')
    for i, e in enumerate(exceptions):
        if not isinstance(e, dict):
            problems.append(f'security.exceptions[{i}] must be a mapping with {", ".join(EXCEPTION_KEYS)}')
            continue
        missing = [k for k in EXCEPTION_KEYS if not role(e.get(k))]
        if missing:
            problems.append(f"security.exceptions[{i}] ({e.get('setting', '?')}) is missing {', '.join(missing)}")
    owners = sec.get('owners') if isinstance(sec.get('owners'), dict) else {}
    for r_ in ('integration_owner', 'data_owner'):
        if not role(owners.get(r_)):
            problems.append(f'security.owners.{r_} is required (a role, not a person)')
    if problems:
        raise SecurityIncomplete(f"{name}: build stopped, security design incomplete:\n- " + '\n- '.join(problems))
    classes = {}
    sent = [x for x in rows if not x.get('helper')]
    for x in sent:
        classes.setdefault(x['class'], []).append(x['name'])
    fields = [{'record': x['record'], 'field_id': x['field_id'], 'name': x['name'], 'source': x['kind'],
               'domain': x.get('domain'), 'class': x['class']} for x in sent]
    return {
        'integration': name, 'spec': spec['spec_id'], 'direction': spec.get('direction', 'outbound'),
        'recipient': (spec.get('supplier') or {}).get('name'),
        'issg_name': f'ISSG_{name}', 'group': group,
        'domains': domains, 'permission': 'Get only',
        'classes_sent': {c: sorted(set(v)) for c, v in sorted(classes.items(), key=lambda kv: RANK[kv[0]])},
        'highest_class': max(classes, key=lambda c: RANK[c]) if classes else None,
        'fields': fields,
        'transport': {'method': method, **tr}, 'exceptions': exceptions, 'owners': owners,
        'exposure_ratio_limit': EXPOSURE_RATIO,
        'warnings': [d['warning'] for d in domains if d.get('warning')],
        'crosswalk_source': 'security/sensitivity/domain_classes.csv (inferred from the knowledge bases, not verified live)',
    }
