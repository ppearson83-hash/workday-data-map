"""SEC-009: segregation of duties. The conflict matrix is fresh and covers every PSA, HR and Finance process in the
KB snapshot; the core refuses self-approval (also through delegation) and toxic role pairs without a logged,
time-limited override; the standing report lists the seeded conflicting holders, including an agent; and a new
toxic pair is a row, not a deployment.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest security/tests/test_sod.py -q
The database tests are skipped when no Postgres server answers.
"""
import csv
import io
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'security', 'sod'))
import build_matrix  # noqa: E402

DB = f'sod_test_{os.getpid()}'


def test_the_published_matrix_is_fresh():
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=build_matrix.FIELDS, lineterminator='\n')
    w.writeheader()
    w.writerows(build_matrix.build())
    with open(build_matrix.OUT) as f:
        assert f.read() == out.getvalue(), 'run python3 security/sod/build_matrix.py'


def test_the_matrix_covers_every_process_and_tags_every_fact():
    rows = build_matrix.build()
    from kb import snapshot
    want = set()
    for area, kb, rel in [('PSA', 'psa', 'security/bp_security.csv'), ('HR', 'hr', 'data/business_processes_hr.csv'),
                          ('Finance', 'finance', 'security/bp_security.csv')]:
        with open(snapshot.path(kb, rel), newline='') as f:
            want |= {(area, r['bp_id']) for r in csv.DictReader(f)}
    assert {(r['area'], r['bp_id']) for r in rows} == want
    tags = {'catalog', 'docs', 'tenant', 'inferred'}
    for r in rows:
        assert set(r['bp_source'].split(', ')) <= tags, r
        assert not r['initiating_groups'] or r['initiate_source'] in tags, r
        assert not r['approving_groups'] or r['approve_source'] in tags, r
        assert (r['conflict'] == 'yes') == bool(r['both_groups']), r
    # Known answers: Finance journals are started and approved by Accountant and Accounting Manager; a PSA customer
    # contract's starters do not approve it.
    by = {(r['area'], r['bp_id']): r for r in rows}
    assert by[('Finance', 'accounting_journal_event')]['both_groups'] == 'Accountant | Accounting Manager'
    assert 'CTL-BP-04b' in by[('Finance', 'accounting_journal_event')]['assessment_checks']
    assert by[('PSA', 'customer_contract_event')]['conflict'] == 'no'


def test_assessment_parameters_are_read_not_restated():
    with open(os.path.join(ROOT, 'security', 'sod', 'build_matrix.py')) as f:
        src = f.read()
    assert 'accounting_journal_event' not in src and 'max_initiators\']' in src and 'money_processes' in src


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True)


def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c', sql],
                          capture_output=True, text=True)


def q(sql):
    r = psql(sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def refused(sql, words):
    r = psql(sql)
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


uid = lambda label, n: f"md5('{label}:{n}')::uuid"


@pytest.fixture(scope='module')
def db():
    sh('dropdb', '--if-exists', DB)
    sh('createdb', DB)
    try:
        sh('bash', os.path.join(ROOT, 'blueprint', 'core', 'migrate.sh'), '-d', DB)
        sh('bash', os.path.join(ROOT, 'blueprint', 'core', 'seed.sh'), '-d', DB)
        for _ in range(2):  # rerunnable
            sh('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', os.path.join(ROOT, 'security', 'sod', 'seed.sql'))
        yield
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


db_test = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def task_for(initiator, assignee):
    """A process started by person `initiator` with one open approval step for person `assignee`."""
    inst = q(f"insert into bp_instance (bp_type, bp_version, initiator_person_id, input) "
             f"select bp_type, version, {uid('person', initiator)}, '{{}}' from bp_definition limit 1 returning id").split('\n')[0]
    return q(f"insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id) "
             f"values ('{inst}', 'approve', 'approval', {uid('person', assignee)}) returning id").split('\n')[0]


@db_test
def test_nobody_approves_what_they_started_even_as_a_delegate(db):
    t = task_for(10, 11)
    refused(f"update bp_task set status = 'approved', decided_by = {uid('person', 10)} where id = '{t}'", 'cannot approve it')
    # Person 10 acting as person 11's delegate.
    refused(f"update bp_task set status = 'approved', decided_by = {uid('person', 10)}, "
            f"on_behalf_of_person_id = {uid('person', 11)} where id = '{t}'", 'cannot approve it')
    # The approver acting for the initiator (the step was delegated back to the person who started it).
    t2 = task_for(12, 12)
    refused(f"update bp_task set status = 'approved', decided_by = {uid('person', 13)}, "
            f"on_behalf_of_person_id = {uid('person', 12)} where id = '{t2}'", 'cannot approve it')
    # Someone else approves; the initiator may still deny or withdraw.
    q(f"update bp_task set status = 'approved', decided_by = {uid('person', 11)} where id = '{t}'")
    t3 = task_for(14, 15)
    q(f"update bp_task set status = 'denied', decided_by = {uid('person', 14)} where id = '{t3}'")


def role(n, code, during='daterange(current_date, null)'):
    return f"insert into role_assignment (position_id, role_code, scope, valid_during) values ({uid('position', n)}, '{code}', 'all', {during})"


@db_test
def test_a_toxic_pair_is_refused_without_an_override_that_covers_it(db):
    q(role(20, 'hr_admin'))
    refused(role(20, 'payroll_admin'), 'needs a logged override')
    # Bank details + payroll, rate card + invoice, and roles + HR data are each refused.
    q(role(21, 'billing_admin'))
    refused(role(21, 'invoice_approver'), 'rate_card_and_invoice')
    q(role(22, 'security_admin'))
    refused(role(22, 'hr_partner'), 'roles_and_hr_data')
    # An override approved by someone else, for at most 90 days, allows a role that ends with it.
    refused(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
            f"('bank_and_payroll', {uid('person', 20)}, 'cover', {uid('person', 20)}, daterange(current_date, current_date + 10))", 'someone other than')
    refused(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
            f"('bank_and_payroll', {uid('person', 20)}, 'cover', {uid('person', 2)}, daterange(current_date, current_date + 120))", 'check')
    q(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
      f"('bank_and_payroll', {uid('person', 20)}, 'Payroll cover during leave', {uid('person', 2)}, daterange(current_date, current_date + 10))")
    refused(role(20, 'payroll_admin'), 'needs a logged override')  # open-ended: outlives the override
    q(role(20, 'payroll_admin', 'daterange(current_date, current_date + 10)'))
    assert q(f"select override_until from v_sod_conflict where person_id = {uid('person', 20)}") == q("select current_date + 10")


@db_test
def test_the_report_lists_seeded_holders_including_an_agent_and_drops_expired_overrides(db):
    rows = q("select holder_kind || ' ' || holder || ' ' || rule_code || ' ' || coalesce(override_until::text, 'none') "
             "from v_sod_conflict where holder in (select md5('person:' || n)::uuid::text from generate_series(201, 205) n) "
             "or holder_kind = 'agent' order by 1").split('\n')
    p = lambda n: q(f"select {uid('person', n)}")
    d = lambda k: q(f"select current_date + {k}")
    assert rows == sorted([f"agent payroll-export bank_and_payroll {d(13)}",
                           f"person {p(201)} rate_card_and_invoice {d(25)}",
                           f"person {p(203)} roles_and_time none"])
    # Person 205's override and the roles it allowed ended ten days ago: not listed.
    # An agent cannot be granted a toxic pair without an override either.
    q(f"insert into sod_agent_duty (agent, owner_person_id, duty_code) values ('invoice-bot', {uid('person', 204)}, 'create_rate_card')")
    refused(f"insert into sod_agent_duty (agent, owner_person_id, duty_code) values ('invoice-bot', {uid('person', 204)}, 'approve_invoice')",
            'agent invoice-bot')


@db_test
def test_a_new_toxic_pair_is_rows_not_a_deployment(db):
    q(role(30, 'billing_admin'))
    q(role(31, 'project_manager'))
    versions = q("select count(*) from core_schema_migration")
    q("insert into sod_duty values ('run_projects', 'Run projects')")
    q("insert into sod_role_duty values ('project_manager', 'run_projects')")
    q("insert into sod_rule (code, kind, duty_a, duty_b, description) values "
      "('rate_card_and_projects', 'toxic_pair', 'create_rate_card', 'run_projects', 'Price a contract and run its projects')")
    assert q("select count(*) from core_schema_migration") == versions
    refused(role(30, 'project_manager'), 'rate_card_and_projects')
    # Switching a rule off is a row change too.
    q("update sod_rule set active = false where code = 'rate_card_and_projects'")
    q(role(30, 'project_manager'))
    q("update sod_rule set active = true where code = 'rate_card_and_projects'")
    assert q(f"select rule_code from v_sod_conflict where person_id = {uid('person', 30)}") == 'rate_card_and_projects'


@db_test
def test_rules_and_the_report_are_deny_by_default(db):
    # (v_sod_conflict: test_the_security_admin_sees_the_report_and_nobody_else_does.)
    for t in ('sod_rule', 'sod_override', 'sod_agent_duty', 'sod_audit'):
        assert q(f"set role core_app; select count(*) from {t}") == '0', t


def session(n, sql):
    """Run sql as person n signed in through the app role (core_app with token claims), and commit."""
    auth = q(f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = {uid('person', n)} returning auth_user_id").split('\n')[0]
    return psql(f"""begin; set local role core_app; set local request.jwt.claims = '{{"sub": "{auth}"}}';
{sql};
commit;""")


# --- Review fixes (Security thread, PR #178) ----------------------------------------------------------------------

@db_test
def test_moving_a_person_into_a_position_with_roles_is_checked(db):
    # H1: position 42 is left vacant, then given both roles of a pair: nobody holds it, so both grants pass. The
    # person who moves in is checked.
    move = lambda n, pos: f"update assignment set position_id = {uid('position', pos)} " \
                          f"where employment_id = (select id from employment where person_id = {uid('person', n)})"
    q(move(42, 43))
    q(role(42, 'billing_admin'))
    q(role(42, 'invoice_approver'))
    refused(move(41, 42), 'rate_card_and_invoice')
    # An override does not help while the stay in the position is open-ended.
    q(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
      f"('rate_card_and_invoice', {uid('person', 41)}, 'Cover', {uid('person', 2)}, daterange(current_date, current_date + 5))")
    refused(move(41, 42), 'needs a logged override')


@db_test
def test_payroll_reads_bank_details_but_does_not_change_them(db):
    assert q("select access from role_class_grant where role_code = 'payroll_admin' and class = 'bank'") == 'read'
    assert q("select count(*) from sod_role_duty where role_code = 'payroll_admin' and duty_code = 'change_bank_details'") == '0'
    assert q("select count(*) from sod_role_duty where role_code = 'hr_admin' and duty_code = 'change_bank_details'") == '1'


@db_test
def test_an_override_is_approved_by_the_signed_in_person_never_the_beneficiary_and_every_change_is_audited(db):
    # H2: a security admin (person 50, given the role while the rule is off) cannot approve an override for themselves,
    # whatever approver they type, and every change they make to the rules is in the audit.
    q(role(50, 'security_admin'))
    r = session(50, f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
                    f"('bank_and_payroll', {uid('person', 50)}, 'self', {uid('person', 2)}, daterange(current_date, current_date + 5))")
    assert r.returncode != 0 and 'someone other than' in r.stderr, r.stderr
    r = session(50, f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
                    f"('bank_and_payroll', {uid('person', 51)}, 'cover', {uid('person', 2)}, daterange(current_date, current_date + 5))")
    assert r.returncode == 0, r.stderr
    assert q(f"select approved_by_person_id from sod_override where person_id = {uid('person', 51)}") == q(f"select {uid('person', 50)}")
    # Editing the override keeps its approver and may only shorten it.
    r = session(50, f"update sod_override set reason = 'cover, reworded', valid_during = daterange(current_date, current_date + 3) "
                    f"where person_id = {uid('person', 51)}")
    assert r.returncode == 0, r.stderr
    assert q(f"select approved_by_person_id from sod_override where person_id = {uid('person', 51)}") == q(f"select {uid('person', 50)}")
    q(f"update sod_override set approved_by_person_id = {uid('person', 2)}, reason = 'owner edit' where person_id = {uid('person', 51)}")
    assert q(f"select approved_by_person_id from sod_override where person_id = {uid('person', 51)}") == q(f"select {uid('person', 50)}")
    refused(f"update sod_override set valid_during = daterange(current_date, current_date + 30) where person_id = {uid('person', 51)}",
            'only be shortened')
    # Strengthening from the app is allowed and audited; weakening is not (switch off, delete a rule or a mapping).
    r = session(50, "insert into sod_rule (code, kind, duty_a, duty_b, description) values "
                    "('invoice_and_roles', 'toxic_pair', 'approve_invoice', 'assign_roles', 'Approve invoices and assign roles')")
    assert r.returncode == 0, r.stderr
    assert q(f"select count(*) from sod_audit where table_name = 'sod_rule' and op = 'INSERT' "
             f"and actor_person_id = {uid('person', 50)} and new_row ->> 'code' = 'invoice_and_roles'") == '1'
    for sql in ("update sod_rule set active = false where code = 'roles_and_hr_data'",
                "delete from sod_rule where code = 'invoice_and_roles'",
                "delete from sod_role_duty where role_code = 'hr_admin' and duty_code = 'hold_hr_data'",
                "update sod_role_duty set role_code = 'manager' where role_code = 'hr_partner'"):
        r = session(50, sql)
        assert r.returncode != 0 and 'reviewed migration' in r.stderr, (sql, r.stderr)
    refused("delete from sod_audit", 'append-only')
    refused("truncate sod_audit", 'append-only')


@db_test
def test_a_person_becoming_active_is_checked(db):
    # A position given both roles of a pair while its holder is pre-hire, then the holder starts.
    emp = q(f"select id from employment where person_id = {uid('person', 70)}")
    q(f"update employment set status = 'pre_hire' where id = '{emp}'")
    q(role(70, 'billing_admin'))
    q(role(70, 'invoice_approver'))
    refused(f"update employment set status = 'active' where id = '{emp}'", 'rate_card_and_invoice')


@db_test
def test_the_security_admin_sees_the_report_and_nobody_else_does(db):
    # H3: the report joins row-level secured people and positions; it reads as the owner, for security_admin only.
    q(role(52, 'security_admin'))
    r = session(52, "select count(*) from v_sod_conflict")
    assert r.returncode == 0 and int(r.stdout.split()[-1]) >= 3, r.stderr + r.stdout
    r = session(53, "select count(*) from v_sod_conflict")
    assert r.returncode == 0 and r.stdout.split()[-1] == '0', r.stderr + r.stdout


@db_test
def test_two_concurrent_grants_cannot_both_complete_a_pair(db):
    # M1: both grants target position 60; the second waits for the first and then sees it.
    import time
    a = subprocess.Popen(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c',
                          f"begin; {role(60, 'billing_admin')}; select pg_sleep(2); commit;"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(0.7)
    b = psql(role(60, 'invoice_approver'))
    a.wait(30)
    assert a.returncode == 0, a.stderr.read()
    assert b.returncode != 0 and 'rate_card_and_invoice' in b.stderr, b.stderr
    assert q(f"select count(*) from role_assignment where position_id = {uid('position', 60)}") == '1'


@db_test
def test_an_override_cannot_be_removed_while_the_roles_it_covers_remain(db):
    # M2: person 201's seeded roles run to the override's end; deleting or shortening it is refused.
    refused(f"delete from sod_override where id = {uid('sod_override', 1)}", 'removing or shortening')
    refused(f"update sod_override set valid_during = daterange(current_date - 5, current_date + 1) where id = {uid('sod_override', 1)}",
            'removing or shortening')
    refused(f"delete from sod_override where id = {uid('sod_override', 2)}", 'end the grant first')
    # Once the roles end, the override can go. (SEC-038: ending only one is not enough, because the other is still held
    # within the cooling-off window of it.)
    q(f"update role_assignment set valid_during = daterange(current_date - 5, current_date) where id = {uid('sod_role', 2)}")
    refused(f"delete from sod_override where id = {uid('sod_override', 1)}", 'removing or shortening')
    q(f"update role_assignment set valid_during = daterange(current_date - 5, current_date) where id = {uid('sod_role', 1)}")
    q(f"delete from sod_override where id = {uid('sod_override', 1)}")


@db_test
def test_an_agent_owner_never_owns_a_grant_covered_by_their_own_override(db):
    # Route (a): the override comes first, then the approver makes themselves owner of the agent's grant.
    q(f"insert into sod_override (rule_code, agent, reason, approved_by_person_id, valid_during) values "
      f"('rate_card_and_invoice', 'quote-bot', 'Pilot', {uid('person', 80)}, daterange(current_date, current_date + 5))")
    refused(f"insert into sod_agent_duty (agent, owner_person_id, duty_code, valid_during) values "
            f"('quote-bot', {uid('person', 80)}, 'create_rate_card', daterange(current_date, current_date + 5))", 'cannot own its grant')
    # Route (b): someone else owns the grant, then ownership moves to the approver.
    for duty in ('create_rate_card', 'approve_invoice'):
        q(f"insert into sod_agent_duty (agent, owner_person_id, duty_code, valid_during) values "
          f"('quote-bot', {uid('person', 81)}, '{duty}', daterange(current_date, current_date + 5))")
    refused(f"update sod_agent_duty set owner_person_id = {uid('person', 80)} where agent = 'quote-bot'", 'cannot own its grant')


@db_test
def test_other_weakening_routes_are_refused(db):
    # A rehire from terminated is checked like a start.
    emp = q(f"select id from employment where person_id = {uid('person', 71)}")
    q(f"update employment set status = 'terminated' where id = '{emp}'")
    q(role(71, 'billing_admin'))
    q(role(71, 'invoice_approver'))
    refused(f"update employment set status = 'active' where id = '{emp}'", 'rate_card_and_invoice')
    # An override cannot be pointed at another person, rule or agent.
    oid = q(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
            f"('bank_and_payroll', {uid('person', 72)}, 'cover', {uid('person', 2)}, daterange(current_date, current_date + 5)) returning id").split('\n')[0]
    for change in (f"person_id = {uid('person', 73)}", "rule_code = 'rate_card_and_invoice'"):
        refused(f"update sod_override set {change} where id = '{oid}'", 'only be shortened')
    # From the app: a rule's duties or kind cannot change, and a duty cannot be renamed or deleted.
    q(role(54, 'security_admin'))
    for sql in ("update sod_rule set duty_b = 'approve_time' where code = 'bank_and_payroll'",
                "update sod_rule set code = 'x' where code = 'bank_and_payroll'",
                "update sod_duty set code = 'x' where code = 'run_payroll'",
                "delete from sod_duty where code = 'approve_time'"):
        r = session(54, sql)
        assert r.returncode != 0 and 'reviewed migration' in r.stderr, (sql, r.stderr)


@db_test
def test_an_owner_cannot_approve_or_extend_into_their_own_exception(db):
    q(f"insert into sod_agent_duty (agent, owner_person_id, duty_code, valid_during) values "
      f"('fee-bot', {uid('person', 82)}, 'create_rate_card', daterange(current_date, current_date + 5))")
    # Approving after already owning a grant.
    refused(f"insert into sod_override (rule_code, agent, reason, approved_by_person_id, valid_during) values "
            f"('rate_card_and_invoice', 'fee-bot', 'Pilot', {uid('person', 82)}, daterange(current_date + 10, current_date + 15))",
            'someone other than')
    # Extending a grant into an override its owner approved (for a later window).
    q(f"insert into sod_override (rule_code, agent, reason, approved_by_person_id, valid_during) values "
      f"('rate_card_and_invoice', 'fee-bot-2', 'Pilot', {uid('person', 83)}, daterange(current_date + 10, current_date + 15))")
    q(f"insert into sod_agent_duty (agent, owner_person_id, duty_code, valid_during) values "
      f"('fee-bot-2', {uid('person', 83)}, 'create_rate_card', daterange(current_date, current_date + 5))")
    refused(f"update sod_agent_duty set valid_during = daterange(current_date, current_date + 12) where agent = 'fee-bot-2'",
            'cannot own its grant')


@db_test
def test_a_concurrent_override_and_grant_by_the_same_person_cannot_both_pass(db):
    import time
    a = subprocess.Popen(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c',
                          f"begin; insert into sod_override (rule_code, agent, reason, approved_by_person_id, valid_during) values "
                          f"('rate_card_and_invoice', 'race-bot', 'Pilot', {uid('person', 84)}, daterange(current_date, current_date + 5)); "
                          f"select pg_sleep(2); commit;"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(0.7)
    b = psql(f"insert into sod_agent_duty (agent, owner_person_id, duty_code, valid_during) values "
             f"('race-bot', {uid('person', 84)}, 'create_rate_card', daterange(current_date, current_date + 5))")
    a.wait(30)
    assert a.returncode == 0, a.stderr.read()
    assert b.returncode != 0 and 'cannot own its grant' in b.stderr, b.stderr


# --- SEC-038: toxic roles on different days, and changing the roles of your own position ----------------------------

@db_test
def test_toxic_roles_held_on_different_days_count_as_both(db):
    # Admin, then a finance role the next day, then admin again: never both on one day, still refused.
    q(role(90, 'billing_admin', 'daterange(current_date, current_date + 10)'))
    refused(role(90, 'invoice_approver', 'daterange(current_date + 10, current_date + 20)'), 'within 30 days')
    q(role(91, 'invoice_approver', 'daterange(current_date + 10, current_date + 20)'))
    refused(role(91, 'billing_admin', 'daterange(current_date + 20, null)'), 'rate_card_and_invoice')
    # Further apart than the window is a real move, and passes.
    q(role(92, 'billing_admin', 'daterange(current_date, current_date + 10)'))
    q(role(92, 'invoice_approver', 'daterange(current_date + 41, null)'))
    # An override that covers the whole stretch allows it.
    q(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
      f"('rate_card_and_invoice', {uid('person', 93)}, 'Handover', {uid('person', 2)}, daterange(current_date, current_date + 20))")
    q(role(93, 'billing_admin', 'daterange(current_date, current_date + 10)'))
    q(role(93, 'invoice_approver', 'daterange(current_date + 10, current_date + 20)'))
    # Cover during leave still needs the override only for the days of overlap (the earlier test's case).
    assert q("select sod_conflict_days('{[2026-01-01,)}', '{[2026-01-01,2026-01-11)}', '{[2026-01-01,2026-01-11)}', 30)") == '{}'



@db_test
def test_nobody_changes_the_roles_of_a_position_they_hold(db):
    q(role(94, 'security_admin'))
    q(role(95, 'security_admin'))
    # Person 94 schedules a finance role on their own position: refused, now or for later dates, and so is removing
    # or editing a role there.
    for sql in (role(94, 'invoice_approver', 'daterange(current_date + 40, null)'),
                f"update role_assignment set valid_during = daterange(current_date, current_date + 5) "
                f"where position_id = {uid('position', 94)}",
                f"delete from role_assignment where position_id = {uid('position', 94)}"):
        r = session(94, sql)
        assert r.returncode != 0 and 'cannot change its role assignments' in r.stderr, (sql, r.stderr)
    # Another security admin may change someone else's position.
    r = session(95, role(96, 'invoice_approver'))
    assert r.returncode == 0, r.stderr


@db_test
def test_explain_access_gives_the_reason_for_a_refused_role(db):
    q(role(99, 'security_admin'))
    q(role(100, 'billing_admin', 'daterange(current_date, current_date + 10)'))
    ask = lambda n, pos, code, during: json.loads(session(n, f"select explain_access({uid('position', pos)}, '{code}', {during})").stdout.strip().split('\n')[-1])
    later = 'daterange(current_date + 10, current_date + 20)'
    e = ask(99, 100, 'invoice_approver', later)
    assert e['allowed'] is False and e['reason'] == 'toxic pair' and e['rule'] == 'rate_card_and_invoice' \
        and e['cooling_off_days'] == 30, e
    e = ask(99, 99, 'invoice_approver', later)
    assert e['allowed'] is False and e['reason'] == 'own position', e
    e = ask(99, 100, 'manager', later)
    assert e['allowed'] is True, e
    # Someone who is not a security admin learns nothing about the holder.
    e = ask(101, 100, 'invoice_approver', later)
    assert e == {'position': q(f"select {uid('position', 100)}"), 'role': 'invoice_approver', 'allowed': False,
                 'reason': 'not security_admin'}, e


@db_test
def test_a_cooling_off_window_can_be_raised_but_not_lowered_from_the_app(db):
    q(role(102, 'security_admin'))
    r = session(102, "update sod_rule set cooling_off_days = 60 where code = 'bank_and_payroll'")
    assert r.returncode == 0, r.stderr
    r = session(102, "update sod_rule set cooling_off_days = 0 where code = 'bank_and_payroll'")
    assert r.returncode != 0 and 'reviewed migration' in r.stderr, r.stderr


# --- SEC-038 review fixes (PR #285) -------------------------------------------------------------------------------

@db_test
def test_one_day_of_override_does_not_waive_the_window(db):
    # M1: a one-day override on the day the two roles meet leaves the rest of each side uncovered.
    q(role(110, 'billing_admin', 'daterange(current_date, current_date + 10)'))
    q(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
      f"('rate_card_and_invoice', {uid('person', 110)}, 'Handover day', {uid('person', 2)}, daterange(current_date + 9, current_date + 10))")
    refused(role(110, 'invoice_approver', 'daterange(current_date + 9, current_date + 40)'), 'rate_card_and_invoice')


@db_test
def test_agent_grants_get_the_cooling_off_window_and_owners_do_not_grant_their_own_agent(db):
    # M2
    q(f"insert into sod_agent_duty (agent, owner_person_id, duty_code, valid_during) values "
      f"('seq-bot', {uid('person', 111)}, 'create_rate_card', daterange(current_date, current_date + 10))")
    refused(f"insert into sod_agent_duty (agent, owner_person_id, duty_code, valid_during) values "
            f"('seq-bot', {uid('person', 111)}, 'approve_invoice', daterange(current_date + 10, current_date + 20))", 'within 30 days')
    # L5: a security admin granting duties to an agent they own.
    q(role(112, 'security_admin'))
    r = session(112, f"insert into sod_agent_duty (agent, owner_person_id, duty_code) values ('own-bot', {uid('person', 112)}, 'run_payroll')")
    assert r.returncode != 0 and 'cannot grant it duties' in r.stderr, r.stderr


@db_test
def test_a_continuous_role_split_over_rows_and_covered_cover_do_not_block_later_changes(db):
    # M4: hr_admin throughout (in two rows), payroll for ten days under an override; a later change for the same
    # person is not refused.
    q(role(113, 'hr_admin', 'daterange(current_date, current_date + 20)'))
    q(role(113, 'hr_admin', 'daterange(current_date + 20, null)'))
    q(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
      f"('bank_and_payroll', {uid('person', 113)}, 'Cover', {uid('person', 2)}, daterange(current_date, current_date + 10))")
    q(role(113, 'payroll_admin', 'daterange(current_date, current_date + 10)'))
    q(role(113, 'manager', 'daterange(current_date + 15, null)'))


@db_test
def test_role_history_is_kept_from_the_app(db):
    # L1: another admin cannot erase or backdate role history.
    q(role(114, 'security_admin'))
    q(f"insert into role_assignment (id, position_id, role_code, scope, valid_during) values "
      f"({uid('sec038', 1)}, {uid('position', 115)}, 'billing_admin', 'all', daterange(current_date - 5, current_date + 5))")
    for sql in (f"delete from role_assignment where id = {uid('sec038', 1)}",
                f"update role_assignment set valid_during = daterange(current_date - 5, current_date - 1) where id = {uid('sec038', 1)}",
                f"update role_assignment set valid_during = daterange(current_date - 2, current_date + 5) where id = {uid('sec038', 1)}",
                role(115, 'invoice_approver', 'daterange(current_date - 3, null)')):
        r = session(114, sql)
        assert r.returncode != 0 and 'SEC-038' in r.stderr, (sql, r.stderr)
    # Ending it from today is fine.
    r = session(114, f"update role_assignment set valid_during = daterange(current_date - 5, current_date) where id = {uid('sec038', 1)}")
    assert r.returncode == 0, r.stderr


@db_test
def test_explain_access_needs_a_date_range(db):
    refused(f"select explain_access({uid('position', 1)}, 'manager', null)", 'non-empty date range')


# --- SEC-038 review round 2 (PR #285) -----------------------------------------------------------------------------

@db_test
def test_an_override_over_one_duty_alone_does_not_waive_the_window(db):
    # M5: a one-day override on a one-day role, then the other role from the next day.
    q(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
      f"('rate_card_and_invoice', {uid('person', 120)}, 'One day', {uid('person', 2)}, daterange(current_date, current_date + 1))")
    q(role(120, 'billing_admin', 'daterange(current_date, current_date + 1)'))
    refused(role(120, 'invoice_approver', 'daterange(current_date + 1, null)'), 'rate_card_and_invoice')
    # Admin, finance, admin again with the override on the finance days only.
    q(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
      f"('rate_card_and_invoice', {uid('person', 121)}, 'Finance days', {uid('person', 2)}, daterange(current_date + 10, current_date + 20))")
    q(role(121, 'billing_admin', 'daterange(current_date, current_date + 10)'))
    refused(role(121, 'invoice_approver', 'daterange(current_date + 10, current_date + 20)'), 'rate_card_and_invoice')


@db_test
def test_a_role_given_and_removed_the_same_day_leaves_a_trace(db):
    # L6: a row starting today can still be corrected the same day, but every change is in sod_audit.
    q(role(122, 'security_admin'))
    r = session(122, f"insert into role_assignment (id, position_id, role_code, scope) values "
                     f"({uid('sec038', 2)}, {uid('position', 123)}, 'billing_admin', 'all')")
    assert r.returncode == 0, r.stderr
    r = session(122, f"delete from role_assignment where id = {uid('sec038', 2)}")
    assert r.returncode == 0, r.stderr
    assert q(f"select string_agg(op, ',' order by id) from sod_audit where table_name = 'role_assignment' "
             f"and coalesce(new_row, old_row) ->> 'id' = {uid('sec038', 2)}::text and actor_person_id = {uid('person', 122)}") == 'INSERT,DELETE'
    # A future row cannot be pulled back to before today.
    q(f"insert into role_assignment (id, position_id, role_code, scope, valid_during) values "
      f"({uid('sec038', 3)}, {uid('position', 123)}, 'manager', 'all', daterange(current_date + 5, null))")
    r = session(122, f"update role_assignment set valid_during = daterange(current_date - 5, null) where id = {uid('sec038', 3)}")
    assert r.returncode != 0 and 'before today' in r.stderr, r.stderr


@db_test
def test_removing_a_past_override_rechecks_its_window(db):
    # L7: the override covered a finished billing period that the current invoice role is within 30 days of.
    oid = q(f"insert into sod_override (rule_code, person_id, reason, approved_by_person_id, valid_during) values "
            f"('rate_card_and_invoice', {uid('person', 124)}, 'Handover', {uid('person', 2)}, daterange(current_date - 10, current_date + 5)) returning id").split('\n')[0]
    q(f"insert into role_assignment (position_id, role_code, scope, valid_during) values "
      f"({uid('position', 124)}, 'billing_admin', 'all', daterange(current_date - 10, current_date))")
    q(role(124, 'invoice_approver', 'daterange(current_date, current_date + 5)'))
    refused(f"delete from sod_override where id = '{oid}'", 'removing or shortening')


# --- Review round 3 (PR #285) ---------------------------------------------------------------------------------------

def _d(a, b=None):
    return f"daterange(current_date + {a}, {'current_date + ' + str(b) if b is not None else 'null'})"


def _override(rule, a, b, person=None, agent=None):
    who = f"person_id, " if person else "agent, "
    val = f"{uid('person', person)}" if person else f"'{agent}'"
    return q(f"insert into sod_override (rule_code, {who}reason, approved_by_person_id, valid_during) values "
             f"('{rule}', {val}, 'cover', {uid('person', 2)}, {_d(a, b)}) returning id").split('\n')[0]


def _grant(agent, owner, duty, a, b=None):
    return (f"insert into sod_agent_duty (agent, owner_person_id, duty_code, valid_during) values "
            f"('{agent}', {uid('person', owner)}, '{duty}', {_d(a, b)})")


@db_test
def test_removing_or_moving_away_a_role_row_is_checked(db):
    # N2: cover is allowed while billing runs on; deleting or moving its future part leaves invoice within the window.
    q(role(131, 'security_admin'))
    for n, change in ((130, "delete from role_assignment where id = {id}"),
                      (133, f"update role_assignment set valid_during = {_d(500)} where id = {{id}}")):
        q(role(n, 'billing_admin', _d(0, 10)))
        rid = q(f"insert into role_assignment (position_id, role_code, scope, valid_during) values "
                f"({uid('position', n)}, 'billing_admin', 'all', {_d(10)}) returning id").split('\n')[0]
        _override('rate_card_and_invoice', 10, 20, person=n)
        q(role(n, 'invoice_approver', _d(10, 20)))
        r = session(131, change.format(id=f"'{rid}'"))
        assert r.returncode != 0 and 'within 30 days' in r.stderr, r.stderr or r.stdout


@db_test
def test_agent_grants_count_override_days_only_where_both_duties_are_held(db):
    # N1: an override on the invoice days alone does not waive the window around the earlier rate card days.
    q(_grant('m5-bot', 143, 'create_rate_card', 0, 10))
    _override('rate_card_and_invoice', 10, 20, agent='m5-bot')
    refused(_grant('m5-bot', 143, 'approve_invoice', 10, 20), 'within 30 days')
    _override('rate_card_and_invoice', 0, 10, agent='ord-bot')
    q(_grant('ord-bot', 140, 'approve_invoice', 10))
    refused(_grant('ord-bot', 140, 'create_rate_card', 0, 10), 'within 30 days')


@db_test
def test_removing_an_agent_override_rechecks_its_window(db):
    # L7 for agents: the override covered past days, but the long rate card grant is still inside the window.
    q(_grant('rel-bot3', 142, 'create_rate_card', -60))
    oid = _override('rate_card_and_invoice', -10, -5, agent='rel-bot3')
    q(_grant('rel-bot3', 142, 'approve_invoice', -10, -5))
    refused(f"delete from sod_override where id = '{oid}'", 'end the grant first')


@db_test
def test_a_finished_role_row_cannot_be_reopened_across_the_past(db):
    # L8
    q(role(131, 'security_admin'))
    rid = q(f"insert into role_assignment (position_id, role_code, scope, valid_during) values "
            f"({uid('position', 137)}, 'manager', 'all', {_d(-40, -5)}) returning id").split('\n')[0]
    r = session(131, f"update role_assignment set valid_during = {_d(-40, 5)} where id = '{rid}'")
    assert r.returncode != 0 and 'keeps its past' in r.stderr, r.stderr or r.stdout


@db_test
def test_explain_access_refuses_backdated_dates_like_the_insert(db):
    # I2
    q(role(131, 'security_admin'))
    r = session(131, f"select explain_access({uid('position', 138)}, 'manager', {_d(-10)})")
    assert r.returncode == 0 and '"starts before today"' in r.stdout, r.stderr or r.stdout


@db_test
def test_a_person_with_an_older_conflict_can_still_lose_an_unrelated_role(db):
    # Review round 4 (L9): a removal is refused only for the conflict days it adds.
    q(role(131, 'security_admin'))
    q(role(145, 'billing_admin'))
    q("alter table role_assignment disable trigger role_assignment_sod")
    q(role(145, 'invoice_approver'))  # an older conflict, as when a pair is added after the roles were given
    rid = q(f"insert into role_assignment (position_id, role_code, scope, valid_during) values "
            f"({uid('position', 145)}, 'manager', 'all', {_d(5)}) returning id").split('\n')[0]
    q("alter table role_assignment enable trigger role_assignment_sod")
    r = session(131, f"delete from role_assignment where id = '{rid}'")
    assert r.returncode == 0, r.stderr
