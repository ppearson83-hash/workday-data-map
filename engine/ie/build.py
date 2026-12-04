"""Orchestrates every stage for one integration folder:
   <dir>/spec.yaml (+ optional decisions.yaml)  ->  <dir>/out/{mapping.yaml, FDD.md, TDD.md, build/, test/}
Nothing is deployed anywhere: the build is a set of artefacts a consultant configures (or an external job runs)."""
import json, os, re, yaml
from lxml import etree
from jinja2 import Environment, FileSystemLoader
from . import security as security_mod
from . import blueprint, catalog, money, disclosure, minimise, signoff as signoff_mod, specmodel, decisions as register_mod, mapver, pattern, resolve, runtime, testdata, transforms, validate, xslt

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def load(p, default=None):
    return yaml.safe_load(open(p)) if os.path.exists(p) else default


def report_name(spec):
    return 'INT_' + re.sub(r'[^A-Za-z0-9]+', '_', spec['spec_id']).strip('_').upper() + '_Outbound'


def report_definition(spec, mapping, name):
    wd = [r for r in mapping['fields'] if r['source']['kind'] == 'workday']
    tables = sorted({r['source']['table'] for r in wd if r['source'].get('table')})
    return {
        'report_name': name, 'report_type': 'Advanced', 'enable_as_web_service': True,
        'primary_business_object': 'Worker' if 'worker' in tables else tables[0] if tables else None,
        'data_source': (spec.get('context') or {}).get('data_source', 'All Active and Terminated Workers'),
        'population_rules (build as data source filter / report filter)': spec.get('population', {}).get('rules', []),
        'prompts': sorted({r['source']['name'] for r in mapping['fields'] if r['source']['kind'] == 'parameter'}),
        'columns': [{'xml_alias': r['alias'], 'field': r['source'].get('raas_field'),
                     'catalog': f"{r['source']['table']}.{r['source']['column']}" if r['source'].get('table') else '(not in core catalog)',
                     'path': r['source'].get('path'),
                     'reference_field': bool(r['source'].get('reference')),
                     'calculated_field': r['source'].get('calculated_field'),
                     'domain': r['source'].get('domain')} for r in wd],
        'raas_url (JSON)': f"https://{{host}}/ccx/service/customreport2/{{tenant}}/{{ISU}}/{name}?format=json",
        'raas_url (XML)': f"https://{{host}}/ccx/service/customreport2/{{tenant}}/{{ISU}}/{name}",
    }


def security(mapping):
    wd = [r for r in mapping['fields'] if r['source']['kind'] == 'workday']
    doms = {}
    for r in wd:
        d = r['source'].get('domain') or ('Custom object domain (define with the custom object)' if not r['source'].get('table') else 'UNKNOWN (no domain in catalog)')
        doms.setdefault(d, []).append(r['name'])
    tables = sorted({r['source']['table'] for r in wd if r['source'].get('table')})
    return {'issg_name': None, 'domains': [{'domain': d, 'permission': 'Get (View)', 'fields': f} for d, f in sorted(doms.items())],
            'apis': catalog.read_apis_for(tables), 'tables': tables}


def catalog_check(spec, concepts, decisions):
    """Every catalog column the spec relies on (concept hints and decision sources) must still exist in data/.
    concepts.yaml is verified against the map, so a missing column means the catalog renamed or dropped it (INT-012)."""
    dec = (decisions or {}).get('fields') or {}
    out = []
    for rec in spec['records']:
        for f in rec['fields']:
            srcs = []
            d = (dec.get(f['id']) or {}).get('source') or {}
            if d.get('kind') == 'workday' and d.get('table'):
                srcs.append(('decisions.yaml', d))
            elif f.get('concept') in concepts:
                srcs += [(f"concept {f['concept']}", s) for s in concepts[f['concept']].get('workday') or []]
                srcs += [(f"concept {f['concept']} (calculated field input)", x)
                         for s in concepts[f['concept']].get('workday') or [] for x in s.get('also_reads') or []]
            for via, s in srcs:
                if not catalog.column(s['table'], s['column']):
                    out.append({'field': f['name'], 'column': f"{s['table']}.{s['column']}", 'via': via,
                                'error': 'column not in data/columns.parquet (renamed or removed?)'})
    return out


class SpecNotReady(ValueError):
    """The spec fails the Interface Spec Model checks, or still has fields a drafting route marked unsure (INT-002)."""


class DecisionMissing(ValueError):
    """A coded field would recode values the supplier cannot carry without a recorded register decision (INT-013)."""


def resolved_mapping(spec, decisions, register=None, concepts=None, label='spec'):
    """The mapping exactly as the build writes it to out/mapping.yaml: resolved fields, the map pin, and each field's
    decision register id. Shared by build.run and the engine MCP tools (INT-007) so both return the same thing."""
    if concepts is None:
        concepts = load(os.path.join(ENGINE, 'knowledge', 'concepts.yaml'), {})
    mapping = {'map': mapver.pin(), **resolve.resolve(spec, concepts, decisions)}
    _, over = minimise.apply(mapping, decisions)     # INT-016: optional fields go blank unless a reason is named
    if over:
        raise DecisionMissing(f"{label}: build stopped, the mapping sends more than the supplier requires:\n- " + '\n- '.join(over))
    links, problems = register_mod.link(spec, mapping, register_mod.load(register))
    if problems:
        raise DecisionMissing(f"{label}: build stopped, decision register incomplete:\n- " + '\n- '.join(problems))
    for r in mapping['fields']:
        if (r['record'], r['field_id']) in links:
            r['decision'] = links[(r['record'], r['field_id'])]['id']
    return mapping, links


def annotate_security(mapping, sec):
    """SEC-023: each mapping field carries its sensitivity class (None when blank: nothing sent) and its Get domain."""
    by_field = {(f['record'], f['field_id']): f for f in sec['fields']}
    for r in mapping['fields']:
        f = by_field.get((r['record'], r['field_id']))
        r['class'] = f['class'] if f else None
        if f and f['domain']:
            r['security_domain'] = f['domain']


def run(folder, n_rows=6, register=None):
    spec = load(os.path.join(folder, 'spec.yaml'))
    probs = specmodel.validate(spec) + [f'{r}.{f} is marked unsure: {why}' for r, f, why in specmodel.unsure(spec)]
    if probs:
        raise SpecNotReady(f"{os.path.basename(os.path.normpath(folder))}: build stopped, spec not ready:\n- " + '\n- '.join(probs))
    if spec.get('direction') == 'inbound':
        from . import inbound   # INT-009: supplier -> Workday builds a load, not a report
        try:
            return inbound.run(folder, spec)
        except inbound.LoadRefused as e:
            raise SpecNotReady(f"{os.path.basename(os.path.normpath(folder))}: {e}")
    decisions = load(os.path.join(folder, 'decisions.yaml'), {})
    concepts = load(os.path.join(ENGINE, 'knowledge', 'concepts.yaml'), {})
    kb = load(os.path.join(ENGINE, 'knowledge', 'patterns.yaml'))
    out = os.path.join(folder, 'out')
    for d in ('build', 'test', 'blueprint', 'security'):
        os.makedirs(os.path.join(out, d), exist_ok=True)
    w = lambda rel, txt: open(os.path.join(out, rel), 'w', newline='').write(txt)

    mapping, links = resolved_mapping(spec, decisions, register, concepts, label=os.path.basename(os.path.normpath(folder)))
    pin = mapping['map']
    missing = catalog_check(spec, concepts, decisions)
    summ = resolve.summary(mapping)
    pat = pattern.choose(spec, kb)
    name = report_name(spec)
    try:
        sec = security_mod.design(spec, mapping, decisions, name)      # SEC-023: fails the build on a missing control
    except security_mod.SecurityIncomplete as e:
        raise SpecNotReady(f"{os.path.basename(os.path.normpath(folder))}: {e}")
    sec['apis'] = security(mapping)['apis']
    annotate_security(mapping, sec)
    signed = signoff_mod.load(folder)
    over = minimise.sensitive(mapping, signed or {})
    if over:
        raise DecisionMissing(f"{os.path.basename(os.path.normpath(folder))}: build stopped, sensitive optional fields need sign-off:\n- " + '\n- '.join(over))
    rdef = report_definition(spec, mapping, name)
    params = {k: v for k, v in ((decisions or {}).get('test_parameters') or {}).items()}

    w('mapping.yaml', yaml.safe_dump(mapping, sort_keys=False, allow_unicode=True, width=140))
    w('security/summary.json', json.dumps({k: v for k, v in sec.items() if k != 'apis'}, indent=2, ensure_ascii=False) + '\n')
    w('build/report_definition.yaml', yaml.safe_dump(rdef, sort_keys=False, allow_unicode=True, width=140))
    w('build/integration.yaml', yaml.safe_dump({
        'integration': name, 'spec': spec['spec_id'], 'pattern': pat['primary'], 'add_ons': pat['add_ons'],
        'source': {'raas_report': name, 'format': 'json'}, 'launch_parameters': rdef['prompts'],
        'output': {'format': spec['format'], 'file_name_pattern': spec.get('transport', {}).get('file_name_pattern')},
        'transport': spec.get('transport'), 'security': {'issg': sec['issg_name'], 'group': sec['group'].get('type'),
                                                         'domains': [d['domain'] for d in sec['domains']], 'summary': 'security/summary.json'},
        'runtime': 'python3 -m ie.run_integration <integration folder> <raas.json>  (or the XSLT inside Workday); refuses to run without a valid signoff.yaml (INT-015)',
    }, sort_keys=False, allow_unicode=True, width=140))
    # ---- second target (INT-018): the same mapping sourced from the blueprint schema
    bp_cov = blueprint.coverage(mapping)
    w('blueprint/coverage.json', json.dumps(bp_cov, indent=2, ensure_ascii=False))
    bp_sql = blueprint.extract_sql(mapping)
    if bp_sql:
        w('blueprint/extract.sql', bp_sql)
    xsl = xslt.compile_xslt(spec, mapping, name)
    if xsl:
        w('build/transform.xslt', xsl)

    # ---- tests: same synthetic extract through both build targets, then validate against the spec
    entries, refs = testdata.generate(mapping, n_rows, spec=spec)
    # INT-017: committed test output shows bank and government id values masked; the checks below use the real ones
    secret = money.sensitive_values(mapping, entries, params)
    wt = lambda rel, txt: w(rel, money.mask_text(txt, secret))
    wt('test/raas_sample.json', testdata.to_json(entries))
    xml = testdata.to_xml(entries, refs, name)
    wt('test/raas_sample.xml', xml)
    ext = {'csv': 'csv', 'fixed': 'txt', 'json': 'json', 'xml': 'xml'}[spec['format']['type']]
    rt = runtime.render(spec, mapping, entries, params)
    wt(f'test/output_runtime.{ext}', rt)
    test = {'map_version': pin['map_version'], 'rows': n_rows, 'runtime_vs_xslt': 'n/a (no XSLT for this format)',
            'catalog_check': missing, 'blueprint_coverage': bp_cov['summary']}
    if xsl:
        tr = etree.XSLT(etree.fromstring(xsl.encode()))
        res = tr(etree.fromstring(xml.encode()), **{f'p_{k}': etree.XSLT.strparam(str(v)) for k, v in params.items()})
        xo = bytes(res).decode('utf-8')
        wt(f'test/output_xslt.{ext}', xo)
        test['runtime_vs_xslt'] = 'identical' if xo == rt else 'DIFFERENT'
        if xo != rt:
            for i, (a_, b_) in enumerate(zip(rt.splitlines(), xo.splitlines())):
                if a_ != b_:
                    test['first_diff'] = {'line': i, 'runtime': money.mask_text(a_, secret), 'xslt': money.mask_text(b_, secret)}
                    break
    test['validation'] = validate.merge(validate.validate(spec, rt, minimise.must_be_blank(mapping)),
                                        validate.fixed_values(spec, mapping, entries, params))   # INT-011: cut or blank-as-zeros
    if (spec.get('context') or {}).get('staging'):   # INT-019: a blueprint table as the target; the extract is a staging run
        from . import target_table
        st = spec['context']['staging']
        classes = target_table.classify(spec, mapping, decisions)
        m, rejected = target_table.write_staging(spec, rt, os.path.join(out, 'staging'), run_id=f"engine-{spec['spec_id']}-test",
                                       as_of=str(params.get('as_of', '2026-12-01')), source='synthetic:engine/ie/testdata.py')
        e = m['schemas'][st['schema']]['tables'][st['table']]
        test['staging'] = {'manifest': 'staging/manifest.json', 'file': f"staging/{e['file']}", 'rows': e['rows'], 'sha256': e['sha256'],
                           'rows_left_out': rejected,
                           'columns': {c: sum(1 for x in classes if x['class'] == c) for c in target_table.CLASSES}}
        w('blueprint/target_columns.json', json.dumps({'table': f"{st['schema']}.{st['table']}", 'columns': classes,
                                                       'target_schema_mapping': target_table.compare(st['table'], classes)},
                                                      indent=2, ensure_ascii=False) + '\n')
    if spec.get('money'):   # INT-017: the synthetic run's record, tied to the extract; the evidence the finance owner signs
        rec = money.test_record(spec, mapping, entries, params, signoff_mod.mapping_sha256(mapping, spec))
        wt('test/run_record.json', json.dumps(rec, indent=2, sort_keys=True) + '\n')   # a period can name a bank account
        test['money'] = {'run_record': 'test/run_record.json', 'status': rec['status'], 'reasons': rec['reasons']}
    test['masked'] = {'classes': list(money.MASKED_CLASSES), 'values': len(secret)}
    test['signoff'] = signoff_mod.status(mapping, signed, spec, folder)        # INT-015: the test run itself is exempt and says so
    test['minimisation'] = minimise.report(mapping.get('minimised', []), test['validation'])
    test['decisions'] = register_mod.affected(mapping, links, entries)
    wt('test/test_report.json', json.dumps(test, indent=2, ensure_ascii=False))   # validation issues quote values

    # ---- documents
    disc = disclosure.record(spec, mapping, decisions, concepts)      # INT-014
    disclosure.write(out, disc)
    env = Environment(loader=FileSystemLoader(os.path.join(ENGINE, 'templates')), trim_blocks=True, lstrip_blocks=True)
    env.filters['ops'] = lambda ops: '; '.join(o['op'] + ('(' + ', '.join(f"{k}={v}" for k, v in o.items() if k not in ('op', 'values')) + ')' if len(o) > 1 and o['op'] != 'map' else '') + (f"({len(o['values'])} values)" if o['op'] == 'map' else '') for o in ops) or 'none'
    ctx = dict(disclosure_md=disclosure.disclosure_md(disc), spec=spec, mapping=mapping, summ=summ, pat=pat, sec=sec, rdef=rdef, test=test, name=name,
               decisions=decisions, pin=pin, register=sorted({d['id']: d for d in links.values()}.values(), key=lambda d: d['id']),
               register_fields={d['id']: [r['name'] for r in mapping['fields'] if r.get('decision') == d['id']] for d in links.values()}, has_xslt=bool(xsl), ext=ext,
               fields={(r['id'], f['id']): f for r in spec['records'] for f in r['fields']})
    wt('FDD.md', env.get_template('fdd.md.j2').render(**ctx))
    wt('TDD.md', env.get_template('tdd.md.j2').render(**ctx))
    return {'summary': summ, 'pattern': pat['primary'], 'add_ons': pat['add_ons'], 'test': {k: v for k, v in test.items() if k != 'validation'},
            'validation_issues': len(test['validation']['issues']), 'catalog_check': missing, 'map_version': pin['map_version'], 'out': out}
