"""Operating model layer (OPM-001): opmodel/operating_model.json stays true to the map and to opmodel/teams.json."""
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
M = json.load(open(os.path.join(ROOT, 'opmodel/operating_model.json')))
CFG = json.load(open(os.path.join(ROOT, 'opmodel/teams.json')))


def test_committed_file_is_fresh():
    r = subprocess.run([sys.executable, 'opmodel/build.py', '--check'], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_every_group_in_the_map_belongs_to_a_team():
    assert M['unmapped'] == [], f"add these groups to a team in opmodel/teams.json: {M['unmapped']}"


def test_teams_and_tiers_are_consistent():
    tiers = {t['id'] for t in CFG['tiers']}
    ids = [t['id'] for t in CFG['teams']]
    assert len(ids) == len(set(ids))
    for t in CFG['teams']:
        assert t['tier'] in tiers, t['id']
        assert t['function'] in ('HR', 'Finance', 'PSA', 'Cross-functional'), t['id']
    used = {t['tier'] for t in CFG['teams']}
    assert tiers == used, f'tiers with no team: {tiers - used}'
    for k in ('R', 'A', 'C', 'I'):
        for r in M['raci']:
            assert set(r[k]) <= set(ids)
    for p in CFG['sod_pairs']['rules']:
        assert p[1] in CFG['sod_pairs']['duties'] and p[2] in CFG['sod_pairs']['duties'], p


def test_sod_pairs_match_the_core_rules():
    """The toxic pairs shown are the blueprint's own (core migration 0021), not a separate list."""
    sql = open(os.path.join(ROOT, 'blueprint/core/migrations/0021_segregation_of_duties.sql'), encoding='utf-8').read()
    for code, a, b, _ in CFG['sod_pairs']['rules']:
        assert f"('{code}', 'toxic_pair', '{a}', '{b}'" in sql, code


def test_nothing_claims_to_be_tenant_verified():
    """No tenant routing is read here (SEC-003): every link is docs or inferred, and the page says so."""
    assert M['basis']['links_verified_live'] == 0
    assert all(s['source'] in ('docs', 'inferred') for s in M['sod']['same_team'])
    assert 'none is verified against a tenant' in M['basis']['note']


def test_every_sod_conflict_is_on_the_page():
    """Every process the SoD matrix marks conflict=yes in any row shows as started and approved by one group."""
    import duckdb
    want = {r[0] for r in duckdb.sql(f"select distinct bp_id from '{os.path.join(ROOT, 'data/sod_matrix.parquet')}' where conflict = 'yes'").fetchall()}
    got = {s['bp_id'] for s in M['sod']['same_team'] if s['same_group']}
    assert want <= got, f'missing from the page: {sorted(want - got)}'
