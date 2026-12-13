#!/usr/bin/env python3
"""SEC-032, SEC-034: check a request handed over from a branch run before main's code reads it.

Usage: handoff.py <kind> <handoff dir>, kind tenantbuild, capture, migrate or assessment-pull. Prints `file=<path>` for $GITHUB_OUTPUT,
or exits 1 with a reason that never quotes the file. The request is data: one JSON object, small, with the fields its
runner knows, and a file name that matches the request pattern. Everything else is checked by main's runner code.
The request is copied to <kind's request folder>/<name> beside the handoff folder (main's checkout), and refused when
that name is already on main, because a request on main has already run.
"""
import json
import re
import sys
from pathlib import Path

NAME = re.compile(r'^[0-9]{4}-[a-z0-9-]+\.json$')
PLAIN = re.compile(r'[A-Za-z0-9_-]{1,64}')


def _tenantbuild(req):
    if req.get('command') not in {'discover', 'plan', 'apply', 'dryrun'}:
        raise ValueError('the request must be a JSON object with command discover, plan, apply or dryrun')
    if req.get('command') == 'dryrun' and (req.get('apply') or not re.fullmatch(r'[a-z][a-z_-]{0,40}', str(req.get('solution', '')))):
        raise ValueError('a dryrun names a solution folder and never applies')
    if not re.fullmatch(r'[0-9a-f]{12}', str(req.get('tenant', ''))):
        raise ValueError('the request needs the tenant fingerprint (12 hex characters)')
    _items(req, required=False)


def _broker(req):
    """CONN-002: a request that reads through the broker names a connection and its tenant pin, never the tenant."""
    if 'connection' in req or 'pin' in req:
        if not re.fullmatch(r'c_[a-f0-9]{12}', str(req.get('connection', ''))) or not re.fullmatch(r'tp_[A-Za-z0-9_-]{22}', str(req.get('pin', ''))):
            raise ValueError('a broker request needs both connection (c_ and 12 hex) and pin (tp_ and 22 characters)')


def _capture(req):
    _items(req, required=True)
    _broker(req)
    for it in req['items']:
        # bulk.py builds customreport2/<tenant>/<owner>/<report> from this, so it must stay one owner and one report.
        # The owner may be the placeholder {{tenant:report_owner}} (TB-009), which bulk.py fills from a secret so the
        # owner's user name never sits in the public repository.
        if 'report' in it and not re.fullmatch(r'(\{\{tenant:report_owner\}\}|[A-Za-z0-9_.-]{1,80})/[A-Za-z0-9_-]{1,120}', str(it['report'])) \
                or '..' in str(it.get('report', '')):
            raise ValueError('a report must be <owner>/<report name> (letters, digits, _ . -)')


def _migrate(req):
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,40}', str(req.get('command', ''))):
        raise ValueError('the request needs a command (lower-case letters, digits and -)')
    if not isinstance(req.get('args', {}), dict):
        raise ValueError('args must be a JSON object')


def _assessment_pull(req):
    # ASM-023: the request only picks a run file template that main already holds (assessment/connector/demo/<name>.json)
    # and may say why. Packs, tenant, reads and dates are main's, so a branch cannot widen what is read.
    # CONN-004: it may also name a connection and its tenant pin, to read through the broker (no Workday secret).
    if set(req) - {'template', 'reason', 'connection', 'pin'}:
        raise ValueError('the request may hold only template, reason, connection and pin')
    _broker(req)
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,40}', str(req.get('template', ''))):
        raise ValueError('the request needs a template name (lower-case letters, digits and -)')
    if not isinstance(req.get('reason', ''), str) or len(req.get('reason', '')) > 300:
        raise ValueError('reason must be text of at most 300 characters')


def _items(req, required):
    items = req.get('items')
    if required and not (isinstance(items, list) and items):
        raise ValueError('the request needs a list of items')
    for it in items or []:
        if not isinstance(it, dict) or not PLAIN.fullmatch(str(it.get('name', ''))):
            raise ValueError('each item needs a plain name (letters, digits, _ and -)')


KINDS = {   # kind: (request folder on main, largest request in bytes, shape check)
    'tenantbuild': ('tenantbuild/requests', 65536, _tenantbuild),
    'capture': ('capture/requests', 262144, _capture),
    'migrate': ('migrate/requests', 65536, _migrate),
    'assessment-pull': ('assessment/pull_requests', 4096, _assessment_pull),
}


def check(handoff, kind='tenantbuild'):
    folder, max_bytes, shape = KINDS[kind]
    d = Path(handoff)
    files = sorted(p.name for p in d.iterdir()) if d.is_dir() else []
    if files != ['name.txt', 'request.json']:
        raise ValueError('the handoff must hold exactly request.json and name.txt')
    for p in d.iterdir():
        if p.is_symlink() or not p.is_file():
            raise ValueError('the handoff holds a link or a folder')
    name = (d / 'name.txt').read_text().strip()
    if not NAME.match(name):
        raise ValueError('bad request file name')
    raw = (d / 'request.json').read_bytes()
    if len(raw) > max_bytes:
        raise ValueError('the request is too large')
    req = json.loads(raw.decode('utf-8'))
    if not isinstance(req, dict):
        raise ValueError('the request must be a JSON object')
    shape(req)
    target = d.parent / folder / name
    if target.exists():
        raise ValueError('a request with this name is already on main, so it has run')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    return f'{folder}/{name}'


def main(argv):
    if len(argv) != 3 or argv[1] not in KINDS:
        print(f'usage: handoff.py {{{",".join(KINDS)}}} <handoff dir>', file=sys.stderr)
        return 2
    try:
        f = check(argv[2], argv[1])
        print(f'file={f}')
        if argv[1] in ('capture', 'assessment-pull'):  # which job may run it: the broker (tenant-read, no secrets) or the legacy secrets job
            req = json.loads((Path(argv[2]).parent / f).read_text())
            print(f"mode={'broker' if 'connection' in req else 'legacy'}")
            print(f'name={Path(f).name}')  # the checked name (NAME pattern), never the handed-over file's raw text
    except (ValueError, UnicodeDecodeError, OSError) as e:
        print(f'refused: {e if isinstance(e, ValueError) else type(e).__name__}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
