"""INT-010: concepts outside the core catalog (pay result lines, UK auto-enrolment, benefit election detail).

Each one names the operation or report that returns it and the public definition it was read from, and the PAPDIS
example resolves every Workday field from the concept library, with no source set by hand in decisions.yaml."""
import copy, os, sys
import yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import catalog, resolve, security

ENGINE = os.path.join(os.path.dirname(__file__), '..')
CONCEPTS = yaml.safe_load(open(os.path.join(ENGINE, 'knowledge', 'concepts.yaml')))
PAPDIS = os.path.join(ENGINE, 'examples', 'papdis')
TAGS = {'public_api_directory', 'workday_docs'}
PAY_RESULT_FIELDS = ('employer_contributions_amount', 'employee_contributions_amount',
                     'additional_voluntary_contributions_amount')


def load(name):
    return yaml.safe_load(open(os.path.join(PAPDIS, name)))


def papdis_mapping(decisions=None):
    return resolve.resolve(load('spec.yaml'), CONCEPTS, load('decisions.yaml') if decisions is None else decisions)


def test_every_read_source_names_where_it_comes_from():
    ops = {r[0] for r in catalog.con().execute('select name from apis').fetchall()}
    reads = [(cid, s) for cid, c in CONCEPTS.items() for s in c.get('read') or []]
    assert len(reads) >= 15
    for cid, s in reads:
        assert s.get('operation') or s.get('report'), f'{cid}: names neither an operation nor a report'
        assert s.get('source_tag') in TAGS, f'{cid}: source_tag {s.get("source_tag")!r}'
        assert s.get('service_version'), f'{cid}: no service_version for the definition it was read from'
        assert s.get('ws_path') and s.get('object'), cid
        assert s.get('security_domain') and s.get('class') in security.CLASSES, cid
        if s.get('op_id'):
            assert s['op_id'] in ops, f'{cid}: op_id {s["op_id"]} not in data/apis.parquet'


def test_each_gap_area_has_concepts():
    reads = {cid for cid, c in CONCEPTS.items() if c.get('read')}
    assert {'payroll.pay_result_line_amount', 'pension.employer_contribution_amount', 'pension.pensionable_earnings'} <= reads
    assert {'pension.assessment_category', 'pension.opt_out_date', 'pension.postponement_date'} <= reads
    assert {'benefits.election_status', 'benefits.insurance_coverage_amount'} <= reads


def test_papdis_resolves_without_a_hand_set_workday_source():
    dec = load('decisions.yaml')
    assert not [f for f, d in dec['fields'].items() if (d.get('source') or {}).get('kind') == 'workday'], \
        'decisions.yaml sets a Workday source by hand'
    rows = papdis_mapping()['fields']
    assert not [r['field_id'] for r in rows if r['source']['kind'] == 'unmapped']
    wd = [r for r in rows if r['source']['kind'] == 'workday']
    assert len(wd) >= 25
    assert all(r['match'] in ('hint', 'synonym') and r['concept'] in CONCEPTS for r in wd), \
        [(r['field_id'], r['match']) for r in wd if r['match'] not in ('hint', 'synonym')]


def test_papdis_contributions_come_from_pay_result_lines():
    rows = {r['field_id']: r for r in papdis_mapping()['fields']}
    for fid in PAY_RESULT_FIELDS:
        s = rows[fid]['source']
        assert s['path'] == 'Payroll Result Line' and s['operation'] == 'Payroll/Get_Payroll_Results', fid
        assert s['ws_path'].endswith('/Result_Line_Amount'), fid
        assert '{' not in s['calculated_field'], f'{fid}: selector not filled'
    assert 'PEN_ER' in rows['employer_contributions_amount']['source']['calculated_field']


def test_missing_selector_is_flagged_not_guessed():
    dec = copy.deepcopy(load('decisions.yaml'))
    dec['selectors'].pop('employer_pension')
    r = next(r for r in papdis_mapping(dec)['fields'] if r['field_id'] == 'employer_contributions_amount')
    assert '{employer_pension}' in r['source']['calculated_field']
    assert any('selectors.employer_pension' in m for m in r['review'])


def test_a_decision_cannot_lower_a_concept_class():
    spec, dec = load('spec.yaml'), copy.deepcopy(load('decisions.yaml'))
    dec['fields']['employer_contributions_amount'] = {'security': {'class': 'internal'}}
    mapping = resolve.resolve(spec, CONCEPTS, dec)
    try:
        security.design(spec, mapping, dec, 'PAPDIS')
    except security.SecurityIncomplete as e:
        assert 'lowers the class from compensation' in str(e)
    else:
        raise AssertionError('a decision lowered the class a concept gave')


def test_moving_concepts_keeps_old_names_resolving_where_they_did():
    """concept_index keeps the first concept per name, so file order matters (review of #191)."""
    idx = resolve.concept_index(CONCEPTS)
    pins = {'employer contribution': 'pension.employer_contribution_amount',
            'employee contribution': 'pension.employee_contribution_amount',
            'opt out': 'pension.opt_out_date', 'assessment': 'pension.assessment_category',
            'deferral end date': 'pension.postponement_date', 'contribution salary': 'pension.pensionable_earnings',
            'qualifying earnings': 'pension.qualifying_earnings'}
    assert {k: idx.get(resolve.norm(k)) for k in pins} == pins
    for generic in ('exit date', 'event date', 'event code', 'deduction code', 'earning amount', 'enrollment status'):
        assert resolve.norm(generic) not in idx, f'{generic!r} is too generic to match a pension or payroll concept'


def test_papdis_gender_reads_reporting_gender_under_the_gender_decision():
    r = next(r for r in papdis_mapping()['fields'] if r['field_id'] == 'gender')
    assert r['source']['column'] == 'reporting_gender' and 'else Gender' in r['source']['calculated_field']
    assert r['code_set_of'] == 'person.gender' and 'DEC-001' in r['note']


def test_calculated_field_inputs_get_their_own_domain():
    """A calculated field is limited by the security of everything it reads (review of #191): Reporting Gender falling
    back to Gender needs the Gender domain as well."""
    spec, dec = load('spec.yaml'), load('decisions.yaml')
    sec = security.design(spec, resolve.resolve(spec, CONCEPTS, dec), dec, 'PAPDIS')
    doms = {d['domain'] for d in sec['domains']}
    assert {'Person Data: Reporting Gender', 'Person Data: Gender'} <= doms
    assert not [f for f in sec['fields'] if '>' in f['field_id'] or 'also reads' in f['name']]
    for c in CONCEPTS.values():
        for s in c.get('workday') or []:
            for x in s.get('also_reads') or []:
                assert catalog.column(x['table'], x['column']), x
