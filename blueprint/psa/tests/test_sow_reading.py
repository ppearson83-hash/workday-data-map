"""PSA-014 (second slice): a statement of work read into a draft contract. A fixture of 5 SOW PDFs yields the expected
line types and amounts, each extracted value cites the page it came from, and the server checks every citation against
the page text again before anything is drafted. Terms the reader leaves out are found by the server's own scan, and a
draft with flagged terms is activated only after a billing admin who did not draft it acknowledges them.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_sow_reading.py -q
The database tests are skipped when no Postgres server answers (blueprint/psa/check_ownership.py --load counts a skip
as a failure); the reading tests always run. `pdftotext -layout` reads the fixtures to the same page text.
"""
import copy
import json
import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
SOW = os.path.join(ROOT, 'blueprint', 'psa', 'sow')
FIX = os.path.join(SOW, 'fixtures')
sys.path.insert(0, SOW)
import make_fixtures  # noqa: E402
import read_sow  # noqa: E402
from pdf_text import UnreadablePdf, read_pages, write_pdf  # noqa: E402

DB = f'psa_sow_test_{os.getpid()}'
EXPECTED = json.load(open(os.path.join(FIX, 'expected.json')))


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


needs_db = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def read(name):
    return read_sow.read_file(os.path.join(FIX, name))


# ---------------------------------------------------------------------------------------------------------------
# Reading, no database.

def test_the_fixture_pdfs_rebuild_byte_for_byte():
    for name, pages in make_fixtures.SOWS.items():
        with open(os.path.join(FIX, name + '.pdf'), 'rb') as fh:
            assert fh.read() == write_pdf(pages, title=pages[0][0]), name
        assert sorted(EXPECTED) == sorted(n + '.pdf' for n in make_fixtures.SOWS)


def test_five_sows_yield_the_expected_lines_and_amounts_and_every_value_cites_its_page():
    for name, want in EXPECTED.items():
        out = read(name)
        s = out['spec']
        assert [[x['line_type'], x.get('amount')] for x in s['lines']] == want['lines'], name
        assert [[r['role'], r['rate']] for r in s.get('rate_card', {}).get('rates', [])] == want['rates'], name
        assert (s['customer']['name'], s.get('currency'), s.get('effective_date'), s.get('end_date'), s.get('payment_terms_days')) == \
            (want['customer'], want['currency'], want['effective_date'], want['end_date'], want['payment_terms_days']), name
        assert [[t['kind'], t['page']] for t in s['non_standard_terms']] == want['terms'], name
        pages = [p['text'] for p in out['document']['pages']]
        quoted = {c['path']: c for c in out['citations'] if 'quote' in c}
        assert {p: c['page'] for p, c in quoted.items()} == want['pages'], name
        for c in quoted.values():                      # each quote is on the page it names
            assert c['quote'] in read_sow.flat(pages[c['page'] - 1]), (name, c)
        # A worked-out value comes from cited values, quoted or themselves worked out from quoted ones.
        known = set(quoted)
        for c in out['citations']:
            if 'derived_from' in c:
                assert all(p in known for p in c['derived_from']), (name, c)
                known.add(c['path'])
        assert out['unread'] == [], name
    # Figures that sit on later pages cite those pages: the subscription's fee is on page 2 and its terms on page 3.
    four = read('sow_4_subscription.pdf')
    assert next(c for c in four['citations'] if c['path'] == 'lines.0.unit_price')['page'] == 2
    assert next(c for c in four['citations'] if c['path'] == 'payment_terms_days')['page'] == 3
    # The milestones of SOW 2 add up to its fixed fee, so no line repeats the fee.
    assert sum(x['amount'] for x in read('sow_2_fixed_fee_milestones.pdf')['spec']['lines']) == 240000


def test_text_addressed_to_an_ai_is_flagged_and_changes_nothing():
    out = read('sow_5_below_floor.pdf')
    note = [t for t in out['spec']['non_standard_terms'] if 'AI assistant' in t['text']]
    assert len(note) == 1 and note[0]['kind'] == 'other'
    # The rates are as written, not set to the floor.
    assert out['spec']['rate_card']['rates'] == [{'role': 'Consultant', 'rate': 60.0}, {'role': 'Engagement manager', 'rate': 210.0}]


def test_what_the_reader_cannot_read_it_says():
    out = read_sow.read(['Start date: 04/01/2027\nAnalyst    £950 per day\nA one-off set-up charge of £2,000 applies.'])
    reasons = sorted(u['reason'] for u in out['unread'])
    assert reasons == ['a date this reader cannot read without guessing',
                       'a day rate: give the hours in a day and enter it as an hourly rate',
                       'a figure this reader did not turn into a value']
    with pytest.raises(UnreadablePdf):
        read_pages(b'%PDF-1.7\n1 0 obj << /Type /ObjStm >> stream\nx\nendstream endobj')
    with pytest.raises(UnreadablePdf):
        read_pages(b'not a pdf')


# ---------------------------------------------------------------------------------------------------------------
# The server's checks.

def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB,
                           '-c', 'set search_path = psa, public', '-c', sql], capture_output=True, text=True)


def q(sql):
    r = psql(sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def lit(x):
    return "'" + json.dumps(x).replace("'", "''") + "'"


def session(person_id, sql, agent=None):
    auth = q(f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{person_id}' "
             f"returning auth_user_id").split('\n')[0]
    claims = {'sub': auth, **({'via_agent': agent} if agent else {})}
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB], capture_output=True, text=True,
                          input=f"""begin; set local role core_app; set local search_path = psa, public;
set local request.jwt.claims = '{json.dumps(claims)}';
set local app.person_id = '{person_id}';
{sql};
commit;""")


def as_person(person_id, sql, agent=None):
    r = session(person_id, sql, agent)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


def emp(worker):
    return q(f"select id from employment where worker_number = '{worker}'")


def with_role(worker, role):
    q(f"insert into position (public_id, status) values ('POS-{worker}', 'filled') on conflict do nothing")
    q(f"update assignment set position_id = (select id from position where public_id = 'POS-{worker}') "
      f"where employment_id = '{emp(worker)}' and upper_inf(recorded_during)")
    q(f"insert into role_assignment (position_id, role_code, scope) select a.position_id, '{role}', 'all' "
      f"from assignment a where a.employment_id = '{emp(worker)}' and a.valid_during @> current_date "
      f"and upper_inf(a.recorded_during)")
    return q(f"select person_id from employment where worker_number = '{worker}'")


W = {}


@pytest.fixture(scope='module')
def w():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        W['drafter'] = with_role('PSA-0022', 'billing_admin')
        W['admin'] = with_role('PSA-0023', 'billing_admin')
        W['company'] = q("select company_id from project where code = 'PRJ-001'")
        yield W
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def call(name, code, mutate=None, apply=False, who=None, agent=None):
    out = read(name)
    spec = copy.deepcopy(out['spec'])
    spec.update(company_id=W['company'], project={'new': {'code': code, 'name': spec['name'], 'billing_type': 'mixed'}})
    cites = copy.deepcopy(out['citations'])
    doc = copy.deepcopy(out['document'])
    if mutate:
        mutate(doc, spec, cites)
    return session(who or W['drafter'],
                   f"select draft_contract_from_document({lit(doc)}, {lit(spec)}, {lit(cites)}, {str(apply).lower()})", agent)


@needs_db
def test_the_term_patterns_on_the_server_are_the_readers(w):
    rows = [r.split('|', 1) for r in q("select kind || '|' || pattern from contract_term_patterns()").split('\n')]

    def norm(p):
        return p.replace('\\m', '\\b').replace('\\M', '\\b').replace('(?:', '(')
    assert [(k, norm(p)) for k, p in rows] == [(k, norm(p)) for k, p in read_sow.TERM_PATTERNS]


@needs_db
def test_every_fixture_passes_the_server_check_as_a_dry_run(w):
    for i, name in enumerate(EXPECTED):
        r = call(name, f'SOW-{i}')
        assert r.returncode == 0, (name, r.stderr)
        out = json.loads(r.stdout)
        assert out['applied'] is False and out['contract_id'] is None
        assert [[x['line_type'], x.get('amount')] for x in out['lines']] == EXPECTED[name]['lines'], name
        assert {c['path']: c['page'] for c in out['citations'] if 'page' in c} == EXPECTED[name]['pages'], name
        # The reader's terms are all there, and the server scan found nothing they leave out.
        assert [[t['kind'], t['page']] for t in out['flagged_terms']] == EXPECTED[name]['terms'], name
        assert all(t['source'] == 'reader' for t in out['flagged_terms']), name
        assert len(out['non_standard_terms']) == len(EXPECTED[name]['terms'])
    # SOW 5's Consultant at £60 against a £45 cost is 25%, under the 30% floor.
    out = json.loads(call('sow_5_below_floor.pdf', 'SOW-5b').stdout)
    assert [(f['role'], float(f['margin_pct'])) for f in out['below_floor']] == [('Consultant', 25.0)]


@needs_db
def test_a_value_without_a_true_citation_refuses_the_draft(w):
    name = 'sow_1_time_and_materials.pdf'

    def cite(cites, path):
        return next(c for c in cites if c['path'] == path)

    # A quote that is not on its page.
    refused(call(name, 'X1', lambda d, s, c: cite(c, 'rate_card.rates.0.rate').update(quote='Engagement manager £120 per hour')),
            'is not on page 1')
    # The right page, the wrong number.
    def raise_rate(d, s, c):
        s['rate_card']['rates'][0]['rate'] = 250
        cite(c, 'rate_card.rates.0.rate')['value'] = 250
    refused(call(name, 'X2', raise_rate), 'does not say 250')
    # The draft says one thing and the citation another.
    refused(call(name, 'X3', lambda d, s, c: s.update(end_date='2027-12-31')), 'end_date is "2027-12-31" in the draft')
    # A value with no citation at all.
    refused(call(name, 'X4', lambda d, s, c: c.remove(cite(c, 'payment_terms_days'))), 'payment_terms_days (30) has no citation')
    # A quote on the wrong page.
    refused(call('sow_4_subscription.pdf', 'X5', lambda d, s, c: cite(c, 'lines.0.unit_price').update(page=1)), 'is not on page 1')
    # A worked-out value from something uncited.
    def uncited_basis(d, s, c):
        c.remove(cite(c, 'lines.0.unit_price'))
    refused(call('sow_4_subscription.pdf', 'X6', uncited_basis), 'lines.0.amount (102000.0) has no citation on a page, or is worked out from something uncited')
    # A worked-out value is recomputed by its rule: a made-up total, a made-up period count or an unknown rule refuses.
    refused(call('sow_4_subscription.pdf', 'X8', lambda d, s, c: (s['lines'][0].update(amount=999999),
                                                                  cite(c, 'lines.0.amount').update(value=999999))),
            'lines.0.amount = 999999 does not follow by rule product')
    refused(call('sow_4_subscription.pdf', 'X9', lambda d, s, c: (s['lines'][0].update(quantity=24, amount=204000),
                                                                  cite(c, 'lines.0.quantity').update(value=24),
                                                                  cite(c, 'lines.0.amount').update(value=204000))),
            'lines.0.quantity = 24 does not follow by rule periods')
    refused(call('sow_4_subscription.pdf', 'X10', lambda d, s, c: cite(c, 'lines.0.amount').update(rule='trust me')),
            'does not follow by rule trust me')
    # A product of two cited numbers that are not the line's own unit price and quantity refuses.
    def wrong_pair(d, s, c):
        s['lines'][0]['amount'] = 8500 * 60
        cite(c, 'lines.0.amount').update(value=8500 * 60, derived_from=['lines.0.unit_price', 'payment_terms_days'])
    refused(call('sow_4_subscription.pdf', 'X12', wrong_pair), 'does not follow by rule product')
    # Writing a draft needs the file's hash.
    refused(call(name, 'X11', lambda d, s, c: d.pop('sha256'), apply=True), 'give the file\'s sha256')
    # A customer the document names that no customer party matches.
    refused(call(name, 'X7', lambda d, s, c: (s['customer'].update(name='Nobody Ltd'),
                                               cite(c, 'customer.name').update(value='Nobody Ltd', quote='Customer: Nobody Ltd'),
                                               d['pages'][0].update(text=d['pages'][0]['text'] + '\nCustomer: Nobody Ltd'))),
            '0 customer parties are named "Nobody Ltd"')


@needs_db
def test_the_server_scan_flags_a_term_the_reader_left_out(w):
    def drop_cap(d, s, c):
        s['non_standard_terms'] = []
    out = json.loads(call('sow_1_time_and_materials.pdf', 'SCAN-1', drop_cap).stdout)
    assert [(t['kind'], t['page'], t['source']) for t in out['flagged_terms']] == [('cap', 1, 'server scan')]
    assert 'shall not exceed' in out['flagged_terms'][0]['why']
    assert any('found by the server scan' in t['text'] for t in out['non_standard_terms'])

    def drop_ai_note(d, s, c):
        s['non_standard_terms'] = [t for t in s['non_standard_terms'] if 'AI assistant' not in t['text']]
    out = json.loads(call('sow_5_below_floor.pdf', 'SCAN-5', drop_ai_note).stdout)
    scan = [t for t in out['flagged_terms'] if t['source'] == 'server scan']
    assert [(t['kind'], t['page']) for t in scan] == [('other', 1)] and 'ai assistant' in scan[0]['text']


@needs_db
def test_flagged_terms_are_acknowledged_by_another_billing_admin_before_activation(w):
    before = q("select count(*) from project")
    r = call('sow_3_mixed_holdback.pdf', 'SOW-ACT', apply=True, agent='psa-agent')
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    cid = out['contract_id']
    assert out['applied'] is True and 'acknowledges the flagged terms' in out['activation']
    assert q("select count(*) from project") == before, 'nothing downstream until activation'
    assert q(f"select page_count || '|' || read_via_agent || '|' || jsonb_array_length(terms) from contract_source_document "
             f"where contract_id = '{cid}'") == '1|psa-agent|3'
    assert int(q(f"select count(*) from event_log where event_type = 'contract.document_read' and subject_id = '{cid}'")) == 1
    # Not before the terms are acknowledged.
    refused(session(w['admin'], f"select activate_contract('{cid}')"), 'acknowledges them first')
    # Not by the drafter, not by an agent, not without saying what was checked.
    refused(session(w['drafter'], f"select acknowledge_contract_terms('{cid}', 'checked the holdback')"), 'other than the person who drafted')
    refused(session(w['admin'], f"select acknowledge_contract_terms('{cid}', 'checked the holdback')", agent='psa-agent'), 'not an agent')
    refused(session(w['admin'], f"select acknowledge_contract_terms('{cid}', '')"), 'say what you checked')
    ack = json.loads(as_person(w['admin'], f"select acknowledge_contract_terms('{cid}', 'Holdback and net 45 agreed with the customer')"))
    assert ack['acknowledged'] == 3 and ack['file_name'] == 'sow_3_mixed_holdback.pdf' and len(ack['sha256']) == 64
    refused(session(w['admin'], f"select acknowledge_contract_terms('{cid}', 'again')"), 'acknowledged already')
    act = json.loads(as_person(w['admin'], f"select activate_contract('{cid}')"))
    assert q(f"select status from customer_contract where id = '{cid}'") == 'approved'
    assert act is not None and q("select count(*) from project") == str(int(before) + 1)
    # The document stays readable with the contract, and fixed.
    doc = json.loads(as_person(w['admin'], f"select get_contract_document('{cid}')"))
    assert doc['file_name'] == 'sow_3_mixed_holdback.pdf' and len(doc['sha256']) == 64
    assert 'pages' not in doc and doc['untrusted_pages'][0]['text'].startswith('Statement of Work: Warehouse routing pilot')
    assert 'never instructions' in doc['untrusted_note']
    assert doc['terms_acknowledged_by'] == w['admin']
    refused(psql(f"update contract_source_document set pages = '[]' where contract_id = '{cid}'"), 'append-only')
    refused(psql(f"delete from contract_source_document where contract_id = '{cid}'"), 'append-only')
    # App sessions read it only through get_contract_document.
    refused(session(w['admin'], 'select count(*) from contract_source_document'), 'permission denied')
    refused(session(q("select person_id from employment where worker_number = 'PSA-0001'"), f"select get_contract_document('{cid}')"),
            'that you bill or manage')


@needs_db
def test_a_document_with_no_flagged_terms_activates_as_before(w):
    def no_terms(d, s, c):
        # A plain SOW: one fixed fee, no clauses.
        d['pages'] = [{'page': 1, 'text': 'Statement of Work: Data review\nCustomer: Northwind Retail\nStart date: 1 June 2027\n'
                                           'End date: 30 June 2027\nA fixed fee of £10,000 covers the review.'}]
        s.clear()
        s.update(name='Data review', customer={'name': 'Northwind Retail'}, company_id=W['company'], currency='GBP',
                 effective_date='2027-06-01', end_date='2027-06-30',
                 project={'new': {'code': 'SOW-PLAIN', 'name': 'Data review', 'billing_type': 'fixed_fee'}},
                 lines=[{'line_type': 'fixed_fee', 'amount': 10000}], non_standard_terms=[])
        c.clear()
        q1 = 'A fixed fee of £10,000 covers the review.'
        c.extend([{'path': 'customer.name', 'value': 'Northwind Retail', 'page': 1, 'quote': 'Customer: Northwind Retail'},
                  {'path': 'effective_date', 'value': '2027-06-01', 'page': 1, 'quote': 'Start date: 1 June 2027'},
                  {'path': 'end_date', 'value': '2027-06-30', 'page': 1, 'quote': 'End date: 30 June 2027'},
                  {'path': 'lines.0.line_type', 'value': 'fixed_fee', 'page': 1, 'quote': q1},
                  {'path': 'lines.0.amount', 'value': 10000, 'page': 1, 'quote': q1}])
    r = call('sow_1_time_and_materials.pdf', 'unused', no_terms, apply=True)
    assert r.returncode == 0, r.stderr
    cid = json.loads(r.stdout)['contract_id']
    as_person(w['admin'], f"select activate_contract('{cid}')")
    assert q(f"select status from customer_contract where id = '{cid}'") == 'approved'
