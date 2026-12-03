#!/usr/bin/env python3
"""SEC-010: which columns are walled off from models, and a check for anything that feeds one.

The walled classes are special_category, bank and gov_id (core 0048, core_walled_class). Every column the
sensitivity register (security/sensitivity/register.csv) tags with one of them, in any area, is walled: it never goes
into an embedding, a prompt, a text-to-SQL schema or an application log.

    python3 security/wall/walled.py list                      # area.table.column, one per line
    python3 security/wall/walled.py check INPUTS.json         # exit 1 if an input names a walled column or table

An input list is JSON: a list of strings, each "table.column", "area.table.column" or a file path. A bare table
name is walled when any of its columns is. A file path is walled when it is one of the tenant data stores (the
private capture store, the pipeline source, a staging run) or holds a walled column name as a JSON key or CSV header.
AI-007's embedding build passes its input list here before it embeds anything (its acceptance test asserts this).
"""
import csv
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REGISTER = os.path.join(ROOT, 'security', 'sensitivity', 'register.csv')
WALLED_CLASSES = ('special_category', 'bank', 'gov_id')
# Folders that hold tenant data, never embedded whatever is in them (SEC-003, SEC-035).
TENANT_STORES = ('/mnt/project-files/tenant-captures', '/mnt/project-files/pipeline-source', 'staging-run',
                 'tenant_access', 'capture/store')


def walled_columns(register=REGISTER):
    """{(area, table, column)} tagged with a walled class."""
    with open(register, newline='', encoding='utf-8') as f:
        return {(r['area'], r['table'], r['column']) for r in csv.DictReader(f) if r['sensitivity_class'] in WALLED_CLASSES}


# Field names that carry a walled value wherever they appear: a file with one of these as a JSON key or CSV column
# carries walled data. (Most walled tables also have generic columns, such as value, reason or payload, which say
# nothing on their own.)
VALUE_FIELDS = {'iban', 'sort_code', 'account_no', 'account_number', 'routing', 'bic', 'id_value', 'tax_id',
                'national_id', 'ni_number', 'nino', 'ssn', 'passport_number', 'ethnicity', 'disability',
                'gender_identity', 'pronouns', 'religion', 'sexual_orientation', 'leave_reason'}


def why_walled(item, cols=None):
    """The reason an input is walled, or None."""
    cols = walled_columns() if cols is None else cols
    tables = {t for _, t, _ in cols}
    qualified = {f'{t}.{c}' for _, t, c in cols} | {f'{a}.{t}.{c}' for a, t, c in cols}
    s = str(item).strip()
    if s in qualified:
        return f'{s} is a walled column'
    areas = {a for a, _, _ in cols}
    parts = s.split('.')
    if '/' not in s and ((len(parts) == 1 and s in tables) or (len(parts) == 2 and parts[0] in areas and parts[1] in tables)):
        return f'{s} holds walled columns'
    if '/' in s or os.path.exists(s):
        norm = s.replace(os.sep, '/')
        if any(store in norm for store in TENANT_STORES):
            return f'{s} is in a tenant data store'
        if os.path.isfile(s):
            names = VALUE_FIELDS
            with open(s, encoding='utf-8', errors='replace') as f:
                text = f.read(2_000_000)
            for n in sorted(names):
                if re.search(r'["\'](%s)["\']\s*:' % re.escape(n), text) or re.search(r'^(?:.*,)?%s(?:,.*)?$' % re.escape(n), text.split('\n', 1)[0]):
                    return f'{s} carries the walled field {n}'
    return None


def check(items, cols=None):
    cols = walled_columns() if cols is None else cols
    return [(i, w) for i in items if (w := why_walled(i, cols))]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['list']:
        for a, t, c in sorted(walled_columns()):
            print(f'{a}.{t}.{c}')
        return 0
    if len(argv) == 2 and argv[0] == 'check':
        with open(argv[1], encoding='utf-8') as f:
            items = json.load(f)
        bad = check(items)
        for i, w in bad:
            print(f'walled: {w}')
        print(f'{len(items)} input(s) checked, {len(bad)} walled')
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
