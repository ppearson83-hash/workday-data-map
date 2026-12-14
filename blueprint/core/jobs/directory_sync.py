#!/usr/bin/env python3
"""HR-009 / SEC-016: deliver the core's directory messages (hire, job change, termination) to the tenant's directory
through SCIM 2.0 (RFC 7643, RFC 7644), and compare the directory with HR.

    blueprint/core/jobs/directory_sync.py run        [psql connection arguments]   deliver what is due today
    blueprint/core/jobs/directory_sync.py full-sync  [psql connection arguments]   create or update every worker's account
    blueprint/core/jobs/directory_sync.py reconcile  [psql connection arguments]   list the directory and compare

This is not a connector of its own. The integration engine's SCIM example (engine/examples/scim) supplies everything
about the data: its extract is what core_directory_extract() runs, its mapping and runtime turn each row into a SCIM
User, its validator checks the result against the spec, and its sign-off (INT-015) must be valid for the mapping in
use or nothing is sent. What is here is only the protocol: find the account by externalId, then POST or PUT it.

Environment (from the scheduler's secret store, never the repository):
    SCIM_BASE_URL            the directory's SCIM endpoint, https://... (http only for a loopback test double)
    SCIM_TOKEN               its bearer token
    CORE_JOB_DATABASE_URL    the directory-sync login's connection string (or pass psql arguments / PG* variables)
    SCIM_INTEGRATION         the engine integration folder; default engine/examples/scim

One run at a time: every mode holds the core's run lock (core_directory_lock(), a session advisory lock on a
connection kept open until the run ends) and a second instance stops with nothing sent. Two runs side by side could
each look for an account, find none, and each create it.

The database login is the registered service account's own (blueprint/core/jobs/README.md). A failed call is tried
three times, then recorded on the outbox row with its error; the row is tried again on the next run, five runs in all,
and is listed by core_integration_failures() meanwhile. The HR event is never touched. The log prints counts, HTTP
statuses and outbox ids, never a person's details, because a scheduled run's log may be public.
"""
import contextlib, json, os, shlex, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
from ie import host, signoff  # noqa: E402

USER = 'urn:ietf:params:scim:schemas:core:2.0:User'
ENTERPRISE = 'urn:ietf:params:scim:schemas:extension:enterprise:2.0:User'
RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}


class Refused(Exception):
    """Nothing was sent, and the message is safe for a public log."""


class CallFailed(Exception):
    def __init__(self, message, status=None, tries=1):
        super().__init__(message)
        self.status, self.tries = status, tries


class Db:
    """The core, through the job's four functions. `prelude` is for tests (set session authorization)."""
    def __init__(self, psql_args=(), prelude=''):
        self.args, self.prelude = list(psql_args), prelude

    def call(self, sql, *values):
        # Values travel as psql variables read from private temporary files and quoted by psql itself (:'v1'):
        # never pasted into the statement, and never on a command line (a full listing is too long for one).
        cmd = ['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=terse', *self.args, '-f', '-']
        with tempfile.TemporaryDirectory(prefix='directory_sync_') as d:
            sets = ''
            for i, v in enumerate(values, 1):
                with open(os.path.join(d, f'v{i}'), 'w', encoding='utf-8') as f:
                    f.write(v)
                sets += f"\\set v{i} `cat {shlex.quote(os.path.join(d, f'v{i}'))}`\n"
            r = subprocess.run(cmd, input=f'{self.prelude}\n{sets}{sql}\n', capture_output=True, text=True)
        if r.returncode:
            why = [l.split('ERROR:', 1)[1].strip() for l in r.stderr.splitlines() if 'ERROR:' in l and 'directory_sync:' in l]
            raise Refused(why[0][:300] if why else 'could not connect, or the database refused the call (details kept out of the log)')
        return json.loads(r.stdout)

    def lock(self):
        """Take the run lock on a connection of its own, kept open until release(). None when another run holds it."""
        cmd = ['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=terse', *self.args, '-f', '-']
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            p.stdin.write(f'{self.prelude}\nselect core_directory_lock();\n')
            p.stdin.flush()
            answer = p.stdout.readline().strip()      # psql answers and then waits on stdin: the session stays open
        except Exception:
            answer = ''
        if answer == 't':
            return RunLock(p)
        err = ''
        try:
            p.stdin.close()
            err = p.stderr.read()
            p.wait(timeout=10)
        except Exception:
            p.kill()
        if answer == 'f':
            return None
        why = [l.split('ERROR:', 1)[1].strip() for l in err.splitlines() if 'ERROR:' in l and 'directory_sync:' in l]
        raise Refused(why[0][:300] if why else 'could not connect, or the database refused the call (details kept out of the log)')

    def due(self, limit=200):
        return self.call(f'select core_directory_due({int(limit)});')

    def extract(self, external_ids=None):
        if external_ids is None:
            return self.call('select core_directory_extract(null);')
        return self.call("select core_directory_extract(array(select jsonb_array_elements_text(:'v1'::jsonb)));", json.dumps(sorted(external_ids)))

    def result(self, outbox_id, ok, result, error=None):
        return self.call(f"select core_directory_result({int(outbox_id)}, {'true' if ok else 'false'}, :'v1'::jsonb, nullif(:'v2', ''));",
                         json.dumps(result), error or '')

    def listing(self, accounts):
        return self.call("select core_directory_listing(:'v1'::jsonb);", json.dumps(accounts))


class RunLock:
    """The open connection that holds the run lock. Closing it ends the session, and the lock with it."""
    def __init__(self, process):
        self.process = process

    def release(self):
        p, self.process = self.process, None
        if p is None:
            return
        try:
            p.stdin.close()
            p.wait(timeout=10)
        except Exception:
            p.kill()
            p.wait()
        finally:
            for f in (p.stdout, p.stderr):
                try:
                    f.close()
                except Exception:
                    pass


@contextlib.contextmanager
def locked(db):
    """Hold the run lock for the block. Refused, with nothing sent, when another run holds it."""
    lock = db.lock()
    if lock is None:
        raise Refused('another directory-sync run holds the lock (one instance at a time); nothing sent')
    try:
        yield lock
    finally:
        lock.release()


class Scim:
    """The few SCIM 2.0 calls provisioning needs. Never follows a redirect (it would carry the token elsewhere)."""
    def __init__(self, base, token, tries=3, backoff=1.0, timeout=30):
        u = urllib.parse.urlsplit(base or '')
        if u.scheme not in ('https', 'http') or not u.hostname:
            raise Refused('SCIM_BASE_URL is not set to an https address')
        if u.scheme == 'http' and u.hostname not in ('127.0.0.1', 'localhost', '::1'):
            raise Refused('SCIM_BASE_URL must be https (http is accepted only for a test double on this machine)')
        if not (token or '').strip():
            raise Refused('SCIM_TOKEN is not set: the scheduler must fill it from its secret store')
        self.base, self.token, self.tries, self.backoff, self.timeout = base.rstrip('/'), token.strip(), max(1, tries), backoff, timeout
        self.loopback = u.hostname in ('127.0.0.1', 'localhost', '::1')

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        self.opener = urllib.request.build_opener(NoRedirect)

    def request(self, method, path, body=None):
        """(status, parsed body, tries). Retries what may pass (timeouts, 429, 5xx); a 4xx is the directory's answer."""
        data = None if body is None else json.dumps(body).encode('utf-8')
        last = None
        for attempt in range(1, self.tries + 1):
            req = urllib.request.Request(self.base + path, data=data, method=method, headers={
                'Authorization': f'Bearer {self.token}', 'Accept': 'application/scim+json',
                **({'Content-Type': 'application/scim+json'} if data is not None else {})})
            try:
                with self.opener.open(req, timeout=self.timeout) as r:
                    raw = r.read()
                    return r.status, (json.loads(raw) if raw else {}), attempt
            except urllib.error.HTTPError as e:
                # Only the status and the SCIM error type: the detail text can quote a name or an address.
                scim_type = ''
                try:
                    scim_type = str(json.loads(e.read() or b'{}').get('scimType') or '')[:40]
                except Exception:
                    pass
                last = CallFailed(f'{method} {path.split("?")[0].rsplit("/", 1)[0] or "/Users"} answered {e.code}'
                                  + (f' ({scim_type})' if scim_type.isidentifier() else ''), e.code, attempt)
                if e.code not in RETRY_STATUS:
                    raise last
            except Exception as e:   # connection refused, timeout, TLS: the class only
                last = CallFailed(f'{method} did not reach the directory ({type(e).__name__})', None, attempt)
            if attempt < self.tries:
                time.sleep(self.backoff * attempt)
        raise CallFailed(f'{last} after {last.tries} tries', last.status, last.tries)

    def find(self, external_id):
        q = urllib.parse.urlencode({'filter': 'externalId eq "%s"' % external_id.replace('\\', '\\\\').replace('"', '\\"')})
        status, body, tries = self.request('GET', f'/Users?{q}')
        found = body.get('Resources') or []
        if len(found) > 1:
            raise CallFailed('the directory holds more than one account with this externalId', status, tries)
        return (found[0] if found else None), tries

    def upsert(self, resource):
        """Create the account, or replace it when one already carries the externalId. Returns what happened.

        PUT replaces the whole resource (RFC 7644 3.5.1): an attribute the directory holds and the engine's mapping does
        not send is cleared by a server that follows the RFC. docs/IDENTITY.md says so; the mapping is the account.
        Someone with no account who is not employed (a rescinded hire, a no-show) gets none: nothing is created disabled.
        """
        have, tries = self.find(resource['externalId'])
        if have is None and not resource.get('active'):
            return {'action': 'none', 'status': 200, 'tries': tries, 'directory_id': None, 'external_id': resource['externalId'],
                    'user_name': None, 'active': False}
        if have is None:
            status, body, t = self.request('POST', '/Users', resource)
            action = 'created'
        else:
            status, body, t = self.request('PUT', '/Users/' + urllib.parse.quote(str(have['id']), safe=''), resource)
            action = 'updated' if resource.get('active') else 'disabled'
        return {'action': action, 'status': status, 'tries': tries + t, 'directory_id': str(body.get('id') or (have or {}).get('id') or ''),
                'external_id': resource['externalId'], 'user_name': resource.get('userName'), 'active': bool(resource.get('active'))}

    def list_all(self, page=100):
        out, start = [], 1
        while True:
            _, body, _ = self.request('GET', f'/Users?startIndex={start}&count={page}')
            got = body.get('Resources') or []
            # An entry with no id is not an account anyone can name. It is sent on with a null id (never str(None),
            # which would store an account called 'None'); the core skips it and counts it.
            out += [{'id': None if u.get('id') in (None, '') else str(u['id']), 'externalId': u.get('externalId'),
                     'userName': u.get('userName'), 'active': u.get('active', True)} for u in got if isinstance(u, dict)]
            start += len(got)
            if not got or start > int(body.get('totalResults') or 0):
                return out


class Engine:
    """The SCIM example as built by the integration engine: spec, mapping, runtime, validator and sign-off."""
    def __init__(self, folder, unsigned_test_double=False):
        self.spec, self.mapping, _ = host.load(folder)
        if self.spec.get('spec_id') != 'scim-2.0-user':
            raise Refused('the integration folder is not the engine\'s SCIM example (spec_id scim-2.0-user)')
        self.sha = signoff.mapping_sha256(self.mapping, self.spec)
        probs = signoff.check(self.mapping, signoff.load(folder), self.spec, folder)
        self.signed = not probs
        if probs and not unsigned_test_double:
            raise Refused(f'sign-off not valid ({len(probs)} problems): run python -m ie signoff (INT-015)')

    def user(self, entry):
        """One extract row as a SCIM User, or raise CallFailed naming the fields that failed validation (no values)."""
        text, rep, _, _ = host.render_checked(self.spec, self.mapping, [entry], {})
        if rep['status'] != 'pass':
            fields = ', '.join(sorted({str(i['field']) for i in rep.get('issues', [])})) or 'the record'
            raise CallFailed(f'not sent: the record does not meet the SCIM spec ({fields})'[:300])
        res = json.loads(text)[self.spec['format'].get('root', 'Resources')][0]
        return {'schemas': [USER] + ([ENTERPRISE] if ENTERPRISE in res else []), **res}


def deliver(db, scim, engine, limit=200, out=print):
    """Send every due message. Returns counts; a failure is recorded on its row and never raised."""
    due = db.due(limit)
    if not due.get('ok'):
        out(f"::warning::directory sync stopped by kill switch {due.get('switch')}: nothing sent")
        return {'stopped': True}
    rows = due['rows']
    entries = db.extract({x for r in rows for x in r['external_ids']}) if rows else []
    by_id = {e.get('external_id'): e for e in entries}
    counts = {'due': len(rows), 'sent': 0, 'failed': 0}
    for r in rows:
        entry = next((by_id[x] for x in r['external_ids'] if x in by_id), None)
        try:
            if entry is None:
                raise CallFailed('not sent: the worker has no primary employment to describe')
            res = scim.upsert(engine.user(entry))
            if r['topic'] == 'provision.account_close' and res['active']:
                res['action'] = 'kept'          # another job is still running: the account stays
            db.result(r['outbox_id'], True, res)
            counts['sent'] += 1
            counts[res['action']] = counts.get(res['action'], 0) + 1
        except CallFailed as e:
            back = db.result(r['outbox_id'], False, {'action': 'failed', 'status': e.status, 'tries': e.tries}, str(e))
            counts['failed'] += 1
            out(f"outbox {r['outbox_id']} ({r['topic']}): {e}" + ('; no more attempts' if back.get('gave_up') else ''))
    out('directory sync: ' + ', '.join(f'{k} {v}' for k, v in counts.items()))
    return counts


def full_sync(db, scim, engine, out=print):
    """Create or update every worker's account from the extract: the first load, and the repair after a long outage."""
    counts = {'workers': 0, 'failed': 0}
    for entry in db.extract(None):
        counts['workers'] += 1
        try:
            res = scim.upsert(engine.user(entry))
            counts[res['action']] = counts.get(res['action'], 0) + 1
        except CallFailed as e:
            counts['failed'] += 1
            out(f'worker {counts["workers"]}: {e}')
    out('directory full sync: ' + ', '.join(f'{k} {v}' for k, v in counts.items()))
    return counts


def reconcile(db, scim, out=print):
    r = db.listing(scim.list_all())
    if not r.get('ok'):
        out(f"::warning::directory reconciliation stopped by kill switch {r.get('switch')}")
        return {'stopped': True}
    if r.get('skipped'):
        out(f"::warning::directory reconciliation: {r['skipped']} listed entries had no usable id and were skipped")
    out(f"directory reconciliation: {r['accounts']} accounts listed, {r['account_without_employment']} active with no active "
        f"employment, {r['employment_without_account']} active employments with no account (core_directory_reconciliation())")
    return r


def main(argv=None, env=None):
    argv, env = list(sys.argv[1:] if argv is None else argv), os.environ if env is None else env
    if not argv or argv[0] not in ('run', 'full-sync', 'reconcile'):
        print(__doc__.strip().split('\n\n')[1], file=sys.stderr)
        return 2
    mode, rest = argv[0], argv[1:]
    double = '--unsigned-test-double' in rest
    rest = [a for a in rest if a != '--unsigned-test-double']
    conn = [env['CORE_JOB_DATABASE_URL']] if env.get('CORE_JOB_DATABASE_URL') else []
    try:
        scim = Scim(env.get('SCIM_BASE_URL'), env.get('SCIM_TOKEN'))
        if double and not scim.loopback:
            raise Refused('--unsigned-test-double is only for a test double on this machine')
        db = Db(conn + rest)
        engine = None if mode == 'reconcile' else Engine(
            env.get('SCIM_INTEGRATION') or os.path.join(ROOT, 'engine', 'examples', 'scim'), unsigned_test_double=double)
        with locked(db):                                  # one run at a time, whatever the mode
            if mode == 'reconcile':
                r = reconcile(db, scim)
                return 0 if r.get('stopped') or not (r['account_without_employment'] or r['employment_without_account']) else 3
            counts = deliver(db, scim, engine) if mode == 'run' else full_sync(db, scim, engine)
            return 1 if counts.get('failed') else 0
    except Refused as e:
        print(f'::error::directory sync did not run: {e}')
        return 1
    except CallFailed as e:
        print(f'::error::directory sync stopped: {e}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
