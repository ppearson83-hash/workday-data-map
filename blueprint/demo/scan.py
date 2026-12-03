"""Scan the built demo company for real-looking personal data and tenant identifiers (AI-014).

    python3 blueprint/demo/scan.py [psql args]      e.g. python3 blueprint/demo/scan.py -d demo

Exports every table in the public and psa schemas as CSV through psql and runs the SEC-022 detector
(security/pii/detect.py) on each, with the seeds' own name lists as the fictional allow list:
  core seed and this demo:  'Demo Person <n>'            (blueprint/core/seed/seed.sql, blueprint/demo/seed.sql)
  PSA consulting practice:  FICTIONAL_GIVEN x FICTIONAL_FAMILY  (blueprint/psa/seed/seed.sql)
It also fails on any tenant identifier (TENANT_MARKERS). Exit 0 and 'no findings' when clean; the report holds the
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
NOISE = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\b[0-9a-f]{16,}\b'
                   r'|\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}(?::?\d{2})?)?', re.I)
TENANT_MARKERS = re.compile(r'(?i)myworkday\.com|workday\.com/[a-z0-9_]+/|\bwd\d+-impl|odpimpl|zjgldxrbhk|_extdev\b')


def psql(args, sql):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *args, '-c', sql], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr.strip())
    return r.stdout


def main(args):
    tables = psql(args, "select n.nspname || '.' || c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                        "where c.relkind = 'r' and n.nspname in ('public', 'psa') order by 1").split()
    findings = []
    for t in tables:
        text = psql(args, f'copy (select * from {t}) to stdout with (format csv, header)')
        if not text.count('\n') > 1:
            continue
        if TENANT_MARKERS.search(text):
            findings.append({'rule': 'tenant_identifier', 'where': t})
        clean = NOISE.sub('x', text)
        findings += [dict(f.public(), where=f.where) for f in detect.scan_text(clean, name=t, fictional=FICTIONAL)]
    for f in findings:
        print(f"{f['rule']}: {f['where']}")
    print(f'{len(tables)} tables scanned, {len(findings)} findings' if findings else f'{len(tables)} tables scanned, no findings')
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
