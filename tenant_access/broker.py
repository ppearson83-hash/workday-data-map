"""CONN-002 step 2: the Python client of the read broker (connections/broker.mjs) for GitHub Actions jobs. Stdlib only.

A job in the `tenant-read` environment holds no Workday secret. It asks GitHub for an OIDC token (audience
workday-data-map-broker) and sends each read to POST <base>/broker/v1/read naming a connection and its tenant pin;
the Worker makes the one Workday GET itself and passes the body back.

Rules agreed with the Security thread (2026-12-05), which tenant_access/tests/test_broker_client.py holds:
1. Nothing here prints or logs rows, arguments or Workday error text. Errors carry the HTTP status and the broker's
   own fixed error code only (the broker never forwards Workday's text).
2. The OIDC token is requested per call or reused for at most OIDC_REUSE_S (under 5 minutes), kept in memory only:
   never written to disk, GITHUB_ENV or GITHUB_OUTPUT.
3. A 401 or 403 stops the job at once with BrokerStop, without a retry. Only 502 and 503 are retried, with backoff
   and a cap; a Workday 4xx behind a 502 (workday_error) and too_large are not retried.
"""
import json
import os
import time
import urllib.error
import urllib.request

AUDIENCE = 'workday-data-map-broker'
PATH = '/broker/v1/read'
OIDC_REUSE_S = 240
TRIES = 5
BACKOFF_MAX_S = 60
NO_RETRY = {'too_large', 'rule', 'bad_request'}


class BrokerStop(Exception):
    """The broker refused the caller or the connection (401/403): the job must stop, not retry or fall back."""


class BrokerError(RuntimeError):
    """A failed read with a fixed code. `code` is the broker's error code, `status` the HTTP status."""

    def __init__(self, status, code, workday_status=None):
        self.status, self.code, self.workday_status = status, code, workday_status
        super().__init__(f'broker HTTP {status} {code}' + (f' (Workday HTTP {workday_status})' if workday_status else ''))


def _code_of(body):
    try:
        j = json.loads(body[:2000])
        code = str(j.get('error', 'unknown'))
        ws = j.get('workday_status')
        return (code if code.replace('_', '').isalnum() and len(code) <= 60 else 'unknown'), (ws if isinstance(ws, int) else None)
    except Exception:  # noqa: BLE001 - only a fixed code is ever reported
        return 'unknown', None


class Broker:
    def __init__(self, base, connection, pin, env=None, opener=None, sleep=time.sleep, clock=time.time):
        self.base, self.connection, self.pin = base.rstrip('/'), connection, pin
        self.env = os.environ if env is None else env
        self.open = opener or urllib.request.urlopen
        self.sleep, self.clock = sleep, clock
        self._oidc, self._oidc_at = None, 0.0
        self.calls = self.bytes = 0

    def _token(self):
        if self._oidc and self.clock() - self._oidc_at < OIDC_REUSE_S:
            return self._oidc
        url, bearer = self.env.get('ACTIONS_ID_TOKEN_REQUEST_URL'), self.env.get('ACTIONS_ID_TOKEN_REQUEST_TOKEN')
        if not url or not bearer:
            raise BrokerStop('no GitHub OIDC token: the job needs permissions id-token: write')
        req = urllib.request.Request(url + ('&' if '?' in url else '?') + 'audience=' + AUDIENCE,
                                     headers={'Authorization': 'bearer ' + bearer, 'Accept': 'application/json'})
        try:
            value = json.load(self.open(req, timeout=30))['value']
        except Exception:  # noqa: BLE001 - the reason may hold the request URL; say only that it failed
            raise BrokerStop('GitHub OIDC token request failed') from None
        self._oidc, self._oidc_at = value, self.clock()
        return value

    def read(self, tool, args):
        """One read through the broker. Returns Workday's body as text."""
        body = json.dumps({'connection': self.connection, 'pin': self.pin, 'tool': tool, 'args': args}).encode()
        for attempt in range(TRIES):
            req = urllib.request.Request(self.base + PATH, data=body, method='POST', headers={
                'Authorization': 'Bearer ' + self._token(), 'Content-Type': 'application/json', 'Accept': 'application/json'})
            self.calls += 1
            try:
                text = self.open(req, timeout=300).read().decode('utf-8')
                self.bytes += len(text)
                return text
            except urllib.error.HTTPError as e:
                try:
                    code, ws = _code_of(e.read().decode('utf-8', 'replace'))
                except Exception:  # noqa: BLE001
                    code, ws = 'unknown', None
                if e.code in (401, 403):
                    raise BrokerStop(f'broker refused: HTTP {e.code} {code}') from None
                retry = e.code in (502, 503) and code not in NO_RETRY and not (ws and 400 <= ws < 500 and ws != 429)
                if retry and attempt < TRIES - 1:
                    self.sleep(min(BACKOFF_MAX_S, 2 ** attempt * 2))
                    continue
                raise BrokerError(e.code, code, ws) from None
            except (urllib.error.URLError, TimeoutError, OSError):
                if attempt < TRIES - 1:
                    self.sleep(min(BACKOFF_MAX_S, 2 ** attempt * 2))
                    continue
                raise BrokerError(0, 'unreachable') from None
        raise BrokerError(0, 'unreachable')

    def read_json(self, tool, args):
        return json.loads(self.read(tool, args))
