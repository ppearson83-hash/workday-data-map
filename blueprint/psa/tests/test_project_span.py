"""PSA-018: project span. The read path resolves against the catalog, the definition is written once, and on the
PSA demo seed the target query gives the known answer for engagement manager 55.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_project_span.py -q
The read-path and definition tests need no database; the seeded test is skipped when no Postgres server answers.
"""
import csv
import os
import re
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
SPAN = os.path.join(ROOT, 'blueprint', 'psa', 'project_span')
DB = 'psa_span_test'
SOURCES = {'catalog', 'workday_docs', 'public_api_directory', 'tenant', 'inferred'}


def definition():
    with open(os.path.join(SPAN, 'definition.txt')) as f:
        return f.read().strip()


def rows():
    with open(os.path.join(SPAN, 'read_path.csv'), newline='') as f:
        return list(csv.DictReader(f))


def test_every_read_path_id_resolves_and_carries_a_source():
    duckdb = pytest.importorskip('duckdb')
    from kb.keys import Resolver
    r = Resolver()
    cols = {(t, c) for t, c in duckdb.sql(f"select table_name, column_name from '{ROOT}/data/columns.parquet'").fetchall()}
    bad = []
    for row in rows():
        s = row['step']
        if row['table_id'] and not r.resolves('table_id', row['table_id']):
            bad.append(f'{s}: table {row["table_id"]}')
        if row['column'] and (row['table_id'], row['column']) not in cols:
            bad.append(f'{s}: column {row["table_id"]}.{row["column"]}')
        if row['op_id'] and not r.resolves('op_id', row['op_id']):
            bad.append(f'{s}: op {row["op_id"]}')
        if row['bp_id'] and not r.resolves('bp_id', row['bp_id']):
            bad.append(f'{s}: bp {row["bp_id"]}')
        if row['source'] not in SOURCES or row['confidence'] not in {'high', 'medium', 'low'}:
            bad.append(f'{s}: source {row["source"]} / confidence {row["confidence"]}')
        if not (row['table_id'] or row['op_id'] or row['bp_id']):
            bad.append(f'{s}: names nothing')
    assert not bad, bad
    assert len(rows()) >= 10


def test_the_definition_is_written_once_and_is_the_view_comment():
    d = definition()
    for word in ('Project Manager', 'counts once', 'Resource managers', 'direct reports', 'start and end dates'):
        assert word in d
    with open(os.path.join(ROOT, 'blueprint', 'psa', 'migrations', '0005_project_span.sql')) as f:
        sql = f.read()
    comments = re.findall(r"COMMENT ON (?:VIEW v_project_span|FUNCTION project_span\(date\)) IS '((?:[^']|'')*)';", sql)
    assert len(comments) == 2 and all(c.replace("''", "'") == d for c in comments)


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True)


@pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')
def test_seeded_manager_has_5_direct_reports_and_14_project_members():
    sh('dropdb', '--if-exists', DB)
    sh('createdb', DB)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            sh('bash', os.path.join(ROOT, 'blueprint', script), '-d', DB)
        q = lambda sql: sh('psql', '-X', '-q', '-A', '-t', '-d', DB, '-c', 'set search_path = psa, public', '-c', sql).stdout.strip()
        got = q("select projects_managed || ' ' || direct_reports || ' ' || project_members || ' ' || combined_span "
                "from project_span('2026-11-25') where person_id = md5('psa:person:55')::uuid")
        assert got == '5 5 14 17'  # PRJ-001, 007, 013, 019 and INT-001 (which has no members)
        # A consultant with neither reports nor projects to manage is not listed; an engagement manager with only
        # project members has a line span of 0.
        assert q("select count(*) from project_span('2026-11-25') where person_id = md5('psa:person:1')::uuid") == '0'
        assert q("select direct_reports || ' ' || project_members from project_span('2026-11-25') "
                 "where person_id = md5('psa:person:57')::uuid") == '0 8'
        assert q("select obj_description('psa.v_project_span'::regclass)") == definition()
    finally:
        sh('dropdb', '--if-exists', DB)
