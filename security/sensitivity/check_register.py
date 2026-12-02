"""SEC-004: every column of the shared target schema has exactly one sensitivity class.

Fails (exit 1, naming each column) when a column in blueprint/core/migrations, blueprint/hr, blueprint/finance or
blueprint/psa has no row in security/sensitivity/register.csv, has more than one row, names an unknown class, or
when the register lists a column the schema no longer has. Also checks the Workday domain crosswalk
(domain_classes.csv): one class per domain, a valid source, every HR domain, every PSA-relevant domain and every
Finance domain covered, and the HR knowledge base's medical/special-category domains all special_category.

Run: python security/sensitivity/check_register.py   (CI runs it through pytest, security/tests/)
"""
from __future__ import annotations

import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import columns as C  # noqa: E402

ROOT = C.ROOT
HERE = Path(__file__).resolve().parent
CLASSES = ['public', 'internal', 'contact', 'employment', 'statutory', 'compensation', 'bank', 'special_category', 'gov_id']
SOURCES = {'catalog', 'workday_docs', 'tenant', 'inferred'}


def read(p: Path) -> list[dict]:
    with p.open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def check_columns(register: Path = HERE / 'register.csv', extra: list[Path] | None = None) -> list[str]:
    errs = []
    reg = read(register)
    keys = Counter((r['area'], r['table'], r['column']) for r in reg)
    for k, n in keys.items():
        if n > 1:
            errs.append(f'{k[0]}.{k[1]}.{k[2]}: tagged {n} times in register.csv (exactly one class allowed)')
    for r in reg:
        if r['sensitivity_class'] not in CLASSES:
            errs.append(f'{r["area"]}.{r["table"]}.{r["column"]}: unknown class "{r["sensitivity_class"]}" (one of {", ".join(CLASSES)})')
    schema = [(a, t, c) for a, _f, t, c in C.all_columns(extra=extra)]
    for a, t, c in schema:
        if (a, t, c) not in keys:
            errs.append(f'{a}.{t}.{c}: column has no sensitivity class; add a row to security/sensitivity/register.csv')
    for k in sorted(set(keys) - set(schema)):
        errs.append(f'{k[0]}.{k[1]}.{k[2]}: in register.csv but not in the schema any more; remove the row')
    return errs


def check_domains() -> list[str]:
    errs = []
    rows = read(HERE / 'domain_classes.csv')
    n = Counter((r['kb'], r['domain']) for r in rows)
    errs += [f'domain {k[0]}/{k[1]}: listed {v} times' for k, v in n.items() if v > 1]
    for r in rows:
        if r['sensitivity_class'] not in CLASSES:
            errs.append(f'domain {r["kb"]}/{r["domain"]}: unknown class "{r["sensitivity_class"]}"')
        if r['source'] not in SOURCES:
            errs.append(f'domain {r["kb"]}/{r["domain"]}: source must be one of {sorted(SOURCES)}')
    want = {('hr', r['domain']) for r in read(ROOT / 'kb/snapshot/hr/data/security_domains_hr.csv')}
    want |= {('psa', r['domain_id']) for r in read(ROOT / 'kb/snapshot/psa/security/domains.csv') if r['psa_relevant'] == 'yes'}
    want |= {('finance', r['domain_id']) for r in read(ROOT / 'kb/snapshot/finance/security/domains.csv')}
    errs += [f'domain {k[0]}/{k[1]}: no class' for k in sorted(want - set(n))]
    cls = {(r['kb'], r['domain']): r['sensitivity_class'] for r in rows}
    by_name: dict = {}
    for r in rows:
        by_name.setdefault(r['domain'], set()).add(r['sensitivity_class'])
    errs += [f'domain {d}: different classes in different KBs ({", ".join(sorted(c))})' for d, c in sorted(by_name.items()) if len(c) > 1]
    for r in read(ROOT / 'kb/snapshot/hr/data/security_domains_hr.csv'):
        if r['sensitivity'] == 'medical/special-category' and cls.get(('hr', r['domain'])) != 'special_category':
            errs.append(f'domain hr/{r["domain"]}: medical/special-category in the HR KB, so it must be special_category')
    return errs


def main() -> int:
    errs = check_columns() + check_domains()
    for e in errs:
        print('ERROR', e)
    if errs:
        return 1
    reg = read(HERE / 'register.csv')
    print(f'sensitivity register OK: {len(reg)} columns, 0 untagged, 0 multiply tagged;',
          ', '.join(f'{k} {v}' for k, v in Counter(r['sensitivity_class'] for r in reg).most_common()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
