"""Stage 2: resolve each spec field to a Workday source + a transform pipeline.

Order of evidence: analyst decision (decisions.yaml) > concept hint on the field > concept synonyms >
catalog text search (low confidence, flagged) > unmapped (flagged as a decision for the FDD).
"""
import re
from . import catalog

DATE_TOKENS = re.compile(r'YYYY|CCYY|YY|MM|DD')


def norm(s):
    return re.sub(r'[^a-z0-9]', '', str(s or '').lower())


def concept_index(concepts):
    idx = {}
    for cid, c in concepts.items():
        # index_name: false keeps a narrow concept from being matched by its id or label (only its synonyms or a hint)
        names = [] if c.get('index_name') is False else [cid.split('.')[-1], c.get('label', '')]
        for s in names + list(c.get('synonyms') or []):
            idx.setdefault(norm(s), cid)
    return idx


def auto_transform(f, source_kind, ref=False):
    """Derive the transform pipeline from the supplier's field definition alone."""
    t, ops = f.get('type', 'string'), []
    if t in ('string', 'enum') and source_kind == 'workday':
        ops.append({'op': 'trim'})
    if f.get('allowed') and t in ('enum', 'string', 'boolean'):
        values = {}
        for a in f['allowed']:
            code, meaning = str(a.get('code', '')), str(a.get('meaning', '') or a.get('code', ''))
            values.setdefault(meaning, code)
            values.setdefault(code, code)
        if t == 'boolean':
            values = {**values, 'true': f['allowed'][0]['code'], '1': f['allowed'][0]['code'],
                      'false': f['allowed'][-1]['code'], '0': f['allowed'][-1]['code']}
        ops.append({'op': 'map', 'values': values, 'else': str(f.get('default', ''))})
    elif t in ('date', 'datetime'):
        ops.append({'op': 'date', 'to': f.get('format') or 'YYYY-MM-DD'})
    elif t == 'decimal':
        fmt = str(f.get('format') or '')
        m = re.search(r'0\.(0+)', fmt) or re.search(r'(\d+) decimal', fmt)
        dec = (len(m.group(1)) if m.group(1).startswith('0') else int(m.group(1))) if m else 2
        ops.append({'op': 'number', 'decimals': dec})
    elif t == 'integer':
        ops.append({'op': 'number', 'decimals': 0})
    # Never truncate a coded field: cutting 'Fluid' to 'F' would recode it silently (INT-013). The allowed codes
    # already fit; anything else fails the spec check instead.
    if f.get('max_length') and t in ('string', 'enum') and not f.get('allowed'):
        ops.append({'op': 'truncate', 'len': int(f['max_length'])})
    if f.get('default') not in (None, '') and not f.get('allowed'):
        ops.append({'op': 'default', 'value': str(f['default'])})
    return ops


# Which worker FK to walk when several point at the same table: home/primary first, then current, then shortest.
FK_ORDER = ("column_name like '%home%' desc, column_name like 'primary%' desc, column_name like '%current%' desc, "
            "key='FK[]', column_name like '%candidate%' or column_name like '%prospect%', length(field)")


def path_domain(table, col_domains):
    """Fields reached through a worker FK are secured by that FK's domain (e.g. home address), not the target column's."""
    if table != 'worker':
        r = catalog.con().execute("select column_domains from columns where table_name='worker' and list_contains(ref_tables, ?) "
                                  f"order by {FK_ORDER} limit 1", [table]).fetchone()
        d = catalog.best_domain(r[0]) if r else None
        if d and d != 'Public Reporting Items':
            return d
    return catalog.best_domain(col_domains)


def worker_path(table):
    """Custom reports on Worker reach other objects through a worker FK; find it so the report designer knows the path."""
    if table == 'worker':
        return 'Worker'
    r = catalog.con().execute("select field from columns where table_name='worker' and list_contains(ref_tables, ?) "
                              f"order by {FK_ORDER} limit 1", [table]).fetchone()
    return f"Worker > {r[0]}" if r else f"(no direct path from Worker to {table}; needs a related business object or second data source)"


SELECTOR = re.compile(r'\{([a-z_]+)\}')
READ_KEYS = ('object', 'report', 'operation', 'op_id', 'ws_path', 'service_version', 'source_tag')


def fill_selectors(text, selectors, review):
    """INT-010: a concept's calculated field names the tenant's own codes (pay components, pay accumulations) by role,
    as {role}. decisions.yaml `selectors:` gives the codes; a role with none set stays visible and is flagged."""
    if selectors and not isinstance(selectors, dict):
        raise ValueError('decisions.yaml selectors must be a mapping of role: [codes]')

    def sub(m):
        v = (selectors or {}).get(m.group(1))
        if v in (None, '', []):
            msg = f"set decisions.yaml selectors.{m.group(1)}: the tenant's codes this calculated field adds up"
            if msg not in review:
                review.append(msg)
            return m.group(0)
        return ', '.join(map(str, v)) if isinstance(v, list) else str(v)
    return SELECTOR.sub(sub, text) if text else text


def workday_source(concept_id, concept, selectors=None, review=None):
    review = [] if review is None else review
    for s in concept.get('workday') or []:
        col = catalog.column(s['table'], s['column'])
        if col:
            cf = fill_selectors(s.get('calculated_field'), selectors, review)
            src = {
                'kind': 'workday', 'table': s['table'], 'column': s['column'],
                'raas_field': (cf.split(':')[0] if cf else None) or s.get('raas_field') or col['field'], 'ws_path': s.get('ws_path'),
                'reference': col['key'] in ('FK', 'FK[]') and not cf, 'ref_tables': list(col['ref_tables'] or []),
                'data_type': col['data_type'], 'domain': path_domain(s['table'], col['domains']),
                'confidence': s.get('confidence', 'medium'), 'path': worker_path(s['table']),
            }
            if cf:
                src['calculated_field'] = cf
                review.append('source is a calculated field from the concept library; build and confirm in tenant')
                if s.get('also_reads'):
                    src['also_reads'] = [dict(x) for x in s['also_reads']]
            return src
    # INT-010: concepts outside the core catalog (pay result lines, UK auto-enrolment, benefit election detail) name
    # the operation or report that returns them, the public definition they were read from, and their domain and class.
    for s in concept.get('read') or []:
        cf = fill_selectors(s.get('calculated_field'), selectors, review)
        src = {'kind': 'workday', 'raas_field': (cf.split(':')[0] if cf else None) or s.get('raas_field') or s['ws_path'].rsplit('/', 1)[-1],
               **{k: s[k] for k in READ_KEYS if s.get(k)}, 'domain': s.get('security_domain'), 'class': s.get('class'),
               'confidence': s.get('confidence', 'medium'), 'path': s.get('object'), 'reference': False}
        if cf:
            src['calculated_field'] = cf
        review.append(f"outside the core catalog: read from {s.get('operation') or s.get('report')}; build and confirm in tenant")
        return src
    return None


def resolve(spec, concepts, decisions=None):
    selectors = (decisions or {}).get('selectors') or {}
    decisions = (decisions or {}).get('fields', {}) if decisions else {}
    idx = concept_index(concepts)
    out = []
    for rec in spec['records']:
        for f in rec['fields']:
            fid, row = f['id'], {'record': rec['id'], 'field_id': f['id'], 'name': f['name'], 'seq': f.get('seq'),
                                 'type': f.get('type', 'string'), 'required': f.get('required', 'O'),
                                 'alias': f['id'], 'review': []}
            d = decisions.get(fid)
            cid = f.get('concept') if f.get('concept') in concepts else None
            match = 'hint' if cid else None
            if not cid:
                for key in (norm(f['name']), norm(fid)):
                    if key in idx:
                        cid, match = idx[key], 'synonym'
                        break
            # Values the supplier spec itself fixes (record type codes) or computes over the detail rows
            # (trailer counts and control totals, INT-004): never looked up in Workday.
            spec_src = ({'kind': 'aggregate', **f['aggregate'], 'confidence': 'high'} if f.get('aggregate') else
                        {'kind': 'constant', 'value': f['value'], 'confidence': 'high'} if 'value' in f else None)
            if spec_src:
                cid = None
            row['concept'] = cid or f.get('concept')
            if cid and concepts[cid].get('code_set_of'):
                row['code_set_of'] = concepts[cid]['code_set_of']
            src = None
            if spec_src:
                src, match = spec_src, 'spec'
            elif d and d.get('source'):   # an entry that only sets security or a transform keeps the resolved source
                match = 'decision'
                src = dict(d.get('source') or {})
                if src.get('kind') == 'workday' and not src.get('table'):
                    src.setdefault('raas_field', (src.get('calculated_field') or '').split(':')[0])
                    row['review'].append('source is a calculated field / custom object not in the core catalog; build and confirm in tenant')
                if src.get('kind') == 'workday' and src.get('table'):
                    col = catalog.column(src['table'], src['column'])
                    if col:
                        src.setdefault('raas_field', col['field'])
                        src.update(reference=col['key'] in ('FK', 'FK[]') and not src.get('calculated_field'),
                                   domain=path_domain(src['table'], col['domains']), data_type=col['data_type'], path=worker_path(src['table']))
                    else:
                        row['review'].append(f"decision source {src['table']}.{src['column']} not in catalog")
                src.setdefault('confidence', 'high')
            elif cid:
                src = workday_source(cid, concepts[cid], selectors, row['review'])
                if not src:
                    row['review'].append(f"concept {cid} has no Workday source in the core catalog "
                                         f"({concepts[cid].get('notes', '').strip()[:160]})")
            if not src and not d:
                hits = catalog.search_columns(f"{f['name']} {f.get('description', '')[:80]}")
                if hits and hits[0]['score'] >= 0.5:
                    h = hits[0]
                    src = workday_source('search', {'workday': [{'table': h['table'], 'column': h['column'], 'confidence': 'low'}]})
                    match = 'catalog_search'
                    row['review'].append(f"guessed from catalog text search ({h['field']}); confirm")
            if not src:
                src = {'kind': 'unmapped', 'confidence': 'none'}
                match = match or 'none'
                if row['required'] == 'M':
                    row['review'].append('MANDATORY field with no source: decision needed')
                else:
                    row['review'].append('no source: send blank or decide a source')
            if d and d.get('note'):
                row['note'] = d['note']
            row['match'] = match
            row['source'] = src
            if src.get('kind') == 'input':   # FIN-012: a key of the hand-off the run is given (fin_payment_run_file_input)
                row['alias'] = src.get('key') or fid
            if d and 'transform' in d:
                row['transform'] = d['transform']
            else:
                pre = (concepts.get(cid) or {}).get('transform') or [] if cid and src['kind'] == 'workday' else []
                row['transform'] = [] if src['kind'] in ('constant', 'blank', 'unmapped') else \
                    list(pre) + auto_transform(f, src['kind'], src.get('reference'))
            if any(o['op'] == 'map' for o in row['transform']) and src['kind'] == 'workday' and not (d and 'transform' in d):
                row['review'].append('value map proposed from supplier meanings; confirm against tenant reference values')
            out.append(row)
    return {'spec_id': spec['spec_id'], 'fields': out}


def summary(mapping):
    rows = mapping['fields']
    by = lambda k: {v: sum(1 for r in rows if (r['source'].get(k) if k in ('kind', 'confidence') else r.get(k)) == v)
                    for v in sorted({str(r['source'].get(k) if k in ('kind', 'confidence') else r.get(k)) for r in rows})}
    return {'fields': len(rows), 'by_kind': by('kind'), 'by_match': by('match'), 'by_confidence': by('confidence'),
            'needs_review': sum(1 for r in rows if r['review'])}
