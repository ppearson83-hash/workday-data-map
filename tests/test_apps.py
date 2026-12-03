"""MAP-025: the apps layer. A customer's apps stay private; the capture reads wdcli, the scan links each app to
operations and tables, and only invented sample apps reach the public site."""
import json, os, re, stat, subprocess, sys
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'appmap'))
import apps  # noqa: E402

LIST_JSON = [{"id": "alpha_app", "name": "Alpha", "type": "extend"}, {"id": "beta_app", "name": "Beta", "type": "integration"}]


def fake_wdcli(tmp_path, mode='json', fail=None):
    """A stand-in for the Workday Developer CLI: prints invented app listings."""
    p = tmp_path / 'wdcli'
    table = 'ID          NAME     TYPE\\nalpha_app   Alpha    extend\\nbeta_app    Beta     integration\\n'
    p.write_text(f'''#!{sys.executable}
import json, sys
a = sys.argv[1:]
if {fail!r} == 'signed_out':
    print('Error: not signed in. Run wdcli login.', file=sys.stderr); sys.exit(1)
if a[:2] == ['app', 'list']:
    print(json.dumps({LIST_JSON!r}) if {mode!r} == 'json' else "{table}", end='')
elif a[:2] == ['app', 'info']:
    print(json.dumps({{"id": a[2], "version": "1.0.0"}}))
elif a[:2] == ['app', 'versions']:
    print(json.dumps([{{"version": "1.0.0", "created": "2026-11-01"}}, {{"version": "1.1.0", "created": "2026-11-20"}}]))
elif a[:2] == ['app', 'builds']:
    print(json.dumps([{{"id": "b1", "build_date": "2026-11-21T10:00:00Z"}}]))
''')
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


@pytest.mark.parametrize('mode', ['json', 'table'])
def test_capture_writes_one_row_per_listed_app(tmp_path, mode):
    out = tmp_path / 'store'
    apps.main(['capture', '--out', str(out), '--wdcli', fake_wdcli(tmp_path, mode)])
    rows = json.load(open(out / 'apps.json'))
    assert [r['app_id'] for r in rows] == ['alpha_app', 'beta_app']
    assert rows[0]['kind'] == 'extend' and rows[0]['version'] == '1.1.0' and rows[0]['build_date'] == '2026-11-21'
    assert all(r['source'] == 'wdcli' and r['capture_date'] for r in rows)


def test_capture_without_wdcli_or_signed_out_writes_nothing(tmp_path):
    out = tmp_path / 'store'
    with pytest.raises(SystemExit, match='not found'):
        apps.main(['capture', '--out', str(out), '--wdcli', str(tmp_path / 'missing')])
    with pytest.raises(SystemExit, match='signed out'):
        apps.main(['capture', '--out', str(out), '--wdcli', fake_wdcli(tmp_path, fail='signed_out')])
    assert not out.exists()


def test_capture_refuses_to_write_inside_the_repository(tmp_path):
    with pytest.raises(SystemExit, match='outside the repository'):
        apps.main(['capture', '--out', os.path.join(ROOT, 'appmap', 'mine'), '--wdcli', fake_wdcli(tmp_path)])


SAMPLE = json.load(open(os.path.join(ROOT, 'appmap', 'sample_apps.json')))


def test_sample_is_current():
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'appmap', 'apps.py'), 'sample'], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert subprocess.run(['git', 'diff', '--quiet', '--', 'appmap/sample_apps.json'], cwd=ROOT).returncode == 0


def test_every_reference_resolves_or_is_listed_unresolved():
    src = os.path.join(ROOT, 'appmap', 'sample', 'source')
    found = set()
    for app in os.listdir(src):
        for base, _, files in os.walk(os.path.join(src, app)):
            for f in files:
                for i, line in enumerate(open(os.path.join(base, f), encoding='utf-8'), 1):
                    for m in apps.SOAP.finditer(line): found.add((app, f, i, f'{m.group(1)}.{m.group(2)}'))
                    for m in apps.REST.finditer(line): found.add((app, f, i, m.group(0)))
    got = {(l['app_id'], l['file'], l['line'], l['call'].split(' ', 1)[-1]) for l in SAMPLE['links'] + SAMPLE['unresolved']}
    assert got == found
    for l in SAMPLE['links']:
        assert l['source'] == 'inferred' and l['confidence'] in ('medium', 'low') and l['op']
    assert SAMPLE['unresolved'], 'the sample keeps one unresolved call to show the list'


def test_no_owner_apps_reach_the_public_site():
    pub = json.load(open(os.path.join(ROOT, 'pipeline', 'publish.json')))
    named = pub['files'] + [f'{d}/{g}' for d, gs in pub['dirs'].items() for g in gs]
    assert [f for f in named if f.split('/')[0] == 'appmap'] == ['appmap/sample_apps.json']
    assert all(a['source'] == 'sample' for a in SAMPLE['apps'])
    mcp = os.path.join(ROOT, 'mcp', 'data')
    assert not [f for f in os.listdir(mcp) if re.search(r'apps', f)] if os.path.isdir(mcp) else True
    ignored = subprocess.run(['git', 'ls-files', 'appmap'], cwd=ROOT, capture_output=True, text=True).stdout.split()
    assert not [f for f in ignored if f.endswith(('apps.json', 'apps_links.json')) and '/sample' not in f]
