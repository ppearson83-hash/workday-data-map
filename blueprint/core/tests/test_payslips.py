"""HR-010 slice 2 (migration 0078): payslips returned by the payroll provider, kept for each employee.

The world is test_payroll_export.py's: person 12 is the payroll administrator over everyone, 13 a payroll
administrator of one org, 7 an HR partner for everyone, 18 the manager of team 18 (people 42-48); here person 5 is a
privacy officer. March 2031 is locked first, then payslips are imported for it.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_payslips.py -q
"""
import base64, hashlib, json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import emp, pid, uid
from test_payroll_export import ADMIN, NARROW, AGENT, MONTH, Pay, stand_in

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
OWNER, OTHER, COLLEAGUE, MANAGER, HRP, PRIV, LEAVER = 44, 47, 45, 18, 7, 5, 46
TOKEN = 'Qzvpayslipname'           # planted in a file name
REFUSED = 'whose payroll you may export'


def pdf(text):
    return b'%PDF-1.4\n% an invented payslip for a test: ' + text.encode() + b'\n%%EOF\n'


def doc(number, text, name=None, media='application/pdf', raw=None):
    body = pdf(text) if raw is None else raw
    return {'employee_number': number, 'file_name': name or f'payslip-{number}.pdf', 'media_type': media,
            'content_base64': base64.b64encode(body).decode()}


class Slips(Pay):
    def number(self, n):
        return self.val(f"select worker_number from employment where id = '{emp(n)}'")

    def imp(self, docs, n=ADMIN, version=1, dry_run=None, agent=None, month=MONTH):
        flag = '' if dry_run is None else f", {str(dry_run).lower()}"
        return self.session(pid(n), f"select payslip_import('{self.co}', '{month}', {version}, '{json.dumps(docs)}'::jsonb{flag});",
                            agent=agent)

    def imported(self, docs, **kw):
        r = self.imp(docs, **kw)
        assert r.returncode == 0, r.stderr
        return json.loads(self.last(r))

    def slips(self):
        return int(self.val('select count(*) from payslip'))

    def sees(self, n, agent=None, where='true'):
        r = self.session(pid(n), f'select count(*) from payslip where {where};', agent=agent)
        assert r.returncode == 0, r.stderr
        return int(self.last(r))

    def reads(self, reader, subject):
        return int(self.val(f"""select count(*) from read_log where reader_person_id = '{pid(reader)}'
                                 and subject_person_id = '{pid(subject)}' and class = 'compensation'"""))


@pytest.fixture(scope='module')
def w(tmp_path_factory):
    name = f'core_hr010b_{uuid.uuid4().hex[:10]}'
    login = f'hr010b_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Slips(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, r.role, r.scope from assignment a join employment e on e.id = a.employment_id
          cross join (values ('{pid(HRP)}'::uuid, 'hr_partner', 'all'), ('{pid(8)}'::uuid, 'hr_partner', 'all'),
                             ('{pid(9)}'::uuid, 'hr_partner', 'all'), ('{pid(10)}'::uuid, 'hr_partner', 'all'),
                             ('{pid(ADMIN)}'::uuid, 'payroll_admin', 'all'), ('{pid(NARROW)}'::uuid, 'payroll_admin', 'org'),
                             ('{pid(PRIV)}'::uuid, 'privacy_officer', 'all')) r (person, role, scope)
          where e.person_id = r.person and upper_inf(a.recorded_during);
          -- What the provider requires of every employee (as test_payroll_export.py completes it).
          insert into person_statutory (person_id, date_of_birth, legal_sex, source)
          select p.id, date '1970-01-01' + (row_number() over (order by p.public_id))::int * 37,
                 case when row_number() over (order by p.public_id) % 2 = 0 then 'female' else 'male' end, 'hr'
          from person p on conflict (person_id) do nothing;
          insert into compensation (employment_id, component, amount, currency, frequency, valid_during, event_id)
          select e.id, 'base', 31000, 'GBP', 'annual', daterange(coalesce(e.hire_date, '2020-01-01'), null), (select min(id) from event_log)
          from employment e where e.worker_type = 'employee'
            and not exists (select 1 from compensation c where c.employment_id = e.id and c.component = 'base');""")
        w.co = w.val(f"""select org_unit_id from org_assignment where employment_id = '{emp(OWNER)}' and org_type = 'company'
                         and upper_inf(recorded_during) and valid_during @> current_date""")
        w.out = str(tmp_path_factory.mktemp('payslips'))
        plan = w.plan()
        assert not plan['blocked'], plan['reasons']
        r = w.lock(plan, stand_in(plan, w.out))
        assert r.returncode == 0, r.stderr
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


# ---------------------------------------------------------------------------------------------------------------
def test_the_table_has_forced_row_security_and_the_logged_read_shape(w):
    assert w.val("select relrowsecurity::text || relforcerowsecurity::text from pg_class where relname = 'payslip'") == 'truetrue'
    assert w.val("select class || ' ' || person_column from sensitivity_register where table_name = 'payslip'") == 'compensation person_id'
    # The production gate's read_log check (0061) takes the policy: one CASE, one WHEN, the logger once.
    assert w.val("select pass::text from core_gate_checks() where check_name = 'read_log'") == 'true', \
        w.val("select evidence from core_gate_checks() where check_name = 'read_log'")
    # core_app holds select and nothing else on it.
    assert w.val("""select string_agg(privilege_type, ',' order by privilege_type) from information_schema.role_table_grants
                     where table_name = 'payslip' and grantee = 'core_app'""") == 'SELECT'


@pytest.mark.parametrize('n,why', [(OWNER, 'an employee'), (MANAGER, 'a manager'), (HRP, 'an HR partner'),
                                   (NARROW, 'a payroll administrator of one org'), (PRIV, 'a privacy officer')])
def test_only_a_payroll_administrator_over_everyone_imports_or_withdraws(w, n, why):
    for dry in (True, False):
        r = w.imp([doc(w.number(OWNER), 'x')], n=n, dry_run=dry)
        assert r.returncode and REFUSED in r.stderr, (why, r.stderr)
    r = w.as_(n, "select payslip_withdraw(1, 'wrong_employee');")
    assert r.returncode and 'you may withdraw' in r.stderr, (why, r.stderr)
    for q in ("insert into payslip (person_id) values (null)", 'delete from payslip', "update payslip set file_name = 'x'",
              f"select * from payslip_version('{w.co}', '{MONTH}', 1)"):
        r = w.as_(n, q + ';')
        assert r.returncode and 'permission denied' in r.stderr, (why, q, r.stderr)
    assert w.slips() == 0


def test_an_import_previews_by_default_and_an_agent_only_previews(w):
    docs = [doc(w.number(OWNER), 'March 2031, forty-four'), doc(w.number(OTHER), 'March 2031, forty-seven')]
    events = w.val('select count(*) from event_log')
    for agent in (None, AGENT):
        p = w.imported(docs, agent=agent)
        assert p['dry_run'] and not p['applied'] and p['counts'] == {'new': 2, 'unchanged': 0, 'refused': 0}
        assert [d['status'] for d in p['documents']] == ['new', 'new'] and p['event_id'] is None
        assert w.number(OWNER) not in p['without_payslip'] and w.number(COLLEAGUE) in p['without_payslip']
        assert 'content' not in json.dumps(p) and '_person_id' not in json.dumps(p)
    r = w.imp(docs, dry_run=False, agent=AGENT)
    assert r.returncode and 'not by an agent' in r.stderr
    assert w.slips() == 0 and w.val('select count(*) from event_log') == events


def test_a_bad_document_refuses_the_whole_import(w):
    good = doc(w.number(OWNER), 'good')
    bad = [
        (doc('NO-SUCH-NUMBER', 'x'), 'sent no record'),
        (doc(w.number(OTHER), 'x', media='text/html'), 'application/pdf'),
        (doc(w.number(OTHER), 'x', raw=b'<html>not a payslip</html>'), 'not a PDF'),
        (doc(w.number(OTHER), 'x', name='../../etc/passwd'), 'no path'),
        ({**doc(w.number(OTHER), 'x'), 'content_base64': '***'}, 'not base64'),
        (doc(w.number(OWNER), 'again'), 'named twice'),
    ]
    for d, problem in bad:
        p = w.imported([good, d])
        assert p['counts']['refused'] == 1 and problem in p['documents'][1]['problem'], p
        r = w.imp([good, d], dry_run=False)
        assert r.returncode and 'nothing was imported' in r.stderr and problem in r.stderr, r.stderr
    assert w.slips() == 0
    # A version that was never locked, and a shape that is not a list of documents.
    r = w.imp([good], version=2)
    assert r.returncode and 'no locked payroll export version 2' in r.stderr
    r = w.imp([good], month='2031-04-15')
    assert r.returncode and 'no locked payroll export version' in r.stderr
    r = w.imp({'employee_number': 'x'})
    assert r.returncode and 'give 1 to 500 documents' in r.stderr


def test_the_import_is_applied_once_per_version_and_employee(w):
    docs = [doc(w.number(OWNER), 'March 2031, forty-four'), doc(w.number(OTHER), 'March 2031, forty-seven')]
    before = w.reads(ADMIN, OWNER)
    got = w.imported(docs, dry_run=False)
    assert got['applied'] and got['counts'] == {'new': 2, 'unchanged': 0, 'refused': 0} and got['event_id']
    assert w.slips() == 2
    assert w.val(f"""select p.person_id || ' ' || p.period || ' ' || p.bytes || ' ' || (p.imported_by = '{pid(ADMIN)}')::text
                            || ' ' || (p.content_sha256 = encode(sha256(p.content), 'hex'))::text
                     from payslip p where p.employment_id = '{emp(OWNER)}'""") \
        == f"{pid(OWNER)} [2031-03-01,2031-04-01) {len(pdf('March 2031, forty-four'))} true true"
    assert w.reads(ADMIN, OWNER) == before + 1          # handling someone's pay document is a logged access
    ev = json.loads(w.val(f"select to_jsonb(e) from event_log e where e.id = {got['event_id']}"))
    assert ev['event_type'] == 'payslip.imported' and ev['subject_id'] == w.co and ev['actor_person_id'] == pid(ADMIN)
    assert ev['payload']['imported'] == 2 and pid(OWNER) not in json.dumps(ev) and emp(OWNER) not in json.dumps(ev)
    # The same documents again: nothing is stored and nothing is recorded.
    events = w.val('select count(*) from event_log')
    again = w.imported(docs, dry_run=False)
    assert again['counts'] == {'new': 0, 'unchanged': 2, 'refused': 0} and again['event_id'] is None
    assert w.slips() == 2 and w.val('select count(*) from event_log') == events
    # Another document for the same version and employee is refused; the held one stands.
    r = w.imp([doc(w.number(OWNER), 'a different document')], dry_run=False)
    assert r.returncode and 'withdraw it first' in r.stderr
    assert w.slips() == 2


def test_a_payslip_is_visible_to_its_owner_and_payroll_only(w):
    mine = f"person_id = '{pid(OWNER)}'"
    # The owner reads their own, the document included, and nobody else's. Reading one's own is not logged (0053).
    log = w.val('select count(*) from read_log')
    assert w.sees(OWNER) == 1 and w.sees(OWNER, where=mine) == 1
    got = w.ok(OWNER, "select encode(content, 'hex') || ' ' || file_name from payslip;").split(' ')
    assert bytes.fromhex(got[0]) == pdf('March 2031, forty-four') and got[1] == f'payslip-{w.number(OWNER)}.pdf'
    assert w.val('select count(*) from read_log') == log
    # A payroll administrator over everyone reads them all, each person's logged.
    before = w.reads(ADMIN, OWNER), w.reads(ADMIN, OTHER)
    assert w.sees(ADMIN) == 2
    assert (w.reads(ADMIN, OWNER), w.reads(ADMIN, OTHER)) == (before[0] + 1, before[1] + 1)
    assert w.ok(OWNER, f"select count(*) from me_read_log() where class = 'compensation';") != '0'
    # Nobody else gets a row: the manager and the HR partner read pay but not payslips; a colleague, a payroll
    # administrator of one org and a privacy officer neither. Nothing is logged, since nothing was read.
    log = w.val('select count(*) from read_log')
    for n, why in ((MANAGER, 'manager'), (HRP, 'HR partner'), (COLLEAGUE, 'colleague'), (NARROW, 'narrow payroll'), (PRIV, 'privacy')):
        assert w.sees(n) == 0 and w.sees(n, where=mine) == 0, why
        assert w.ok(n, f"select count(*) from payslip where content is not null and employment_id = '{emp(OWNER)}';") == '0', why
    # The manager does read this person's pay elsewhere: the refusal above is the payslip rule, not a missing grant.
    assert int(w.ok(MANAGER, f"select count(*) from compensation where employment_id = '{emp(OWNER)}';")) > 0
    # No agent session gets a row, whoever it acts for.
    log = w.val('select count(*) from read_log')
    for n in (OWNER, ADMIN, MANAGER):
        assert w.sees(n, agent=AGENT) == 0 and w.sees(n, agent=AGENT, where=mine) == 0, n
    assert w.val('select count(*) from read_log') == log


def test_a_payslip_is_kept_as_written_until_it_is_withdrawn(w):
    slip = w.val(f"select id from payslip where employment_id = '{emp(OTHER)}'")
    for q in (f"update payslip set file_name = 'x.pdf' where id = {slip}", f'delete from payslip where id = {slip}', 'truncate payslip'):
        r = w.sql(q, check=False)                                   # the owner too
        assert r.returncode and 'kept as written' in r.stderr, q
    r = w.as_(ADMIN, f"select payslip_withdraw({slip}, 'sent to Oscar Example by mistake');")
    assert r.returncode and 'the reason is' in r.stderr
    r = w.session(pid(ADMIN), f"select payslip_withdraw({slip}, 'wrong_document');", agent=AGENT)
    assert r.returncode and 'not by an agent' in r.stderr
    assert w.slips() == 2
    out = json.loads(w.ok(ADMIN, f"select payslip_withdraw({slip}, 'wrong_document');"))
    assert w.slips() == 1 and w.sees(OTHER) == 0
    ev = json.loads(w.val(f"select to_jsonb(e) from event_log e where e.id = {out['event_id']}"))
    assert ev['event_type'] == 'payslip.withdrawn' and ev['payload']['reason'] == 'wrong_document'
    assert pid(OTHER) not in json.dumps(ev) and emp(OTHER) not in json.dumps(ev)
    # Now the right document goes in.
    got = w.imported([doc(w.number(OTHER), 'March 2031, forty-seven, corrected')], dry_run=False)
    assert got['counts']['new'] == 1 and w.sees(OTHER) == 1


def test_a_payslip_belongs_to_a_version_that_sent_the_employees_record(w):
    # A pay change in the period, then a second locked version: a delta holding only that employee.
    w.pay_change(OTHER, '2031-03-10', 52000)
    plan = w.plan()
    assert plan['export']['kind'] == 'delta' and plan['export']['version'] == 2 and plan['file']['lines'] == 1
    r = w.lock(plan, stand_in(plan, w.out))
    assert r.returncode == 0, r.stderr
    p = w.imported([doc(w.number(OWNER), 'x'), doc(w.number(OTHER), 'March 2031, corrected pay')], version=2)
    assert [d['status'] for d in p['documents']] == ['refused', 'new'] and 'sent no record' in p['documents'][0]['problem']
    assert p['without_payslip'] == []
    got = w.imported([doc(w.number(OTHER), 'March 2031, corrected pay')], version=2, dry_run=False)
    assert got['counts']['new'] == 1
    assert w.sees(OTHER) == 2 and w.sees(OWNER) == 1    # one per version for the corrected employee


def test_the_subject_export_and_my_data_carry_the_payslips(w):
    assert w.val('select count(*) from core_subject_export_gaps()') == '0', w.val("select string_agg(problem, '; ') from core_subject_export_gaps()")
    cols = w.val("select string_agg(col || ':' || role, ',' order by col) from core_subject_stores() where tbl = 'payslip'")
    assert cols == 'employment_id:about,imported_by:names,person_id:about'
    full = json.loads(w.val(f"select core_subject_export_build('{pid(OWNER)}')"))
    got = [s for s in full['stores'] if s['store'].endswith('.payslip') and s['column'] == 'person_id']
    assert got and len(got[0]['rows']) == 1 and got[0]['rows'][0]['file_name'] == f'payslip-{w.number(OWNER)}.pdf'
    # The export lists the document, it does not carry it: a bytea column comes as its length and SHA-256, so a
    # long record of payslips cannot outgrow the one jsonb document (bytea in jsonb is hex, twice the size).
    held = w.val(f"select encode(content, 'hex') from payslip where person_id = '{pid(OWNER)}'")
    body = bytes.fromhex(held)
    assert body.startswith(b'%PDF-') and len(held) > 40
    listed = {'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest()}
    row = got[0]['rows'][0]
    assert row['content'] == listed and row['bytes'] == listed['bytes'] and row['content_sha256'] == listed['sha256']
    mine = json.loads(w.ok(OWNER, 'select my_data();'))
    got = [s for s in mine['stores'] if s['store'].endswith('payslip') and s['column'] == 'person_id']
    assert got and len(got[0]['rows']) == 1 and got[0]['rows'][0]['content'] == listed
    # Not under either entry (person and employment), in any spelling of the bytes, in either document.
    for d in (full, mine):
        text = json.dumps(d)
        assert held not in text.lower() and held[:40] not in text.lower() and 'JVBER' not in text
        assert all(r['content'] == listed for s in d['stores'] if s['store'].endswith('payslip') and 'rows' in s for r in s['rows'])
    # The officer's logged export is built by the same reader.
    out = json.loads(w.ok(PRIV, f"select core_subject_export('{pid(OWNER)}');"))
    assert held[:40] not in json.dumps(out).lower()
    assert [r['content'] for s in out['stores'] if s['store'].endswith('.payslip') and s['column'] == 'person_id' for r in s['rows']] == [listed]
    # The reader keeps its pinned search path and stays closed to public after being replaced.
    assert w.val("""select (proconfig::text like '%search_path=%') || ' ' || has_function_privilege('public', oid, 'execute')
                    from pg_proc where proname = 'core_subject_store_rows'""") == 'true false'
    # Rows that only name a person (the importer) are someone else's logged record: my_data does not read them.
    assert {s['column'] for s in mine['withheld'] if s['store'].endswith('payslip')} == {'imported_by'}
    # The administrator who imported them is only named by those rows: a reference, never the document.
    admin = json.loads(w.val(f"select core_subject_export_build('{pid(ADMIN)}')"))
    named = [s for s in admin['stores'] if s['store'].endswith('.payslip') and s['column'] == 'imported_by']
    assert named and 'rows' not in named[0] and 'JVBER' not in json.dumps(named) and '\\\\x2550' not in json.dumps(named)


def test_erasure_counts_holds_and_then_deletes_the_payslips(w):
    def plan():
        return json.loads(w.ok(PRIV, f"select core_erase_plan('person', '{pid(LEAVER)}');"))
    w.imported([doc(w.number(LEAVER), 'final pay', name=f'{TOKEN}-final.pdf')], dry_run=False)
    p = plan()
    assert p['counts']['payslips'] == 1 and {'live_employment', 'payslip_retention'} <= {h['hold'] for h in p['holds']}
    # They left over seven years ago: the employment hold lifts, the payslip of a later period still holds.
    w.sql(f"""update employment set hire_date = current_date - interval '12 years', original_hire_date = current_date - interval '12 years'
               where id = '{emp(LEAVER)}';
              update employment set status = 'terminated', termination_date = current_date - interval '7 years 2 months'
               where id = '{emp(LEAVER)}';""")
    p = plan()
    assert [h['hold'] for h in p['holds']] == ['payslip_retention'], p['holds']
    assert 'retention.csv' in p['holds'][0]['why']
    r = w.as_(PRIV, f"select core_erase('person', '{pid(LEAVER)}', 'subject asked; retention has ended', '{p['token']}');")
    assert r.returncode and 'held' in r.stderr and w.slips() == 4
    # Move the payslip's period into the past (time cannot be moved, so the test moves the row, as the owner with the
    # keep-as-written trigger off): paid in the tax year that ended 5 April seven years ago.
    w.sql(f"""alter table payslip disable trigger payslip_kept;
              update payslip set period = daterange((payslip_tax_year_end(current_date) - interval '7 years 1 month')::date,
                                                    (payslip_tax_year_end(current_date) - interval '7 years')::date)
               where person_id = '{pid(LEAVER)}';
              alter table payslip enable trigger payslip_kept;""")
    p = plan()
    assert p['erasable'] and p['counts']['payslips'] == 1, p['holds']
    out = json.loads(w.ok(PRIV, f"select core_erase('person', '{pid(LEAVER)}', 'subject asked; retention has ended', '{p['token']}');"))
    assert out['counts']['payslips'] == 1
    assert w.val(f"select count(*) from payslip where person_id = '{pid(LEAVER)}'") == '0' and w.slips() == 3
    assert w.val(f"select count(*) from payslip p where p::text ilike '%{TOKEN}%'") == '0'
    assert w.val(f"select count(*) from event_log e where e::text ilike '%{TOKEN}%'") == '0'
    # Nothing more is kept about an erased person: their payslip cannot be imported again.
    r = w.imp([doc(w.number(LEAVER), 'final pay')], dry_run=False)
    assert r.returncode and 'was erased' in r.stderr


def test_the_tax_year_a_payslip_is_kept_from():
    db = f'core_hr010c_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {db}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', db)
        r = run('psql', '-X', '-q', '-A', '-t', '-d', db, '-c',
                "select payslip_tax_year_end('2031-03-31') || ' ' || payslip_tax_year_end('2031-04-05') || ' ' || payslip_tax_year_end('2031-04-06')")
        assert r.stdout.strip() == '2031-04-05 2031-04-05 2032-04-05'
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {db} with (force)', check=False)
