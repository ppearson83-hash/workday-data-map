"""AI-014: the 500-person demo company builds from empty through the real migrations and seeds, twice with the same
counts and checksum, holds no real-looking personal data or tenant identifiers, and keeps the core and PSA seeds'
own people and project ids.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/demo/tests -q
Skipped when no Postgres server answers.
"""
import os, re, subprocess, sys, time

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DEMO = os.path.join(ROOT, 'blueprint', 'demo')
DBS = [f'demo_test_{os.getpid()}_{k}' for k in 'ab']


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def q(db, sql):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', sql], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture(scope='module')
def builds():
    out = []
    for db in DBS:
        subprocess.run(['dropdb', '--if-exists', db], capture_output=True)
        subprocess.run(['createdb', db], check=True)
        t = time.time()
        r = subprocess.run([os.path.join(DEMO, 'build.sh'), '-d', db], capture_output=True, text=True)
        out.append((db, r, time.time() - t))
    yield out
    for db in DBS:
        subprocess.run(['dropdb', '--if-exists', db], capture_output=True)


def report(r):
    return dict(l.rsplit(' ', 1) for l in r.stdout.splitlines() if re.match(r'^[a-z_]+ \S+$', l))


def test_builds_from_empty_twice_with_identical_counts_and_checksum(builds):
    (_, a, ta), (_, b, tb) = builds
    assert a.returncode == 0, a.stderr + a.stdout
    assert b.returncode == 0, b.stderr + b.stdout
    ra, rb = report(a), report(b)
    assert ra == rb and re.fullmatch(r'[0-9a-f]{32}', ra['checksum'])
    assert max(ta, tb) < 600


def test_acceptance_numbers(builds):
    r = report(builds[0][1])
    assert int(r['people']) == 500
    assert int(r['supervisory_levels']) >= 4
    assert int(r['open_requisitions']) >= 5
    assert int(r['live_projects_with_contract_and_unbilled_time']) >= 10


def test_refuses_a_database_that_is_not_empty(builds):
    r = subprocess.run([os.path.join(DEMO, 'build.sh'), '-d', builds[0][0]], capture_output=True, text=True)
    assert r.returncode != 0 and 'not empty' in r.stderr


def test_no_personal_data_or_tenant_identifiers(builds):
    r = subprocess.run([sys.executable, os.path.join(DEMO, 'scan.py'), '-d', builds[0][0]], capture_output=True, text=True)
    assert r.returncode == 0 and 'no findings' in r.stdout, r.stdout + r.stderr


def test_scan_catches_a_planted_person():
    db = f'demo_scan_{os.getpid()}'
    subprocess.run(['dropdb', '--if-exists', db], capture_output=True)
    subprocess.run(['createdb', db], check=True)
    try:
        q(db, "create table person (name text, email text, ni text); "
              "insert into person values ('Margaret Thornbury', 'margaret.thornbury@gmail.com', 'AB123456C'); "
              "create table note (body text); insert into note values ('see https://wd5.myworkday.com/acme/d/home.htmld'); "
              "create schema fin; create table fin.card (holder text, pan text); insert into fin.card values ('x', '4539148803436467')")
        r = subprocess.run([sys.executable, os.path.join(DEMO, 'scan.py'), '-d', db], capture_output=True, text=True)
        assert r.returncode == 1
        assert 'email: public.person' in r.stdout or 'email:' in r.stdout
        assert 'tenant_identifier: public.note' in r.stdout
        assert 'card_number: fin.card' in r.stdout  # a schema the demo does not have yet is scanned too
    finally:
        subprocess.run(['dropdb', '--if-exists', db], capture_output=True)


def test_keeps_the_core_and_psa_seed_ids(builds):
    db = builds[0][0]
    core = open(os.path.join(ROOT, 'blueprint', 'core', 'seed', 'seed.sql')).read()
    psa = open(os.path.join(ROOT, 'blueprint', 'psa', 'seed', 'seed.sql')).read()
    assert "md5(label || ':' || n)::uuid" in core and "md5('psa:' || label || ':' || n)::uuid" in psa
    # core person 1 and PSA consultant 1 and project 1 keep the ids their own seeds give them
    assert q(db, "select id from person where public_id = 'P-000001'") == q(db, "select md5('person:1')::uuid")
    assert q(db, "select id from person where public_id = 'PSA-P-001'") == q(db, "select md5('psa:person:1')::uuid")
    assert q(db, "select count(*) from psa.project where id = md5('psa:project:1')::uuid") == '1'
    # the demo's own people continue the core numbering
    assert q(db, "select id from person where public_id = 'P-000440'") == q(db, "select md5('person:440')::uuid")


def walk(db, *extra):
    return subprocess.run([sys.executable, os.path.join(DEMO, 'walk.py'), '-d', db, *extra], capture_output=True, text=True)


def test_the_walk_through_runs_from_hire_to_an_approved_invoice_as_signed_in_people(builds):
    import json
    db = builds[1][0]
    r = walk(db, '--json')
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out['hire']['position_status'] == 'filled' and out['hire']['approved_by'] == ['P-000239']   # team 1's lead
    inv = out['invoice']
    assert inv['status'] == 'approved' and inv['outbox_events'] == 1 and inv['new_hire_rows'] == 5
    assert q(db, "select count(*) from psa.invoice where status = 'approved' and approved_by is not null "
                 "and approved_by is distinct from drafted_by") == '1'
    # Every decision is on record against the signed-in person who made it, not the owner.
    assert q(db, "select count(*) from event_log where event_type = 'worker.hired' and actor_person_id is null "
                 "and bp_instance_id is not null") == '0'
    assert q(db, "select (approved_by = md5('person:9')::uuid) from psa.invoice where status = 'approved'") == 't'
    # The new hire stays fictional, and a second walk refuses: the requisition is filled.
    s = subprocess.run([sys.executable, os.path.join(DEMO, 'scan.py'), '-d', db], capture_output=True, text=True)
    assert s.returncode == 0 and 'no findings' in s.stdout, s.stdout
    again = walk(db)
    assert again.returncode == 1 and 'is not open' in again.stderr


def test_the_seeded_roles_keep_invoice_approval_apart_from_billing_setup(builds):
    db = builds[0][0]
    assert q(db, "select count(*) from (select position_id from role_assignment where role_code in "
                 "('invoice_approver', 'billing_admin') group by position_id having count(distinct role_code) > 1) x") == '0'
    assert q(db, "select count(*) from org_unit o where o.org_type = 'supervisory' and not exists (select 1 from "
                 "role_assignment r where r.position_id = o.manager_position_id and r.role_code = 'manager')") == '0'
