"""SEC-021: pay equity runs as a sealed job (run by pytest in CI) on the synthetic tenant (ASM-001)."""
import copy
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sealed = load('sealed_run', ROOT / 'security' / 'sealed_run' / 'sealed_run.py')
synthetic = load('sealed_synthetic', ROOT / 'assessment' / 'synthetic.py')
report = load('sealed_report', ROOT / 'assessment' / 'report.py')
sys.path.insert(0, str(ROOT / 'security' / 'pull_gate'))
import pull_plan  # noqa: E402

KEY = 'customer-held-person-key-' + 'Q7m2' * 4
PACK = json.load(open(ROOT / 'assessment' / 'packs' / 'people.json'))
ROWS, _ = synthetic.build(7)
AS_OF = '2026-12-01'


@pytest.fixture
def store(tmp_path):
    return tmp_path / 'private-store'


def run(store, rows=ROWS, pack=PACK, run_id='r1', ledger='acme-pay-equity', logs=None):
    return sealed.run(pack, copy.deepcopy(rows), AS_OF, KEY, str(store), ledger, run_id=run_id,
                      log=(logs.append if logs is not None else lambda _: None))


def filed(store, sid, name):
    return json.loads((store / sid / name).read_text())


# 1. No direct identifier; a keyed hash under the customer's key ------------------------------------------------

def test_the_pay_equity_data_needed_has_no_direct_identifier():
    p = pull_plan.build_plan(['Pay equity', 'DQ-02'])
    assert sealed.identifier_fields(p['fields'] + p['tables'] + [u for us in p['unresolved'].values() for u in us]) == []
    assert not [c for c in sealed.COLUMNS if c not in ('id', 'manager') and sealed.DIRECT_IDENTIFIERS.search(c)]


def test_adding_a_direct_identifier_to_data_needed_fails():
    checks = pull_plan.load_checks()
    for field in ('worker.legal_name', 'worker.email_address', 'worker.date_of_birth', 'worker.employee_id'):
        c2 = copy.deepcopy(checks)
        pe = next(c for c in c2 if c['check_id'] == 'PE-01')
        pe['data_needed'] += f'; {field}'
        p = pull_plan.build_plan(['Pay equity'], checks=c2)
        hit = sealed.identifier_fields(p['fields'] + [u for us in p['unresolved'].values() for u in us])
        assert hit, field


def test_sealed_rows_carry_only_engine_columns_and_a_keyed_hash():
    rows = [dict(r, legal_name='Ada Example', email='ada@example.invalid', date_of_birth='1990-01-01') for r in ROWS[:3]]
    out = sealed.seal(rows, KEY)
    assert all(set(r) <= set(sealed.COLUMNS) for r in out)
    assert out[0]['id'] == sealed.person_hash(ROWS[0]['id'], KEY) != sealed.person_hash(ROWS[0]['id'], 'x' * 40)
    assert out[1]['manager'] == sealed.person_hash(ROWS[1]['manager'], KEY)
    with pytest.raises(sealed.SealedRunError):
        sealed.seal(rows, 'short')


def test_the_key_is_never_written(store):
    sid, _ = run(store)
    for f in store.rglob('*'):
        if f.is_file():
            assert KEY not in f.read_text(errors='replace')


# 2. The row-level store is gone, and the check is on the run record ---------------------------------------------

def test_after_a_run_the_row_store_is_gone_and_the_record_says_when(store):
    sid, rec = run(store)
    assert rec['row_store']['purged'] and rec['row_store']['present_after_purge'] is False and rec['row_store']['checked_at']
    assert filed(store, sid, 'run_record.json')['row_store'] == rec['row_store']
    assert not list(store.glob('sealed-*'))
    assert sorted(p.name for p in (store / sid).iterdir()) == ['results.json', 'run_record.json', 'snapshot.json']


def test_only_aggregates_at_or_above_the_cohort_minimum_remain(store):
    sid, _ = run(store)
    res = filed(store, sid, 'results.json')
    assert {r['output_level'] for r in res['results']} <= {'aggregate', 'organisation'}
    for r in res['results']:
        assert not {'evidence', 'evidence_detail', 'evidence_count'} & set(r)
        for d in r['detail']:
            assert 'n' not in d or d['n'] >= sealed.MIN_COHORT
    assert any(r.get('suppressed_groups') for r in res['results']), 'the synthetic tenant has small categories'


def test_a_run_that_fails_still_purges(store, monkeypatch):
    def boom(*a, **k):
        assert list(store.glob('sealed-*')), 'the rows are in the short-lived store while the engine runs'
        raise RuntimeError('engine failed')
    monkeypatch.setattr(sealed.engine, 'run_pack', boom)
    with pytest.raises(RuntimeError):
        run(store)
    assert not list(store.glob('sealed-*'))


def test_a_row_store_left_by_a_killed_run_is_removed_next_time(store):
    sealed.store.root(str(store))
    stale = store / 'sealed-killed'
    stale.mkdir()
    (stale / 'rows.jsonl').write_text('{"id": "x"}\n')
    logs = []
    run(store, logs=logs)
    assert not stale.exists() and any('interrupted run' in line for line in logs)


def test_a_check_that_shows_people_is_refused():
    with pytest.raises(sealed.SealedRunError):
        sealed.pay_equity_pack({**PACK, 'checks': PACK['checks'] + [dict(PACK['checks'][-1], output_level='restricted', pack='pay_equity')]})


# 3. Differencing ------------------------------------------------------------------------------------------------

def test_a_rerun_without_one_person_is_withheld_not_subtractable(store):
    run(store, run_id='r1')
    one_less = [r for r in ROWS if r['id'] != 'W0010']
    sid, rec = run(store, rows=one_less, run_id='r2')
    acted = {a['check'] for a in rec['differencing']['actions']}
    assert {'ASM-PE-01', 'ASM-PE-03', 'ASM-DQ-01'} <= acted
    res = {r['id']: r for r in filed(store, sid, 'results.json')['results']}
    for cid in ('ASM-PE-01', 'ASM-PE-03', 'ASM-DQ-01'):
        assert res[cid]['metric'] is None and res[cid]['detail'] == [] and res[cid]['withheld']
    assert report.render(filed(store, sid, 'results.json'))


def test_a_rerun_that_moves_one_person_between_categories_merges_both_cells(store):
    run(store, run_id='r1')
    first = filed(store, sorted(p.name for p in store.iterdir() if p.name.startswith('20'))[0], 'results.json')
    shown = {d['category'] for r in first['results'] if r['id'] == 'ASM-PE-02' for d in r['detail']}
    assert len(shown) >= 2
    a, b = sorted(shown)[:2]
    moved = copy.deepcopy(ROWS)
    w = next(r for r in moved if f"{r['grade']} / {r['grade_profile']}" == a)
    w['grade'], w['grade_profile'] = b.split(' / ')
    sid, rec = run(store, rows=moved, run_id='r2')
    merged = {x['cell'] for x in rec['differencing']['actions'] if x['action'] == 'merged'}
    assert {a, b} <= merged
    pe2 = next(r for r in filed(store, sid, 'results.json')['results'] if r['id'] == 'ASM-PE-02')
    assert not {a, b} & {d['category'] for d in pe2['detail']}


def test_a_rerun_with_a_changed_threshold_is_refused(store):
    run(store, run_id='r1')
    tuned = copy.deepcopy(PACK)
    next(c for c in tuned['checks'] if c['id'] == 'ASM-PE-03')['params']['min_n'] = 10
    with pytest.raises(sealed.SealedRunError, match='changed a parameter'):
        run(store, pack=tuned, run_id='r2')
    assert not list(store.glob('sealed-*'))


def test_an_unchanged_rerun_releases_the_same_figures(store):
    sid1, _ = run(store, run_id='r1')
    sid2, rec = run(store, run_id='r2')
    assert rec['differencing']['actions'] == []
    strip = lambda s: [{k: v for k, v in r.items()} for r in filed(store, s, 'results.json')['results']]
    assert strip(sid1) == strip(sid2)


# 4. No row-level value anywhere after a run ---------------------------------------------------------------------

def test_no_row_level_value_in_the_store_logs_or_prompt(store, tmp_path):
    logs = []
    sid, rec = run(store, logs=logs)
    log = tmp_path / 'run.log'
    log.write_text('\n'.join(logs))
    prompt = tmp_path / 'prompt.md'       # what a model would be shown: the rendered findings
    prompt.write_text(report.render(filed(store, sid, 'results.json')))
    assert sealed.scan_row_values([store, log, prompt], ROWS, KEY) == []


def test_the_scan_finds_a_planted_row_level_value(tmp_path):
    (tmp_path / 'evidence.json').write_text(json.dumps({'note': f"see {ROWS[3]['id']}"}))
    (tmp_path / 'debug.log').write_text(f"pay {ROWS[5]['base_pay']:.2f}\n")
    (tmp_path / 'x.txt').write_text(sealed.person_hash(ROWS[7]['id'], KEY))
    hits = sealed.scan_row_values([tmp_path], ROWS, KEY)
    assert {(Path(f).name, k) for f, k in hits} >= {('evidence.json', 'worker id'), ('debug.log', 'pay'), ('x.txt', 'person hash')}


# 5. DQ-02 and the written exception ----------------------------------------------------------------------------

def test_the_consultant_gets_counts_and_only_customer_hr_gets_the_list():
    rows = copy.deepcopy(ROWS)
    for r in rows[:3]:
        r['gender'] = None
    s = sealed.seal(rows, KEY)
    missing = [r['id'] for r in rows if not r.get('gender')]
    assert len(missing) >= 3
    c = sealed.missing_gender(s, 'consultant')
    assert c == {'missing_gender': len(missing), 'population': len(rows)}
    hr = sealed.missing_gender(s, 'customer_hr')
    assert sorted(sealed.resolve(hr['person_hashes'], [r['id'] for r in ROWS], KEY)) == sorted(missing)
    with pytest.raises(sealed.SealedRunError):
        sealed.missing_gender(s, 'agent')


def test_the_sec010_exception_is_written_down():
    text = (ROOT / 'security' / 'sealed_run' / 'README.md').read_text()
    for s in ['Exception to SEC-010', 'worker.gender', 'worker.rating_most_recent', 'position.total_base_pay_annualized_amount',
              'PE-01', 'PE-02', 'PE-05', 'DQ-02', 'Purpose']:
        assert s in text, s
