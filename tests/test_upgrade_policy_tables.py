"""The upgrade check skips exactly the tables that migrate.sh reloads from repo files (blueprint/core/policy).

blueprint/core/upgrade_check.sh fails when an upgrade changes the rows of a core table, except POLICY_TABLES:
those are written only by the policy loaders, which migrate.sh runs on every build from security/autonomy and
security/sensitivity/register.csv. This keeps the list equal to the tables those loaders write, so a new loader
table is not compared by mistake and a migration table is never skipped.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / 'blueprint/core/migrations'


def loader_tables():
    policy = ' '.join(p.read_text() for p in (ROOT / 'blueprint/core/policy').glob('*.sql'))
    loaders = set(re.findall(r'\b(core_load_\w+)\(', policy))
    assert loaders, 'no policy loaders found'
    latest = {}  # the last definition of each loader across the migrations, as the database ends up with it
    for f in sorted(MIGRATIONS.glob('*.sql')):
        src = f.read_text()
        for name in loaders:
            for m in re.finditer(rf'create (?:or replace )?function {name}\(.*?(\$\w*\$)(.*?)\1', src, re.S | re.I):
                latest[name] = m.group(2)
    assert set(latest) == loaders, f'loader not defined in a migration: {loaders - set(latest)}'
    tables = set()
    for body in latest.values():
        body = re.sub(r'--[^\n]*', '', body)
        tables |= set(re.findall(r'(?:delete from|insert into|truncate)\s+(\w+)', body, re.I))
        tables |= set(re.findall(r'(?<!do )\bupdate\s+(\w+)\s+set\b', body, re.I))
    return tables


def test_policy_tables_match_the_loaders():
    script = (ROOT / 'blueprint/core/upgrade_check.sh').read_text()
    listed = set(re.search(r'POLICY_TABLES="([^"]*)"', script).group(1).split())
    assert listed == loader_tables()
