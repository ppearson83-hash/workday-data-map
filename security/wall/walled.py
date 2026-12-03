#!/usr/bin/env python3
"""SEC-010: which columns are walled off from models, and a check for anything that feeds one.

The walled classes are special_category, bank and gov_id (core 0048, core_walled_class). Every column the
sensitivity register (security/sensitivity/register.csv) tags with one of them, in any area, is walled: it never goes
into an embedding, a prompt, a text-to-SQL schema or an application log.

    python3 security/wall/walled.py list                      # area.table.column, one per line
    python3 security/wall/walled.py check INPUTS.json         # exit 1 if an input names a walled column or table

An input list is JSON: a list of strings, each "table.column", "area.table.column", "map.<dataset>" (the published
map) or a file path. Names match without case, quotes or a schema in front. Every column of a table that holds a
walled column is walled, and a table the register does not know is refused (fail closed). A file path is walled when it is one of the tenant data stores (the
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


def register_tables(register=REGISTER):
    """{table} the sensitivity register knows, in any area."""
    with open(register, newline='', encoding='utf-8') as f:
        return {r['table'].lower() for r in csv.DictReader(f)}


def _ident(part):
    return part.strip().strip('"').strip().lower()


def why_walled(item, cols=None, known=None):
    """The reason an input is walled, or None. Fails closed: a name the register does not know is refused too.

    A name is matched without case or quotes and with any schema in front (public.person_identity,
    "PERSON_IDENTITY"."ID_VALUE"). Every column of a table that holds a walled column is walled, a new one or * too.
    """
    cols = walled_columns() if cols is None else cols
    known = register_tables() if known is None else known
    walled_tables = {t.lower() for _, t, _ in cols}
    s = str(item).strip()
    if '/' in s or os.path.exists(s):
        norm = os.path.realpath(s).replace(os.sep, '/') + '|' + s.replace(os.sep, '/')   # a link to a store is a store
        if any(store in norm for store in TENANT_STORES):
            return f'{s} is in a tenant data store'
        # Fails closed: a pattern or a path that is not there yet cannot be checked, and a folder is checked file by
        # file (one walled or unreadable file refuses it all).
        if any(c in s for c in '*?['):
            return f'{s} is a pattern; name the files'
        if os.path.isdir(s):
            def refuse(err):
                raise err
            seen, walk = set(), []
            try:
                for d, dirs, files in os.walk(s, followlinks=True, onerror=refuse):
                    real = os.path.realpath(d)
                    if real in seen:                       # a link back up the tree: checked already
                        dirs[:] = []
                        continue
                    seen.add(real)
                    if any(store in real.replace(os.sep, '/') for store in TENANT_STORES):
                        return f'{s} reaches a tenant data store'
                    walk.append((d, files))
            except OSError as e:
                return f'{s} cannot be listed ({e.strerror}), so it cannot be checked'
            for d, files in walk:
                for name in sorted(files):
                    if (w := why_walled(os.path.join(d, name), cols, known)):
                        return f'{s} holds {w}'
            return None
        if not os.path.isfile(s):
            return f'{s} does not exist yet, so it cannot be checked'
        try:
            with open(s, encoding='utf-8', errors='replace') as f:
                text = f.read(2_000_000)
        except OSError:
            return f'{s} cannot be read, so it cannot be checked'
        header = text.split('\n', 1)[0]
        for n in sorted(VALUE_FIELDS):
            if re.search(r'["\']\s*(%s)\s*["\']\s*:' % re.escape(n), text, re.I) \
                    or re.search(r'(^|[,;\t|])\s*"?%s"?\s*([,;\t|]|$)' % re.escape(n), header, re.I):
                return f'{s} carries the walled field {n}'
        return None
    parts = [_ident(p) for p in s.split('.') if p.strip()]
    if not parts:
        return None
    if parts[0] == 'map' and len(parts) == 2 and parts[1] not in walled_tables:
        return None                                    # the published map's own datasets (data/*.parquet), public
    # A bare name is a table; otherwise the last two parts are table and column, and anything before is a schema
    # or an area.
    table = parts[0] if len(parts) == 1 else parts[-2]
    if table in walled_tables:
        return f'{s} is in {table}, which holds walled columns' if len(parts) > 1 else f'{s} holds walled columns'
    if parts[-1] in VALUE_FIELDS:
        return f'{s} is named like a walled value ({parts[-1]})'
    if table not in known:
        return f'{s} is not in the sensitivity register, so it cannot be cleared'
    return None


def check(items, cols=None):
    cols = walled_columns() if cols is None else cols
    known = register_tables()
    return [(i, w) for i in items if (w := why_walled(i, cols, known))]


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
