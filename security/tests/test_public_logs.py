"""Public logs guard: the repository is public, so tenant details in a workflow must never reach a job log.

- MIGRATE_SETTINGS (tenant URLs, tenant, client and company ids) is read from the secret, which GitHub masks; the
  repository variable is only a fallback until it is deleted.
- Every job that uses it runs .github/scripts/mask_settings.py first, so a script printing one host or id from it
  is masked too.
- No other repository variable holds a tenant detail, and no step prints the settings.
"""
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WF = sorted((ROOT / '.github' / 'workflows').glob('*.yml'))
SAFE = '${{ secrets.MIGRATE_SETTINGS || vars.MIGRATE_SETTINGS }}'
TENANTISH = re.compile(r'vars\.([A-Z0-9_]*(TENANT|WORKDAY|BC_|COMPANY|HOST|CLIENT)[A-Z0-9_]*)')


def jobs(text):
    """{job name: [step texts]} from a workflow, by indentation (no YAML library in the pinned packages)."""
    out, job, step = {}, None, None
    in_jobs = False
    for line in text.split('\n'):
        if re.match(r'^jobs:\s*$', line):
            in_jobs = True
            continue
        if in_jobs and re.match(r'^  ([A-Za-z0-9_-]+):\s*$', line):
            job = line.strip()[:-1]
            out[job] = []
            continue
        if job and re.match(r'^      - ', line):
            out[job].append(line + '\n')
            continue
        if job and out[job] and (line.startswith('        ') or not line.strip()):
            out[job][-1] += line + '\n'
    return out


def test_settings_come_from_the_secret_first():
    for f in WF:
        for i, line in enumerate(f.read_text().split('\n'), 1):
            if 'vars.MIGRATE_SETTINGS' in line:
                assert SAFE in line, f'{f.name}:{i}: read MIGRATE_SETTINGS as {SAFE}'


def test_every_job_using_the_settings_masks_them_first():
    for f in WF:
        for job, steps in jobs(f.read_text()).items():
            uses = [i for i, s in enumerate(steps) if 'MIGRATE_SETTINGS' in s]
            if not uses:
                continue
            first = uses[0]
            assert 'mask_settings.py' in steps[first], f'{f.name} job {job}: the first step with MIGRATE_SETTINGS must be the mask step'
            assert 'if:' not in steps[first].split('run:')[0], f'{f.name} job {job}: the mask step must always run'


def test_no_step_prints_the_settings_and_no_other_variable_holds_tenant_details():
    for f in WF:
        text = f.read_text()
        assert not re.search(r'(echo|printf|cat)\b[^\n]*\$\{?MIGRATE_SETTINGS', text), f.name
        assert not re.search(r'^\s*set -x', text, re.M), f'{f.name}: set -x prints every command with its values'
        hits = [m.group(1) for m in TENANTISH.finditer(text) if m.group(1) != 'MIGRATE_SETTINGS']
        assert not hits, f'{f.name}: tenant details in repository variables {hits}: use a secret'


def test_the_mask_script_masks_every_part():
    spec = importlib.util.spec_from_file_location('mask_settings', ROOT / '.github' / 'scripts' / 'mask_settings.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    raw = ('{"WORKDAY_TENANT_URL": "https://impl.wd99.example-workday.com/acme_dev7", "WORKDAY_SERVICES_HOST": '
           '"impl-services1.wd99.example-workday.com", "BC_COMPANY_ID": "0f3c9a2e-1111-2222-3333-444455556666", '
           '"nested": {"WORKDAY_CLIENT_ID": "NzQ5ZDEyAbCd"}, "flag": true, "n": 3}')
    got = set(m.masks(raw))
    for v in ['https://impl.wd99.example-workday.com/acme_dev7', 'impl.wd99.example-workday.com', 'acme_dev7',
              'impl-services1.wd99.example-workday.com', 'impl-services1', 'example-workday',
              '0f3c9a2e-1111-2222-3333-444455556666', 'NzQ5ZDEyAbCd']:
        assert v in got, v
    assert not {'true', '3', 'com'} & got
    out = subprocess.run([sys.executable, str(ROOT / '.github' / 'scripts' / 'mask_settings.py')],
                         env={'MIGRATE_SETTINGS': raw, 'PATH': '/usr/bin:/bin'}, capture_output=True, text=True).stdout
    assert all(line.startswith('::add-mask::') for line in out.splitlines()[:-1]) and out.splitlines()[-1] == 'settings masked'
