"""Scan the built demo company for real-looking personal data and tenant identifiers (AI-014).

    python3 blueprint/demo/scan.py [psql args]      e.g. python3 blueprint/demo/scan.py -d demo

Exports every table in the public and psa schemas as CSV through psql and runs the SEC-022 detector
(security/pii/detect.py) on each, with the seeds' own name lists as the fictional allow list:
  core seed and this demo:  'Demo Person <n>'            (blueprint/core/seed/seed.sql, blueprint/demo/seed.sql)
  PSA consulting practice:  FICTIONAL_GIVEN x FICTIONAL_FAMILY  (blueprint/psa/seed/seed.sql)
It also fails on any tenant identifier (TENANT_MARKERS) and any Luhn-valid card number. Every schema is scanned
except the Postgres system ones. Exit 0 and 'no findings' when clean; the report holds the
rule and the table only, never a value.
"""
import os, re, subprocess, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'security', 'pii'))
import detect  # noqa: E402

FICTIONAL_GIVEN = ['Alex', 'Bea', 'Cal', 'Dee', 'Eli', 'Fay', 'Gus', 'Hal', 'Ivy', 'Jo', 'Kit', 'Lou']
FICTIONAL_FAMILY = ['Archer', 'Brook', 'Carter', 'Dale', 'Ellis']
FICTIONAL = {'Demo', 'Person'} | set(FICTIONAL_GIVEN) | set(FICTIONAL_FAMILY)
# Workday host and tenant name patterns, and the demo tenant's own markers, none of which may appear in a seed
# Machine values that look like bank details to the detector: uuids, hashes, timestamps, numeric ranges
NOISE = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\b(?=[0-9a-f]*[a-f])[0-9a-f]{16,}\b'
                   r'|\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}(?::?\d{2})?)?', re.I)
TENANT_MARKERS = re.compile(r'(?i)myworkday\.com|workday\.com/[a-z0-9_]+/|\bwd\d+-impl|odpimpl|zjgldxrbhk|_extdev\b')


CARD = re.compile(r'(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)')


def luhn(raw):
    """A 13 to 19 digit number whose Luhn check digit is valid: a payment card number."""
    d = [int(c) for c in raw if c.isdigit()]
    if not 13 <= len(d) <= 19 or len(set(d)) == 1:
        return False
    total = sum(x if i % 2 == 0 else (x * 2 - 9 if x * 2 > 9 else x * 2) for i, x in enumerate(reversed(d)))
    return total % 10 == 0


def psql(args, sql):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *args, '-c', sql], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr.strip())
    return r.stdout


def main(args):
    tables = psql(args, "select n.nspname || '.' || c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                        "where c.relkind = 'r' and n.nspname not in ('pg_catalog', 'information_schema', 'pg_toast') "
                        "and n.nspname not like 'pg\\_temp%' order by 1").split()
    findings = []
    for t in tables:
        text = psql(args, f'copy (select * from {t}) to stdout with (format csv, header)')
        if not text.count('\n') > 1:
            continue
        if TENANT_MARKERS.search(text):
            findings.append({'rule': 'tenant_identifier', 'where': t})
        clean = NOISE.sub('x', text)
        if any(luhn(m.group(0)) for m in CARD.finditer(clean)):
            findings.append({'rule': 'card_number', 'where': t})
        findings += [dict(f.public(), where=f.where) for f in detect.scan_text(clean, name=t, fictional=FICTIONAL)]
    for f in findings:
        print(f"{f['rule']}: {f['where']}")
    print(f'{len(tables)} tables scanned, {len(findings)} findings' if findings else f'{len(tables)} tables scanned, no findings')
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
