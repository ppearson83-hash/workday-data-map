#!/usr/bin/env python3
"""Mask every tenant detail in MIGRATE_SETTINGS for the rest of a GitHub Actions job (public logs guard).

The repository is public, so its Actions logs are too. A secret is masked only as a whole string, and a script that
prints one host or tenant name from it would still show that part. This prints an ::add-mask:: command for every
string in the settings, and for the host, each path segment and each label of every URL in it, so none of them can
appear in a later step's log. It prints nothing else. Run it as the first step of every job that uses the settings
(security/tests/test_public_logs.py checks this).
"""
import json
import os
import re
import sys
from urllib.parse import urlsplit

MIN = 4  # shorter strings ("true", "v1") would mask ordinary words all over the log


def values(v):
    if isinstance(v, dict):
        for k, x in v.items():
            yield from values(x)
    elif isinstance(v, list):
        for x in v:
            yield from values(x)
    elif isinstance(v, (str, int, float)) and not isinstance(v, bool):
        s = str(v).strip()
        if s:
            yield s
            if '://' in s:
                u = urlsplit(s)
                if u.hostname:
                    yield u.hostname
                    yield from (p for p in u.hostname.split('.') if p not in ('com', 'net', 'www'))
                yield from (p for p in u.path.split('/') if p)
            elif re.fullmatch(r'[A-Za-z0-9.-]+\.[A-Za-z]{2,}', s):
                yield from (p for p in s.split('.') if p not in ('com', 'net', 'www'))


def masks(raw):
    try:
        data = json.loads(raw)
    except ValueError:
        data = raw
    return sorted({v for v in values(data) if len(v) >= MIN and '\n' not in v}, key=len, reverse=True)


def main():
    raw = os.environ.get('MIGRATE_SETTINGS', '')
    if not raw:
        print('no settings to mask')
        return 0
    for v in masks(raw):
        print(f'::add-mask::{v}')
    print('settings masked')
    return 0


if __name__ == '__main__':
    sys.exit(main())
