"""SEC-014: how the gate scripts reach Postgres without putting a password on a command line or in a log.

--db may be a database name, a postgres:// URI or a key=value connection string. The server part (host, port, user,
password, SSL settings) goes into this process's environment (PGHOST and friends), so every psql, pg_dump,
pg_restore, createdb and dropdb the scripts start reaches the same server, and only the bare database name is ever
passed as an argument. Error text from those tools is redacted before it is printed or recorded.
"""
import os
import re
import shlex
import subprocess
from urllib.parse import parse_qsl, unquote, urlsplit

KEYS = {'host': 'PGHOST', 'hostaddr': 'PGHOSTADDR', 'port': 'PGPORT', 'user': 'PGUSER', 'password': 'PGPASSWORD',
        'sslmode': 'PGSSLMODE', 'sslrootcert': 'PGSSLROOTCERT', 'sslcert': 'PGSSLCERT', 'sslkey': 'PGSSLKEY',
        'connect_timeout': 'PGCONNECT_TIMEOUT', 'options': 'PGOPTIONS', 'service': 'PGSERVICE'}


class ConnError(Exception):
    pass


def connect(db):
    """Put the server part of db into os.environ and return the bare database name."""
    params = {}
    if re.match(r'^postgres(ql)?://', db or ''):
        u = urlsplit(db)
        if u.hostname:
            params['host'] = unquote(u.hostname)
        if u.port:
            params['port'] = str(u.port)
        if u.username:
            params['user'] = unquote(u.username)
        if u.password is not None:
            params['password'] = unquote(u.password)
        params.update(parse_qsl(u.query))
        params['dbname'] = unquote(u.path.lstrip('/')) or params.get('dbname', '')
    elif '=' in (db or ''):
        try:
            params = dict(p.split('=', 1) for p in shlex.split(db))
        except ValueError:
            raise ConnError('the connection string is not key=value pairs') from None
    else:
        params['dbname'] = db
    unknown = sorted(set(params) - set(KEYS) - {'dbname'})
    if unknown:
        raise ConnError('unsupported connection settings: ' + ', '.join(unknown))
    for k, v in params.items():
        if k != 'dbname':
            os.environ[KEYS[k]] = v
    name = params.get('dbname') or os.environ.get('PGDATABASE') or ''
    if not name:
        raise ConnError('no database named')
    return name


def redact(text):
    text = re.sub(r'(\w+://)[^/@\s]*@', r'\1***@', text or '')
    return re.sub(r'(password\s*=\s*)\S+', r'\1***', text, flags=re.I)


def run(cmd, **kw):
    """Run a client tool; on failure raise ConnError with its exit code and its last error line, redacted. Never the
    command line."""
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode:
        lines = [ln for ln in (r.stderr or '').splitlines() if ln.strip()]
        errors = [ln for ln in lines if re.search(r'(^|: )(ERROR|FATAL|error):', ln)]
        lines = errors[:1] or lines[-1:]
        raise ConnError(f'{os.path.basename(cmd[0])} failed (exit {r.returncode}): {redact(lines[0] if lines else "no message")[:300]}')
    return r.stdout


def psql(db, sql, sep='|'):
    return run(['psql', '-X', '-q', '-A', '-t', '-F', sep, '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', sql]).strip()
