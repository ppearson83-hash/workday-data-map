"""Offline tests for the reader leak probe (FAB-009). Live runs happen in the fabric workflow after deploy."""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'fabric'))
spec = importlib.util.spec_from_file_location('probe', ROOT / 'fabric/probe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
deploy = probe.deploy

WS, LH = '11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222'


class Resp:
    def __init__(self, status, body):
        self.status_code, self._b = status, body

    def json(self):
        return self._b


class Fake(deploy.Api):
    def __init__(self, status_for):
        self.status_for = status_for

    def call(self, method, url, scope=None, ok=(200, 201, 202), **kw):
        status, body = self.status_for(url)
        return deploy.check_status(method, url, Resp(status, body), ok)


TABLES = [f'{LH}/Tables/dbo/gold_headcount', f'{LH}/Tables/core_person']  # both layouts


def test_onelake_denied_everywhere_passes():
    assert probe.probe_onelake(Fake(lambda u: (403, {})), WS, LH, TABLES) == []


def test_onelake_listing_or_table_open_is_a_leak():
    leaks = probe.probe_onelake(Fake(lambda u: (200, {'paths': [{'name': 'x'}]})), WS, LH, TABLES)
    assert any('lists' in x for x in leaks) and any('table folder' in x for x in leaks)


def test_sql_refused_login_passes(monkeypatch):
    def boom(host, token):
        raise RuntimeError('Login failed')
    monkeypatch.setattr(probe, 'sql_connect', boom)
    assert probe.probe_sql('h', 't', TABLES) == []


class Cur:
    def __init__(self, counts, select_ok):
        self.counts, self.select_ok, self.last = list(counts), select_ok, None

    def execute(self, q):
        self.last = q
        if q.startswith('SELECT TOP') and not self.select_ok:
            raise RuntimeError('The SELECT permission was denied')

    def fetchone(self):
        if self.last == 'SELECT 1':
            return (1,)
        return (self.counts.pop(0),)

    def fetchall(self):
        return [(1,)]


class Conn:
    def __init__(self, cur):
        self.cur = cur

    def cursor(self):
        return self.cur

    def close(self):
        pass


@pytest.mark.parametrize('counts, select_ok, leaky', [((0, 0), False, False), ((3, 0), False, True),
                                                      ((0, 5), False, True), ((0, 0), True, True)])
def test_sql_sees_nothing(monkeypatch, counts, select_ok, leaky):
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(Cur(counts, select_ok)))
    assert bool(probe.probe_sql('h', 't', TABLES)) is leaky


def tree(layout):
    """A fake OneLake listing: `layout` maps a directory to its children (names relative to it)."""
    def status_for(url):
        d = url.split('directory=')[-1]
        if d not in layout:
            return 404, {}
        return 200, {'paths': [{'name': f'{d}/{c}'} for c in layout[d]]}
    return Fake(status_for)


@pytest.mark.parametrize('layout, expected', [
    # default lakehouse (no schemas): Tables/<table>, shown by the SQL endpoint as dbo.<table>
    ({f'{LH}/Tables': ['core_person', 'gold_headcount'],
      f'{LH}/Tables/core_person': ['_delta_log', 'part-0.parquet'],
      f'{LH}/Tables/gold_headcount': ['_delta_log']},
     [('dbo', 'core_person'), ('dbo', 'gold_headcount')]),
    # schema-enabled lakehouse: Tables/<schema>/<table>
    ({f'{LH}/Tables': ['dbo', 'hr'], f'{LH}/Tables/dbo': ['core_person'], f'{LH}/Tables/hr': ['leave'],
      f'{LH}/Tables/dbo/core_person': ['_delta_log'], f'{LH}/Tables/hr/leave': ['_delta_log', 'x.parquet']},
     [('dbo', 'core_person'), ('hr', 'leave')]),
])
def test_table_folders_both_layouts(layout, expected):
    tables = probe.table_folders(tree(layout), WS, LH)
    assert [probe.sql_name(t) for t in tables] == expected
    # each table's own _delta_log is what the direct read uses (a data file is never mistaken for a table)
    assert len(probe.first_log_files(tree({**layout, **{f'{t}/_delta_log': ['0.json'] for t in tables}}), WS, tables)) == len(tables)


def test_no_tables_to_try_fails_closed():
    with pytest.raises(SystemExit, match='nothing to try'):
        probe.table_folders(Fake(lambda u: (200, {'paths': []})), WS, LH)


def test_missing_reader_never_passes(monkeypatch):
    for k in ('FABRIC_READER_CLIENT_ID', 'FABRIC_READER_CLIENT_SECRET'):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(SystemExit, match='real reader'):
        probe.main()


def test_sql_driver_or_network_error_fails(monkeypatch):
    def boom(host, token):
        raise OSError('libodbc.so: cannot open shared object file')
    monkeypatch.setattr(probe, 'sql_connect', boom)
    with pytest.raises(SystemExit, match='could not run'):
        probe.probe_sql('h', 't', TABLES)


def test_sql_unexpected_select_error_fails(monkeypatch):
    class Odd(Cur):
        def execute(self, q):
            self.last = q
            if q.startswith('SELECT TOP'):
                raise RuntimeError('Something the probe has never seen (24000)')
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(Odd((0, 0), False)))
    with pytest.raises(SystemExit, match='unexpected error'):
        probe.probe_sql('h', 't', TABLES)


def test_sql_dropped_connection_mid_loop_fails(monkeypatch):
    class Drops(Cur):
        def execute(self, q):
            self.last = q
            if q == 'SELECT 1':
                raise RuntimeError('connection is closed')
            super().execute(q)
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(Drops((0, 0), False)))
    with pytest.raises(SystemExit, match='lost its connection'):
        probe.probe_sql('h', 't', TABLES)


def test_onelake_direct_file_read_is_a_leak():
    def status(u):
        return (200, b'{}') if '_delta_log' in u else (403, {})
    leaks = probe.probe_onelake(Fake(status), WS, LH, TABLES, [f'{TABLES[0]}/_delta_log/00000000000000000000.json'])
    assert any('read a table file' in x for x in leaks)


def test_sql_queries_use_the_endpoint_names(monkeypatch):
    # a wrong name would be refused with 208 and counted as a denial, so the names must be the real ones
    seen = []

    class Rec(Cur):
        def execute(self, q):
            seen.append(q)
            super().execute(q)
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(Rec((0, 0), False)))
    probe.probe_sql('h', 't', TABLES)
    assert 'SELECT TOP 1 * FROM [dbo].[gold_headcount]' in seen and 'SELECT TOP 1 * FROM [dbo].[core_person]' in seen


BUSY = 'Snapshot isolation transaction failed in database (3961) because the object accessed has been modified by a DDL'


def test_sql_retries_while_metadata_syncs(monkeypatch):
    # first connection hits the post-load metadata sync, the second sees nothing: passes after one retry
    curs = [Cur((0, 0), False), Cur((0, 0), False)]

    def busy(q):
        raise RuntimeError(BUSY)
    curs[0].execute = busy
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(curs.pop(0)))
    assert probe.probe_sql('h', 't', TABLES, wait_s=0) == []
    assert not curs


def test_sql_never_settles_fails_closed(monkeypatch):
    def connect(h, t):
        c = Cur((0, 0), False)
        c.execute = lambda q: (_ for _ in ()).throw(RuntimeError(BUSY))
        return Conn(c)
    monkeypatch.setattr(probe, 'sql_connect', connect)
    with pytest.raises(SystemExit, match='never settled'):
        probe.probe_sql('h', 't', TABLES, tries=3, wait_s=0)


def test_metadata_busy_on_a_select_is_retried_not_counted(monkeypatch):
    class BusySelect(Cur):
        def execute(self, q):
            if q.startswith('SELECT TOP'):
                raise RuntimeError(BUSY)
            super().execute(q)
    curs = [BusySelect((0, 0), False), Cur((0, 0), False)]
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(curs.pop(0)))
    assert probe.probe_sql('h', 't', TABLES, wait_s=0) == []
    assert not curs


def test_leak_found_before_a_retry_is_kept(monkeypatch):
    # attempt 1: the first SELECT succeeds (a leak), the next hits 3961; attempt 2 is clean. The leak must survive.
    class LeakThenBusy(Cur):
        def __init__(self):
            super().__init__((0, 0), True)
            self.selects = 0

        def execute(self, q):
            if q.startswith('SELECT TOP'):
                self.selects += 1
                if self.selects > 2:  # 1: the system view, 2: first table (leak), 3: busy
                    raise RuntimeError(BUSY)
            super().execute(q)
    curs = [LeakThenBusy(), Cur((0, 0), False)]
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(curs.pop(0)))
    leaks = probe.probe_sql('h', 't', TABLES, wait_s=0)
    assert any('SELECT on a lakehouse table succeeded' in x for x in leaks)
    assert not curs


def test_unexpected_sql_error_names_the_server_message_without_ids(monkeypatch):
    class Odd(Cur):
        def execute(self, q):
            if q.startswith('SELECT TOP'):
                raise RuntimeError('Driver Error: x; DDBC Error: [Microsoft][SQL Server]Something new on '
                                   '11111111-1111-1111-1111-111111111111 (24000)')
            super().execute(q)
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(Odd((0, 0), False)))
    with pytest.raises(SystemExit) as e:
        probe.probe_sql('h', 't', TABLES, wait_s=0)
    assert 'Something new on <id> (24000)' in str(e.value) and '1111' not in str(e.value)


def test_sql_error_hides_logins_and_hosts():
    e = RuntimeError("DDBC Error: [Microsoft][SQL Server]Login failed for user 'Reader@Contoso.onmicrosoft.com'. "
                     "The server principal \"svc-x\" on abc-123.DataWarehouse.Fabric.Microsoft.com, "
                     "also x.database.windows.net and bob@example.test")
    out = probe.sql_error(e)
    for leak in ('Reader', 'Contoso', 'svc-x', 'abc-123', 'DataWarehouse', 'database.windows', 'bob@'):
        assert leak not in out, out
    assert "user '<user>'" in out and '<host>' in out


def test_server_disconnect_is_retried_and_leaks_kept(monkeypatch):
    # run 47419781967: "Unspecified error occurred on SQL Server. Connection may have been terminated by the server."
    class Drop(Cur):
        def execute(self, q):
            raise RuntimeError('DDBC Error: [Microsoft]Unspecified error occurred on SQL Server. '
                               'Connection may have been terminated by the server.')
    curs = [Drop((0, 0), False), Cur((0, 0), False)]
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(curs.pop(0)))
    assert probe.probe_sql('h', 't', TABLES, wait_s=0) == []
    assert not curs


def test_link_failure_on_a_select_is_never_a_denial(monkeypatch):
    def connect(h, t):
        class Link(Cur):
            def execute(self, q):
                if q.startswith('SELECT TOP'):
                    raise RuntimeError('Communication link failure')
                super().execute(q)
        return Conn(Link((0, 0), False))
    monkeypatch.setattr(probe, 'sql_connect', connect)
    with pytest.raises(SystemExit, match='never settled'):
        probe.probe_sql('h', 't', TABLES, tries=2, wait_s=0)


@pytest.mark.parametrize('text, denied', [
    ("The SELECT permission or external policy action 'Microsoft.Sql/Sqlservers/Databases/Schemas/Tables/Rows/Select' "
     "was denied on the object 'core_agent_run', database 'WorkdayLakehouse', schema 'dbo'.", True),
    ("The SELECT permission was denied on the object 'x', database 'y', schema 'dbo'.", True),
    ("Something the probe has never seen", False),
])
def test_fabric_select_denial_wording(text, denied):
    assert probe.is_select_denied(RuntimeError(text)) is denied


def test_visible_tables_are_named(monkeypatch):
    class Named(Cur):
        def fetchall(self):
            if self.last.startswith('SELECT TABLE_SCHEMA'):
                return [('queryinsights', 'exec_requests_history', 'VIEW')]
            return super().fetchall()
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(Named((1, 0), False)))
    leaks = probe.probe_sql('h', 't', TABLES, wait_s=0)
    assert any('queryinsights.exec_requests_history.VIEW' in x for x in leaks)


def test_system_view_is_excluded_by_exact_name_and_must_refuse_or_be_empty(monkeypatch):
    seen = []

    class Rec(Cur):
        def execute(self, q):
            seen.append(q)
            super().execute(q)
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(Rec((0, 0), False)))
    assert probe.probe_sql('h', 't', TABLES, wait_s=0) == []
    assert all("TABLE_SCHEMA = 'sys' AND TABLE_NAME = 'dm_db_external_tables_log_status'" in q
               for q in seen if 'INFORMATION_SCHEMA' in q)
    assert 'SELECT TOP 1 * FROM [sys].[dm_db_external_tables_log_status]' in seen


def test_system_view_returning_rows_is_a_leak(monkeypatch):
    class Rows(Cur):
        def execute(self, q):
            self.last = q
            if q.startswith('SELECT TOP') and 'dm_db_external' not in q:
                raise RuntimeError('The SELECT permission was denied')
    monkeypatch.setattr(probe, 'sql_connect', lambda h, t: Conn(Rows((0, 0), False)))
    leaks = probe.probe_sql('h', 't', TABLES, wait_s=0)
    assert leaks == ['the system view sys.dm_db_external_tables_log_status returns rows to the reader']
