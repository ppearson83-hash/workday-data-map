"""MAP-012: data/security_crosswalk.parquet maps Workday security domains to a sensitivity class and target roles."""
import csv
import os

import duckdb
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
X = os.path.join(ROOT, 'data', 'security_crosswalk.parquet')
D = os.path.join(ROOT, 'data', 'domains.parquet')
CLASSES = os.path.join(ROOT, 'security', 'sensitivity', 'domain_classes.csv')


@pytest.fixture(scope='module')
def con():
    c = duckdb.connect()
    c.execute(f"create view xwalk as select * from read_parquet('{X}')")
    c.execute(f"create view dom as select * from read_parquet('{D}')")
    return c


def test_one_row_per_mapping_file_row(con):
    with open(CLASSES, newline='', encoding='utf-8') as f:
        want = {(r['kb'], r['domain'], r['sensitivity_class']) for r in csv.DictReader(f)}
    got = set(con.execute("select kb, domain, sensitivity_class from xwalk").fetchall())
    assert got == want
    assert con.execute("select count(*) from xwalk").fetchone()[0] == len(want)


def test_unmapped_is_the_anti_join(con):
    unmapped = con.execute("select count(distinct domain) from dom anti join xwalk using (domain)").fetchone()[0]
    with open(CLASSES, newline='', encoding='utf-8') as f:
        mapped = {r['domain'] for r in csv.DictReader(f)}
    catalog = {r[0] for r in con.execute("select distinct domain from dom").fetchall()}
    assert unmapped == len(catalog - mapped) > 0


def test_every_row_is_flagged_inferred_and_has_readers(con):
    assert con.execute("select count(*) from xwalk where source <> 'inferred' or confidence <> 'low'").fetchone()[0] == 0
    assert con.execute("select count(*) from xwalk where len(target_readers) = 0 or policy is null").fetchone()[0] == 0


def test_core_rules_hold(con):
    """Special category is never read by a manager or project manager; payroll reads but does not change bank (SEC-009)."""
    r = con.execute("select target_readers, target_writers from xwalk where sensitivity_class = 'special_category' limit 1").fetchone()
    assert not any(x.startswith(('manager', 'project_manager')) for x in r[0]) and any(x.startswith('hr_admin') for x in r[1])
    r = con.execute("select target_readers, target_writers from xwalk where sensitivity_class = 'bank' limit 1").fetchone()
    assert any(x.startswith('payroll_admin') for x in r[0]) and not any(x.startswith('payroll_admin') for x in r[1])


def test_time_calendar_search(con):
    rows = con.execute("""select x.kb, x.target_readers, count(distinct d.table_name) from xwalk x join dom d using (domain)
        where x.domain = 'Self-Service: Time Calendar' group by all""").fetchall()
    assert rows and all(n > 0 and readers for _, readers, n in rows)
