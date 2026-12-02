"""MAP-040: the map's underground (underground/routes.json) is up to date, ordered by how open the access is,
and keeps the implementer-only catalogue at counts and table names (no component names)."""
import json, os, subprocess, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
ROUTES = json.load(open(os.path.join(ROOT, 'underground', 'routes.json'), encoding='utf-8'))
SUMMARY = json.load(open(os.path.join(ROOT, 'underground', 'implementer_summary.json'), encoding='utf-8'))


def test_routes_json_is_up_to_date():
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'underground', 'build.py'), '--check'], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_levels_run_from_most_open_to_implementer_only():
    assert [l['id'] for l in ROUTES['levels']] == ['rest', 'soap', 'connectors', 'custom', 'implementer']
    assert [l['depth'] for l in ROUTES['levels']] == [1, 2, 3, 4, 5]
    for l in ROUTES['levels']:
        assert l['stations'], l['id']
        assert l['who'] and l['how']


def test_every_link_points_at_a_map_table():
    n = len(ROUTES['tables'])
    for l in ROUTES['levels']:
        for st in l['stations']:
            assert all(0 <= i < n for i in st['tables']), st['id']
            for name, verb, write, ts, fields in st.get('ops') or []:
                assert write in (0, 1) and all(0 <= i < n for i in ts) and fields >= 0, name


def test_apis_land_on_their_protocol_level():
    by = {l['id']: {op[0] for st in l['stations'] for op in st.get('ops') or []} for l in ROUTES['levels']}
    assert 'human_resources_get_workers' in by['soap']
    assert 'find_project' in by['rest']
    assert not by['rest'] & by['soap']
    soap = {op[0]: op for st in ROUTES['levels'][1]['stations'] for op in st['ops']}
    assert soap['human_resources_get_workers'][4] > 0  # field detail from data/api_fields.parquet


def test_implementer_level_is_catalogue_counts_only():
    """No component names, load operations, ids, dates or suite names reach the public file."""
    for st in next(l for l in ROUTES['levels'] if l['id'] == 'implementer')['stations']:
        assert set(st) == {'id', 'name', 'kind', 'components', 'tables'}, st['id']
        assert st['components'] > 0
    assert set(SUMMARY) == {'_comment', 'components', 'public_components', 'implementer_only_components', 'public_services', 'implementer_services'}
    for s in SUMMARY['implementer_services']:
        assert set(s) == {'name', 'components', 'tables'}
    assert SUMMARY['components'] == SUMMARY['public_components'] + SUMMARY['implementer_only_components']


def test_underground_is_published():
    cfg = json.load(open(os.path.join(ROOT, 'pipeline', 'publish.json')))
    assert 'underground/routes.json' in cfg['files']
    assert 'underground/implementer_summary.json' not in cfg['files']
