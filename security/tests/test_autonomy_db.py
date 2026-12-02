"""SEC-006: the database copy of the autonomy policy is generated from security/autonomy and kept fresh."""
import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUT = ROOT / 'security' / 'autonomy'


def test_the_policy_sql_is_fresh():
    r = subprocess.run([sys.executable, str(AUT / 'build_policy_sql.py'), '--check'], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_every_act_command_declares_ceilings():
    ceilings = {r['command_id']: r for r in csv.DictReader(open(AUT / 'ceilings.csv', encoding='utf-8'))}
    ids = set()
    for f in (ROOT / 'mcp' / 'act' / 'commands').glob('*.mjs'):
        text = f.read_text(encoding='utf-8')
        for line in text.splitlines():
            s = line.strip()
            if s.startswith(('id: ', 'policy_id: ')):
                ids.add(s.split("'")[1])
    pol = {i for i in ids if '/' in i}
    assert pol, 'no act commands found'
    for i in sorted(pol):
        assert i in ceilings and int(ceilings[i]['max_rows']) > 0, f'{i}: add a row to security/autonomy/ceilings.csv'


def test_agents_have_a_default_ceiling():
    rows = list(csv.DictReader(open(AUT / 'agents.csv', encoding='utf-8')))
    assert any(r['agent'] == '*' for r in rows)
