#!/usr/bin/env python3
"""SEC-032: check a Tenant Build request handed over from a branch run before main's code reads it.

Usage: tb_request.py <handoff dir>. Prints `file=<path>` for $GITHUB_OUTPUT, or exits 1 with a reason that never
quotes the file. The request is data: one JSON object, small, with the fields the client knows, and a file name that
matches the request pattern. Everything else (fingerprint, operations, apply) is checked by main's tenantbuild client.
"""
import json
import re
import sys
from pathlib import Path

NAME = re.compile(r'^[0-9]{4}-[a-z0-9-]+\.json$')
COMMANDS = {'discover', 'plan', 'apply'}
MAX_BYTES = 65536


def check(handoff):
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
    if len(raw) > MAX_BYTES:
        raise ValueError('the request is too large')
    req = json.loads(raw.decode('utf-8'))
    if not isinstance(req, dict) or req.get('command') not in COMMANDS:
        raise ValueError('the request must be a JSON object with command discover, plan or apply')
    if not re.fullmatch(r'[0-9a-f]{12}', str(req.get('tenant', ''))):
        raise ValueError('the request needs the tenant fingerprint (12 hex characters)')
    for it in req.get('items') or []:
        if not isinstance(it, dict) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', str(it.get('name', ''))):
            raise ValueError('each item needs a plain name (letters, digits, _ and -)')
    target = d.parent / 'tenantbuild' / 'requests' / name
    if target.exists():
        raise ValueError('a request with this name is already on main, so it has run')
    target.write_bytes(raw)
    return f'tenantbuild/requests/{name}'


def main(argv):
    try:
        print(f'file={check(argv[1])}')
    except (ValueError, UnicodeDecodeError, OSError) as e:
        print(f'refused: {e if isinstance(e, ValueError) else type(e).__name__}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
