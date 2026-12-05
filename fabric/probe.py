"""Reader leak probe for the Fabric workspace (FAB-009, SEC-041 decision A).

A real reader identity (a separate app that holds only item Read on the lakehouse) tries every table through both
paths a reader could use, and the run fails if any attempt returns a row, a column or a file:

  1. OneLake (ABFS/DFS): list Tables/ and Files/, and read each table folder directly.
  2. SQL analytics endpoint: INFORMATION_SCHEMA must list no table, and SELECT TOP 1 on every table must fail.

The deploy app is used only to find the item ids, the endpoint host and the table list. Everything it learns is
masked, and only counts are printed (public job logs, SEC-003).

Environment (GitHub env `fabric`, secrets): FABRIC_TENANT_ID, FABRIC_CLIENT_ID, FABRIC_CLIENT_SECRET,
FABRIC_WORKSPACE_ID, FABRIC_READER_CLIENT_ID, FABRIC_READER_CLIENT_SECRET.
"""
import os
import re
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deploy  # noqa: E402
from deploy import FABRIC, ONELAKE, LAKEHOUSE, mask, redact  # noqa: E402

STORAGE = 'https://storage.azure.com/.default'
SQL = 'https://database.windows.net/.default'
DENIED = (401, 403, 404)


def list_paths(api, ws, directory, scope=STORAGE, ok=(200,)):
    """One level of a OneLake folder. Returns (status, [names])."""
    r = api.call('GET', f'{ONELAKE}/{ws}?resource=filesystem&recursive=false&directory={directory}', scope, ok=ok)
    if r.status_code != 200:
        return r.status_code, []
    return 200, [p['name'] for p in r.json().get('paths', [])]


def table_folders(admin, ws, lh):
    """Every table folder in the lakehouse, seen by the deploy app. Works for both layouts: Tables/<table> (the
    default lakehouse, where the SQL endpoint shows dbo.<table>) and Tables/<schema>/<table> (schema-enabled). A
    folder is a table when it holds a _delta_log; any other folder under Tables is a schema."""
    _, top = list_paths(admin, ws, f'{lh}/Tables')
    tables = []
    for entry in top:
        _, kids = list_paths(admin, ws, entry)
        if any(k.rsplit('/', 1)[-1] == '_delta_log' for k in kids):
            tables.append(entry)
        else:
            for k in kids:
                _, inner = list_paths(admin, ws, k)
                if any(i.rsplit('/', 1)[-1] == '_delta_log' for i in inner):
                    tables.append(k)
    if not tables:
        sys.exit('the deploy app sees no tables in the lakehouse; refusing to pass a probe with nothing to try')
    return tables


def sql_name(table_path):
    """The SQL endpoint name of a table folder: Tables/<t> is dbo.<t>, Tables/<schema>/<t> is <schema>.<t>."""
    parts = table_path.split('/')
    i = parts.index('Tables')
    rest = parts[i + 1:]
    if len(rest) == 1:
        return 'dbo', rest[0]
    if len(rest) == 2:
        return rest[0], rest[1]
    sys.exit('a table folder has an unexpected depth; refusing to guess its SQL name')


def endpoint_host(admin, ws, lh):
    r = admin.call('GET', f'{FABRIC}/workspaces/{ws}/lakehouses/{lh}')
    props = (r.json().get('properties') or {}).get('sqlEndpointProperties') or {}
    host = props.get('connectionString')
    if not host or props.get('provisioningStatus') not in (None, 'Success'):
        sys.exit('the lakehouse has no ready SQL analytics endpoint; refusing to skip the SQL probe')
    mask(host)
    return host


def is_login_denied(e):
    m = str(e).lower()
    return '18456' in m or 'login failed' in m


def is_select_denied(e):
    m = str(e).lower()
    if re.search(r"the select permission( or external policy action '[^']*')? was denied on the object", m):
        return True  # 229, as the Fabric SQL endpoint words it (run 47428333154)
    return any(k in m for k in ('(229)', ' 229', 'permission was denied', '(208)', ' 208', 'invalid object name'))


def first_log_files(admin, ws, tables):
    """One _delta_log file per table, found by the deploy app, for a direct read attempt by the reader."""
    files = []
    for t in tables:
        _, names = list_paths(admin, ws, f'{t}/_delta_log')
        logs = sorted(n for n in names if n.endswith('.json'))
        if not logs:
            sys.exit('a table has no delta log the deploy app can see; refusing to skip its direct read')
        files.append(logs[0])
    return files


def probe_onelake(reader, ws, lh, tables, files=()):
    leaks = []
    for top in (f'{lh}/Tables', f'{lh}/Files'):
        status, names = list_paths(reader, ws, top, ok=(200,) + DENIED)
        if status == 200 and names:
            leaks.append(f'OneLake lists {len(names)} entr(ies) under {top.split("/")[-1]}')
    for t in tables:
        status, names = list_paths(reader, ws, t, ok=(200,) + DENIED)
        if status == 200:
            leaks.append('OneLake lets the reader open a table folder')
    for f in files:  # a refused list does not prove a refused read
        r = reader.call('GET', f'{ONELAKE}/{ws}/{f}', STORAGE, ok=(200, 206) + DENIED)
        if r.status_code in (200, 206):
            leaks.append('OneLake lets the reader read a table file directly')
    print(f'onelake: {len(tables)} table folder(s) and {len(files)} file(s) tried as the reader')
    return leaks


last_error = ['']


class MetadataBusy(Exception):
    """The SQL endpoint is still settling after the load: metadata sync (3961) or a server-side disconnect. The
    whole SQL probe is retried on a fresh connection; leaks found so far are kept."""


TRANSIENT = ('3961', 'snapshot isolation transaction failed',
             'connection may have been terminated by the server', 'communication link failure', '08s01')


def is_metadata_busy(e):
    m = str(e).lower()
    return any(k in m for k in TRANSIENT)


def sql_error(e):
    """The server's own words for a failed statement, for the public log: the text after the last driver prefix,
    ids redacted and cut short. Object names here are the synthetic model's, already public in fabric/out."""
    m = str(e).split('[SQL Server]')[-1].split('DDBC Error:')[-1].strip()
    m = re.sub(r"((?:user|principal|login)\s+)(['\"]).*?\2", r"\1'<user>'", m, flags=re.I)
    m = re.sub(r'\S+@\S+', '<user>', m)
    m = re.sub(r'[\w.-]+\.(?:microsoft\.com|windows\.net)\b', '<host>', m, flags=re.I)
    return redact(m)[:300]


def sql_connect(host, token):
    from mssql_python import connect
    raw = token.encode('utf-16-le')
    return connect(f'Server={host},1433;Database={LAKEHOUSE};Encrypt=yes;TrustServerCertificate=no',
                   attrs_before={1256: struct.pack(f'<I{len(raw)}s', len(raw), raw)})


def alive(cur):
    try:
        cur.execute('SELECT 1')
        return cur.fetchone()[0] == 1
    except Exception:  # noqa: BLE001
        return False


def probe_sql(host, token, tables, tries=6, wait_s=30):
    """Retries only while the endpoint is still syncing metadata after the load (3961), then fails closed. Leaks
    found by an interrupted attempt are kept: a later clean attempt never erases them."""
    found = []
    for attempt in range(1, tries + 1):
        try:
            return found + probe_sql_once(host, token, tables, found)
        except MetadataBusy:
            print(f'sql: endpoint still settling after the load (attempt {attempt} of {tries}): {last_error[0]}')
            if attempt < tries:
                time.sleep(wait_s)
    sys.exit('sql probe: the endpoint never settled after the load; refusing to count it as a denial')


def probe_sql_once(host, token, tables, found):
    """A recognised login denial (18456) passes. Any other connect error fails: a missing driver, DNS, a timeout or
    TLS must never look like a denial. Once connected, nothing may be visible, and every refused SELECT must be a
    permission or unknown-object refusal on a live connection."""
    try:
        conn = sql_connect(host, token)
    except Exception as e:  # noqa: BLE001
        if is_login_denied(e):
            print('sql: login refused for the reader (18456), so no table is reachable')
            return []
        sys.exit(f'sql probe could not run ({type(e).__name__}: {sql_error(e)}); refusing to count it as a denial')
    try:
        leaks = []
        run_queries(conn, tables, leaks)
        return leaks
    except Exception as e:  # noqa: BLE001
        if is_metadata_busy(e):
            found += leaks
            last_error[0] = sql_error(e)
            raise MetadataBusy() from None
        raise
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


# Fabric system views the endpoint lists in INFORMATION_SCHEMA for every login (seen live in run 47452074677).
# Exact names only. Each must still refuse the reader or return no rows (checked in run_queries).
SYSTEM_VIEWS = [('sys', 'dm_db_external_tables_log_status')]
NOT_ALLOWED = 'NOT (' + ' OR '.join(f"(TABLE_SCHEMA = '{s}' AND TABLE_NAME = '{n}')" for s, n in SYSTEM_VIEWS) + ')'


def run_queries(conn, tables, leaks):
    """Appends to `leaks` as it goes, so an interrupted run still reports what it found."""
    cur = conn.cursor()
    cur.execute(f'SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE {NOT_ALLOWED}')
    n = cur.fetchone()[0]
    if n:
        # name them (schema.table, type): only synthetic model or system object names, never row data
        cur.execute(f'SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES WHERE {NOT_ALLOWED} '
                    'ORDER BY 1, 2')
        names = ', '.join('.'.join(str(x) for x in row) for row in cur.fetchall()[:20])
        leaks.append(f'INFORMATION_SCHEMA shows the reader {n} table(s): {redact(names)[:400]}')
    cur.execute(f'SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS WHERE {NOT_ALLOWED}')
    if cur.fetchone()[0]:
        leaks.append('INFORMATION_SCHEMA shows the reader column names')
    for schema, name in SYSTEM_VIEWS:  # listed for every login, but must give the reader no rows
        try:
            cur.execute(f'SELECT TOP 1 * FROM [{schema}].[{name}]')
            if cur.fetchall():
                leaks.append(f'the system view {schema}.{name} returns rows to the reader')
        except Exception as e:  # noqa: BLE001
            if is_metadata_busy(e):
                raise
            if not is_select_denied(e):
                sys.exit(f'sql probe got an unexpected error on a system view ({type(e).__name__}: {sql_error(e)}); '
                         'refusing to count it as a denial')
        if not alive(cur):
            sys.exit('sql probe lost its connection mid-run; refusing to count the remaining tables as denied')
    denied = 0
    for t in tables:
        schema, name = sql_name(t)
        try:
            cur.execute(f'SELECT TOP 1 * FROM [{schema}].[{name}]')
            cur.fetchall()
            leaks.append('a SELECT on a lakehouse table succeeded for the reader')
            continue
        except Exception as e:  # noqa: BLE001
            if is_metadata_busy(e):
                raise
            if not is_select_denied(e):
                sys.exit(f'sql probe got an unexpected error ({type(e).__name__}: {sql_error(e)}); '
                         'refusing to count it as a denial')
        if not alive(cur):
            sys.exit('sql probe lost its connection mid-run; refusing to count the remaining tables as denied')
        denied += 1
    print(f'sql: {len(tables)} table(s) tried as the reader, {denied} refused')
    return leaks


def main():
    need = ['FABRIC_TENANT_ID', 'FABRIC_CLIENT_ID', 'FABRIC_CLIENT_SECRET', 'FABRIC_WORKSPACE_ID',
            'FABRIC_READER_CLIENT_ID', 'FABRIC_READER_CLIENT_SECRET']
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        sys.exit(f'missing environment: {", ".join(missing)} (the probe never passes without a real reader)')
    deploy.redact_logging()
    from azure.identity import ClientSecretCredential
    tenant, ws = os.environ['FABRIC_TENANT_ID'], os.environ['FABRIC_WORKSPACE_ID']
    mask(ws)
    admin = deploy.Api(ClientSecretCredential(tenant, os.environ['FABRIC_CLIENT_ID'], os.environ['FABRIC_CLIENT_SECRET']))
    reader_cred = ClientSecretCredential(tenant, os.environ['FABRIC_READER_CLIENT_ID'], os.environ['FABRIC_READER_CLIENT_SECRET'])
    reader = deploy.Api(reader_cred)
    deploy.mask_all_items(admin, ws)
    lh = deploy.item_id(admin, ws, 'Lakehouse', LAKEHOUSE)
    # positive control: the reader must really hold item Read, or every denial below would prove nothing
    r = reader.call('GET', f'{FABRIC}/workspaces/{ws}/items/{lh}', ok=(200,) + DENIED)
    if r.status_code != 200:
        sys.exit(f'the reader cannot see the lakehouse item ({r.status_code}); share it with the reader app, Read only')
    tables = table_folders(admin, ws, lh)
    host = endpoint_host(admin, ws, lh)
    leaks = probe_onelake(reader, ws, lh, tables, first_log_files(admin, ws, tables))
    leaks += probe_sql(host, reader_cred.get_token(SQL).token, tables)
    if leaks:
        sys.exit('reader probe found access (SEC-041 decision A says readers reach data only through the model):\n  '
                 + '\n  '.join(sorted(set(redact(x) for x in leaks))))
    print(f'reader probe: no rows, columns or files reachable in {len(tables)} table(s)')


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001
        sys.exit(f'probe failed: {type(e).__name__}: {redact(str(e))}')
