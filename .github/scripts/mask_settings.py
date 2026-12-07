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

# MIGRATION RULE MIG-14 (migrate/PLAYBOOK.md)
MIN = 4  # shorter strings ("true", "v1") would mask ordinary words all over the log


SKIP = {'com', 'net', 'org', 'www', 'http', 'https'}


def parts(s):
    """The string, each line of it, and for anything shaped like a URL or host: the host as written and lower-cased,
    its labels, its path segments, and its query and fragment values."""
    lines = [x.strip() for x in s.replace('\r', '\n').split('\n')]
    # A comma-separated list (SF_ALLOWED_HOSTS, MIGRATE_ALLOWED_ENVIRONMENTS) is masked whole and item by item.
    lines += [p.strip() for x in lines if ',' in x for p in x.split(',')]
    for line in lines:
        if not line:
            continue
        yield line
        url = line if '://' in line else ('//' + line if re.match(r'^[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?::\d+)?(?:[/?#]|$)', line) else None)
        if url is None:
            continue
        u = urlsplit(url)
        host = u.netloc.rsplit('@', 1)[-1].split(':')[0]
        if host:
            yield host
            yield host.lower()
            for label in host.split('.'):
                if label.lower() not in SKIP:
                    yield label
        yield from (seg for seg in u.path.split('/') if seg)
        for q in (u.query, u.fragment):
            for pair in re.split(r'[&;]', q):
                value = pair.split('=', 1)[-1]  # the value only: a key like 'tenant' is an ordinary word
                if value:
                    yield value


def values(v):
    if isinstance(v, dict):
        for x in v.values():
            yield from values(x)
    elif isinstance(v, list):
        for x in v:
            yield from values(x)
    elif isinstance(v, (str, int, float)) and not isinstance(v, bool):
        yield from parts(str(v))


def escape(v):
    """The runner decodes %25, %0D and %0A in command data, so encode them to mask the literal string."""
    return v.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')


def masks(raw):
    try:
        data = json.loads(raw)
    except ValueError:
        data = raw
    return sorted({v for v in values(data) if len(v) >= MIN}, key=len, reverse=True)


# Tenant settings kept as secrets of their own (a secret can't be read back to edit the JSON). Give them to the
# mask step too, so their hosts, labels and list items are masked like the ones inside MIGRATE_SETTINGS.
EXTRA = ('SF_LOGIN_URL', 'SF_ALLOWED_HOSTS', 'SF_CLIENT_ID', 'WORKDAY_REPORT_OWNER', 'SCIM_BASE_URL', 'SCIM_ALLOWED_HOSTS',
         'SN_INSTANCE_URL', 'SN_ALLOWED_HOSTS', 'SN_CLIENT_ID')


def main():
    raw = os.environ.get('MIGRATE_SETTINGS', '')
    if not raw:
        print('::error::the MIGRATE_SETTINGS secret is missing or empty: set it under Settings, Secrets and variables, Actions')
        return 1
    found = set(masks(raw))
    for name in EXTRA:
        found |= {v for v in parts(os.environ.get(name, '')) if len(v) >= MIN}
    for v in sorted(found, key=len, reverse=True):
        print(f'::add-mask::{escape(v)}')
    print('settings masked')
    return 0


if __name__ == '__main__':
    sys.exit(main())
