"""The upgrade check skips exactly the tables that migrate.sh reloads from repo files (blueprint/core/policy).

blueprint/core/upgrade_compare.sh (used by upgrade_check.sh and supabase/check.sh) fails when an upgrade changes the
rows of a core table, except POLICY_TABLES:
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
    script = (ROOT / 'blueprint/core/upgrade_compare.sh').read_text()
    listed = set(re.search(r'POLICY_TABLES="([^"]*)"', script).group(1).split())
    assert listed == loader_tables()


def test_both_upgrade_checks_use_the_shared_comparison():
    for p in ['blueprint/core/upgrade_check.sh', 'blueprint/core/supabase/check.sh']:
        src = (ROOT / p).read_text()
        assert 'blueprint/core/upgrade_compare.sh' in src, p
        assert 'join -a1 -a2' not in src and 'upgrade_growth.csv 2>' not in src, f'{p} carries its own copy of the comparison'


def test_shared_comparison_tags_and_exit(tmp_path):
    import subprocess
    before, after = tmp_path / 'b', tmp_path / 'a'
    before.write_text('catalog_column_class 10\nemployment 5\nperson 3\n')

    def run(after_text, migs=''):
        after.write_text(after_text)
        r = subprocess.run([str(ROOT / 'blueprint/core/upgrade_compare.sh'), str(before), str(after), migs], cwd=tmp_path,
                           capture_output=True, text=True)
        return r.returncode, r.stdout

    code, out = run('catalog_column_class 12\nemployment 5\nnew_table 4\nperson 3\n')
    assert code == 0 and 'catalog_column_class 10 12   policy' in out and 'CHANGED' not in out
    code, out = run('catalog_column_class 10\nemployment 4\nperson 3\n')
    assert code == 1 and 'employment 5 4   CHANGED' in out
    # growth declared by a new migration in upgrade_growth.csv (0022 declares event_log)
    before.write_text('event_log 5\n')
    code, out = run('event_log 9\n', '0022_person_detail_events.sql')
    assert code == 0 and 'event_log 5 9   grew (upgrade_growth.csv)' in out
    code, out = run('event_log 9\n')
    assert code == 1 and 'CHANGED' in out
    code, _ = run('b 1\na 2\n')
    assert code == 2  # unsorted input is an input error, not a row change
