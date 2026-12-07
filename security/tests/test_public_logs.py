"""Public logs guard: the repository is public, so tenant details in a workflow must never reach a job log.

- MIGRATE_SETTINGS (tenant URLs, tenant, client and company ids) is read from the secret only, which GitHub masks;
  a missing secret fails the mask step, so the job stops.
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
SAFE = '${{ secrets.MIGRATE_SETTINGS }}'
TENANTISH = re.compile(r'vars\.([A-Z0-9_]*(TENANT|WORKDAY|WD_|BC_|COMPANY|HOST|CLIENT|URL|ENDPOINT|DYNAMICS)[A-Z0-9_]*)')


def jobs(text):
    """{job name: (job header text, [step texts])} from a workflow, by indentation (no YAML library in the pinned
    packages). Steps are the list items under a job's steps: key, at whatever indent they are written."""
    out, job, step_indent, in_jobs = {}, None, None, False
    for line in text.split('\n'):
        if re.match(r'^jobs:\s*$', line):
            in_jobs = True
            continue
        if re.match(r'^\S', line):
            in_jobs, job = False, None
            continue
        if in_jobs and re.match(r'^  ([A-Za-z0-9_-]+):\s*$', line):
            job, step_indent = line.strip()[:-1], None
            out[job] = ['', []]
            continue
        if not job:
            continue
        if re.match(r'^    steps:\s*$', line):
            step_indent = 0
            continue
        m = re.match(r'^(\s*)- ', line)
        if step_indent is not None and m and (step_indent == 0 or len(m.group(1)) == step_indent):
            step_indent = len(m.group(1))
            out[job][1].append(line + '\n')
        elif step_indent and out[job][1] and (not line.strip() or len(line) - len(line.lstrip()) > step_indent):
            out[job][1][-1] += line + '\n'
        else:
            out[job][0] += line + '\n'
    return out


def condition(step):
    m = re.search(r'^\s*if:\s*(.*)$', step.split('run:')[0], re.M)
    return m.group(1) if m else ''


def test_settings_come_from_the_secret_only():
    """GitHub prints a step's env values in its log header before any mask exists; only a secret is masked there."""
    for f in WF:
        text = f.read_text()
        assert 'vars.MIGRATE_SETTINGS' not in text, f'{f.name}: read MIGRATE_SETTINGS from the secret only'
        for i, line in enumerate(text.split('\n'), 1):
            if re.search(r'^\s*MIGRATE_SETTINGS:', line):
                assert SAFE in line, f'{f.name}:{i}: set MIGRATE_SETTINGS to {SAFE}'


def test_settings_are_given_to_steps_only():
    """A workflow- or job-level env would reach steps that run before the mask step."""
    for f in WF:
        text = f.read_text()
        before_jobs = text.split('\njobs:', 1)[0]
        assert 'MIGRATE_SETTINGS' not in before_jobs, f'{f.name}: MIGRATE_SETTINGS at workflow level'
        for job, (header, _) in jobs(text).items():
            assert 'MIGRATE_SETTINGS' not in header, f'{f.name} job {job}: MIGRATE_SETTINGS outside a step'


def test_every_job_using_the_settings_masks_them_first():
    for f in WF:
        for job, (_, steps) in jobs(f.read_text()).items():
            uses = [i for i, s in enumerate(steps) if 'MIGRATE_SETTINGS' in s]
            if not uses:
                continue
            mask = steps[uses[0]]
            assert 'mask_settings.py' in mask, f'{f.name} job {job}: the first step with MIGRATE_SETTINGS must be the mask step'
            assert re.search(r'^\s*id:\s*mask\s*$', mask, re.M), f'{f.name} job {job}: give the mask step id: mask'
            assert condition(mask) == '${{ !cancelled() }}', f'{f.name} job {job}: the mask step must run with if: ${{{{ !cancelled() }}}}'
            assert all('checkout@' in s or 'uses:' in s.split('\n')[0] and 'run:' not in s for s in steps[:uses[0]]), \
                f'{f.name} job {job}: only actions (checkout) may run before the mask step'
            for s in steps[uses[0] + 1:]:
                c = condition(s)
                if 'MIGRATE_SETTINGS' in s and re.search(r'always\(\)|cancelled\(\)|failure\(\)', c):
                    assert "steps.mask.outcome == 'success'" in c, \
                        f'{f.name} job {job}: a step that runs after a failure must also need steps.mask.outcome == \'success\''


def test_no_step_prints_the_settings_and_no_other_variable_holds_tenant_details():
    for f in WF:
        text = f.read_text()
        assert not re.search(r'(echo|printf|cat)\b[^\n]*\$\{?MIGRATE_SETTINGS', text), f.name
        assert not re.search(r'^\s*set -x', text, re.M), f'{f.name}: set -x prints every command with its values'
        assert not re.search(r'toJSON\(\s*(vars|secrets|env)\s*\)', text), f'{f.name}: toJSON of vars, secrets or env prints them'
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
    more = set(m.masks('{"a": "https://Impl.WD99.Example-Workday.com/ccx/acme_dev7?tenant=acme_q1#f", '
                       '"b": "host9.example.com/ccx/tenant_x", "c": "first line\\nsecond-line", "d": "acme%25x"}'))
    for v in ['Impl.WD99.Example-Workday.com', 'impl.wd99.example-workday.com', 'acme_q1', 'tenant_x', 'host9',
              'second-line', 'first line', 'acme%25x']:
        assert v in more, v
    assert 'tenant' not in more
    assert m.escape('acme%25x\nz') == 'acme%2525x%0Az'
    out = subprocess.run([sys.executable, str(ROOT / '.github' / 'scripts' / 'mask_settings.py')],
                         env={'MIGRATE_SETTINGS': raw, 'PATH': '/usr/bin:/bin'}, capture_output=True, text=True).stdout
    assert all(line.startswith('::add-mask::') for line in out.splitlines()[:-1]) and out.splitlines()[-1] == 'settings masked'


def test_tenant_settings_kept_as_own_secrets_are_masked_too():
    """Settings kept outside MIGRATE_SETTINGS (mask_settings.EXTRA) are fed to the mask step wherever a step uses them,
    and their hosts, labels and list items are masked like the ones in the JSON."""
    spec = importlib.util.spec_from_file_location('mask_settings', ROOT / '.github' / 'scripts' / 'mask_settings.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for f in sorted((ROOT / '.github' / 'workflows').glob('*.yml')):
        text = f.read_text()
        for name in m.EXTRA:
            if f'secrets.{name}' not in text:
                continue
            mask = text.split('mask_settings.py')[0].rsplit('- name:', 1)[-1]
            assert f'{name}: ${{{{ secrets.{name} }}}}' in mask, f'{f.name}: give {name} to the mask step too'
    env = {'MIGRATE_SETTINGS': '{"x": "unrelated-value"}', 'PATH': '/usr/bin:/bin',
           'SF_LOGIN_URL': 'https://acme-dev-ed.develop.my.salesforce.com',
           'SF_ALLOWED_HOSTS': 'login.salesforce.com,acme-dev-ed.develop.my.salesforce.com',
           'SCIM_BASE_URL': 'https://acme-tenant.scim.example/scim/v2', 'SCIM_ALLOWED_HOSTS': 'acme-tenant.scim.example',
           'SN_INSTANCE_URL': 'https://acme-sn.service-now.example', 'SN_ALLOWED_HOSTS': 'acme-sn.service-now.example',
           'SN_CLIENT_ID': 'a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6'}
    out = subprocess.run([sys.executable, str(ROOT / '.github' / 'scripts' / 'mask_settings.py')],
                         env=env, capture_output=True, text=True).stdout
    for v in ['acme-dev-ed', 'acme-dev-ed.develop.my.salesforce.com', 'login.salesforce.com', 'acme-tenant.scim.example', 'acme-tenant',
              'acme-sn.service-now.example', 'acme-sn', 'a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6']:
        assert f'::add-mask::{v}' in out.splitlines(), v


def test_migration_results_are_sealed_wherever_they_run():
    """INT-044: every workflow job that runs the migration CLI with the settings writes its result for sealing and
    seals it, so only the scrubbed copy (statuses, codes, size bands) reaches the public log."""
    found = 0
    for wf in WF:
        for name, (_, steps) in jobs(wf.read_text()).items():
            # Either credential marks a live run, so a step that renames the settings variable is still held.
            runs = [s for s in steps if 'migrate/cli.mjs' in s and (SAFE in s or 'secrets.WORKDAY_REFRESH_TOKEN' in s)]
            if not runs:
                continue
            found += 1
            for s in runs:
                m = re.search(r'^\s*MIGRATE_SEAL_DIR:\s*(\S.*?)\s*$', s, re.M)
                assert m and m.group(1).strip('\'"'), f'{wf.name} {name}: runs the migration without a MIGRATE_SEAL_DIR'
                assert 'out' in m.group(1), f'{wf.name} {name}: MIGRATE_SEAL_DIR must be the out folder the Seal step seals'
            seal = [s for s in steps if 'timeline/seal.sh' in s]
            assert seal and 'always()' in condition(seal[0]), f'{wf.name} {name}: no Seal step that runs always()'
    assert found >= 2   # migrate-run (request runs) and migrate-sync (the manual whole run)
