"""SEC-021: pay equity runs as a sealed job (run by pytest in CI) on the synthetic tenant (ASM-001)."""
import copy
import importlib.util
import json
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
ROWS, _ = synthetic.build(7)
AS_OF = '2026-12-01'


@pytest.fixture
def store(tmp_path):
    return tmp_path / 'private-store'


@pytest.fixture(autouse=True)
def registry(tmp_path, monkeypatch):
    f = tmp_path / 'registry' / 'sealed_stores.json'
    monkeypatch.setenv('WDMAP_SEALED_REGISTRY', str(f))
    return f


def deliver(store, rows, name='sealed.tsv', register=True):
    """The customer seals the extract and drops it in the store's inbox."""
    root = sealed.store.root(str(store))
    p = sealed.inbox(root) / name
    sealed.write_tsv(p, sealed.seal(copy.deepcopy(rows), KEY), list(sealed.SEALED_COLUMNS))
    p.with_name(p.name + '.tenant').write_text(sealed.tenant_fingerprint(KEY) + '\n')
    if register:
        sealed.register(sealed.tenant_fingerprint(KEY), str(store))      # onboarding; a no-op once registered
    return p


def run(store, rows=ROWS, run_id='r1', logs=None, pack=None):
    return sealed.run(deliver(store, rows), AS_OF, str(store), run_id=run_id, pack=pack,
                      log=(logs.append if logs is not None else lambda _: None))


def filed(store, sid, name):
    return json.loads((store / sid / name).read_text())


def results(store, sid):
    return {r['id']: r for r in filed(store, sid, 'results.json')['results']}


# 1. No direct identifier; a keyed hash whose key we never hold --------------------------------------------------

SEALED_REFS = ['PE-01', 'PE-02', 'DQ-02']      # the catalogue rows the sealed checks implement


def _plan_items(checks=None):
    p = pull_plan.build_plan(SEALED_REFS, checks=checks)
    cat = pull_plan.default_catalog()
    whole = [f'{t}.{c}' for t in p['tables'] for c in sorted(cat.cols_of.get(t, ()))]
    return p['fields'] + whole + [u for us in p['unresolved'].values() for u in us]


def test_the_sealed_checks_plan_has_no_direct_identifier():
    assert sealed.identifier_fields(_plan_items()) == []
    assert sealed.identifier_fields(sealed.SEALED_COLUMNS) == []


@pytest.mark.parametrize('field', ['worker.legal_name', 'worker.email_address', 'worker.date_of_birth', 'worker.employee_id',
                                   'Employee ID', 'Name', 'DOB', 'worker.birthdate', 'worker.national_identifier',
                                   'worker.employee_number', 'worker.workday_id', 'worker.mobile'])
@pytest.mark.parametrize('check', SEALED_REFS)
def test_adding_a_direct_identifier_to_data_needed_fails(field, check):
    checks = copy.deepcopy(pull_plan.load_checks())
    next(c for c in checks if c['check_id'] == check)['data_needed'] += f'; {field}'
    assert sealed.identifier_fields(_plan_items(checks)), field


def test_sealing_keeps_the_allow_list_only_and_hashes_the_id():
    rows = [dict(r, legal_name='Ada Example', email='ada@example.invalid', manager='W0001') for r in ROWS[:3]]
    out = sealed.seal(rows, KEY)
    assert all(set(r) == set(sealed.SEALED_COLUMNS) for r in out)
    assert out[0]['id'] == sealed.person_hash(ROWS[0]['id'], KEY) != sealed.person_hash(ROWS[0]['id'], 'x' * 40)
    with pytest.raises(sealed.SealedRunError):
        sealed.seal(rows, 'short')


def test_our_run_refuses_raw_ids_or_extra_columns_and_still_destroys_the_extract(store):
    root = sealed.store.root(str(store))
    p = sealed.inbox(root) / 'raw.tsv'
    raw = [dict(r, rating=1 if r.get('rating') else None, compa_ratio=1 if r.get('compa_ratio') else None) for r in ROWS]
    sealed.write_tsv(p, raw, list(sealed.SEALED_COLUMNS))            # ids not hashed
    p.with_name(p.name + '.tenant').write_text(sealed.tenant_fingerprint(KEY))
    sealed.register(sealed.tenant_fingerprint(KEY), str(store))
    with pytest.raises(sealed.SealedRunError, match='person hash'):
        sealed.run(p, AS_OF, str(store), log=lambda _: None)
    assert not p.exists() and not p.with_name(p.name + '.tenant').exists()
    p2 = sealed.inbox(root) / 'extra.tsv'
    sealed.write_tsv(p2, [dict(r, hire_date='2020-01-01') for r in sealed.seal(ROWS, KEY)], list(sealed.SEALED_COLUMNS) + ['hire_date'])
    p2.with_name(p2.name + '.tenant').write_text(sealed.tenant_fingerprint(KEY))
    with pytest.raises(sealed.SealedRunError, match='header'):
        sealed.run(p2, AS_OF, str(store), log=lambda _: None)
    assert not p2.exists()
    with pytest.raises(sealed.SealedRunError, match='allow-list'):
        sealed.check_extract([dict(r, hire_date='2020-01-01') for r in sealed.seal(ROWS, KEY)])


def test_a_headerless_extract_is_refused_without_quoting_it(store):
    p = deliver(store, ROWS)
    lines = p.read_text().split('\n')
    p.write_text('\n'.join(lines[1:]))                                   # the first data row now sits in the header
    first = lines[1].split('\t')
    with pytest.raises(sealed.SealedRunError) as e:
        sealed.run(p, AS_OF, str(store), log=lambda _: None)
    assert not any(v and v in str(e.value) for v in first if len(v) > 2)
    assert not p.exists()


def test_duplicate_people_and_rating_values_are_refused():
    rows = sealed.seal(ROWS, KEY)
    with pytest.raises(sealed.SealedRunError, match='repeats'):
        sealed.check_extract(rows + rows[:1])
    assert {r['rating'] for r in rows} <= {1, None} and {r['compa_ratio'] for r in rows} <= {1, None}
    with pytest.raises(sealed.SealedRunError, match='presence flags'):
        sealed.check_extract([dict(rows[0], rating='4.5')] + rows[1:])


def test_the_extract_needs_its_tenant_fingerprint(store):
    p = deliver(store, ROWS)
    p.with_name(p.name + '.tenant').unlink()
    with pytest.raises(sealed.SealedRunError, match='tenant fingerprint'):
        sealed.run(p, AS_OF, str(store), log=lambda _: None)
    assert not p.exists()


def test_a_fresh_store_for_the_same_customer_is_refused(store, tmp_path):
    run(store, run_id='r1')
    other = tmp_path / 'another-store'
    p = deliver(other, [r for r in ROWS if r['id'] != 'W0010'], register=False)
    with pytest.raises(sealed.SealedRunError, match='another store'):
        sealed.run(p, AS_OF, str(other), run_id='r2', log=lambda _: None)
    assert list((other / '_inbox').iterdir()) == []
    with pytest.raises(sealed.SealedRunError, match='another store'):
        sealed.register(sealed.tenant_fingerprint(KEY), str(other))


def test_a_made_up_fingerprint_is_refused(store, tmp_path):
    run(store, run_id='r1')
    other = tmp_path / 'another-store'
    root = sealed.store.root(str(other))
    p = sealed.inbox(root) / 'sealed.tsv'
    sealed.write_tsv(p, sealed.seal([r for r in ROWS if r['id'] != 'W0010'], KEY), list(sealed.SEALED_COLUMNS))
    p.with_name('sealed.tsv.tenant').write_text('0' * 20)
    with pytest.raises(sealed.SealedRunError, match='not registered'):
        sealed.run(p, AS_OF, str(other), run_id='r2', log=lambda _: None)
    assert list((other / '_inbox').iterdir()) == []
    with pytest.raises(sealed.SealedRunError, match='another customer'):   # and the first store takes no second customer
        sealed.register('1' * 20, str(store))


def test_a_rotated_key_keeps_the_same_ledger(store):
    run(store, run_id='r1')
    new_key = 'rotated-person-key-' + 'Z9x8' * 5
    with pytest.raises(sealed.SealedRunError, match='another customer'):
        sealed.register(sealed.tenant_fingerprint(new_key), str(store))
    sealed.register(sealed.tenant_fingerprint(new_key), str(store), rotate_from=sealed.tenant_fingerprint(KEY))
    root = sealed.store.root(str(store))
    p = sealed.inbox(root) / 'sealed.tsv'
    sealed.write_tsv(p, sealed.seal(copy.deepcopy(ROWS), new_key), list(sealed.SEALED_COLUMNS))
    p.with_name('sealed.tsv.tenant').write_text(sealed.tenant_fingerprint(new_key))
    sid, rec = sealed.run(p, AS_OF, str(store), run_id='r2', log=lambda _: None)
    assert rec['differencing']['against'] == ['r1']         # every person hash changed: nothing is comparable
    res = results(store, sid)
    assert all(res[c]['withheld'] for c in ('ASM-PE-01', 'ASM-PE-03', 'ASM-DQ-01'))
    assert res['ASM-PE-02']['detail'] == []                  # every cell merged away


def test_refusals_before_the_lock_still_destroy_the_extract(store):
    p = deliver(store, ROWS)
    with pytest.raises(sealed.SealedRunError, match='bad run id'):
        sealed.run(p, AS_OF, str(store), run_id='../x', log=lambda _: None)
    assert list((store / '_inbox').iterdir()) == []


def test_a_hard_linked_or_swapped_extract_is_refused_and_its_target_kept(store, tmp_path):
    import os
    p = deliver(store, ROWS)
    keep = tmp_path / 'outside.tsv'
    os.link(p, keep)                                                      # a second link: shredding would hit both
    with pytest.raises(sealed.SealedRunError, match='one link'):
        sealed.run(p, AS_OF, str(store), log=lambda _: None)
    assert keep.read_text().startswith('id\t')
    p2 = deliver(store, ROWS, name='t.tsv')
    t = p2.with_name('t.tsv.tenant')
    t.unlink()
    t.symlink_to(keep)
    with pytest.raises(sealed.SealedRunError):
        sealed.run(p2, AS_OF, str(store), log=lambda _: None)
    assert keep.read_text().startswith('id\t') and not p2.exists()


def test_refused_records_hold_no_row_level_value(store):
    lines_rows = sealed.seal(ROWS, KEY)
    p = deliver(store, ROWS)
    p.write_text('\n'.join(p.read_text().split('\n')[1:]))
    with pytest.raises(sealed.SealedRunError):
        sealed.run(p, AS_OF, str(store), log=lambda _: None)
    assert sealed.scan_row_values([store], ROWS, KEY) == []
    assert lines_rows


def test_a_symlinked_inbox_is_refused(tmp_path):
    real = tmp_path / 'elsewhere'
    real.mkdir()
    st = tmp_path / 'linked-store'
    st.mkdir()
    (st / '_inbox').symlink_to(real)
    (real / 'sealed.tsv').write_text('x')
    with pytest.raises(sealed.SealedRunError, match='not a link'):
        sealed.run(st / '_inbox' / 'sealed.tsv', AS_OF, str(st), log=lambda _: None)


def test_a_symlinked_inbox_or_extract_is_refused(store, tmp_path):
    p = deliver(store, ROWS)
    link = p.with_name('link.tsv')
    link.symlink_to(p)
    with pytest.raises(sealed.SealedRunError, match='not a link'):
        sealed.run(link, AS_OF, str(store), log=lambda _: None)
    assert not link.exists() and not __import__('os').path.lexists(link)
    assert p.exists()                                                     # the link's target was not touched


def test_the_run_takes_no_key_and_the_key_is_never_written(store, monkeypatch):
    import inspect
    assert 'key' not in inspect.signature(sealed.run).parameters
    monkeypatch.setenv('WDMAP_PERSON_KEY', KEY)
    assert sealed.main(['run', str(deliver(store, ROWS)), AS_OF, '--store', str(store)]) == 2
    monkeypatch.delenv('WDMAP_PERSON_KEY')
    run(store)
    for f in store.rglob('*'):
        if f.is_file():
            assert KEY not in f.read_text(errors='replace')


# 2. The row-level extract is gone, checked and recorded; aggregates only --------------------------------------

def test_after_a_run_the_extract_is_gone_and_the_record_says_when(store):
    sid, rec = run(store)
    assert rec['status'] == 'released'
    assert rec['extract']['destroyed'] and rec['extract']['present_after'] is False and rec['extract']['checked_at']
    assert filed(store, sid, 'run_record.json')['extract'] == rec['extract']
    assert list((store / '_inbox').iterdir()) == []
    assert sorted(p.name for p in (store / sid).iterdir()) == ['results.json', 'run_record.json', 'snapshot.json']


def test_only_aggregates_at_or_above_the_cohort_minimum_remain(store):
    sid, _ = run(store)
    res = results(store, sid)
    assert set(res) == set(sealed.SEALED_CHECKS)
    for r in res.values():
        assert r['output_level'] in ('aggregate', 'organisation')
        assert not {'evidence', 'evidence_detail', 'evidence_count'} & set(r)
        for d in r['detail']:
            assert 'n' not in d or d['n'] >= sealed.MIN_COHORT
    assert res['ASM-PE-02'].get('suppressed_groups'), 'the synthetic tenant has small categories'


def test_a_failed_run_destroys_the_extract_and_files_a_record(store, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('W0001 broke')
    monkeypatch.setattr(sealed.engine, 'run_pack', boom)
    with pytest.raises(sealed.SealedRunError) as e:
        run(store)
    assert 'W0001' not in str(e.value) and list((store / '_inbox').iterdir()) == []
    rec = [json.loads(p.read_text()) for p in store.glob('*/run_record.json')]
    assert rec and rec[0]['status'] == 'failed' and rec[0]['extract']['destroyed']


def test_a_changed_pack_is_refused():
    pack = sealed.reviewed_pack()
    for change in (lambda p: p['checks'].append(dict(p['checks'][0], id='ASM-PE-02b')),
                   lambda p: p['checks'][2]['params'].update(min_n=10),
                   lambda p: p['checks'][3].update(detail_sql='SELECT 1 AS n')):
        p = copy.deepcopy(pack)
        change(p)
        with pytest.raises(sealed.SealedRunError):
            sealed.check_pack(p)


def test_quartiles_are_hidden_when_a_quartile_would_hold_fewer_than_the_cohort(store):
    small = [r for r in ROWS if r['gender'] == 'F'][:6] + [r for r in ROWS if r['gender'] == 'M'][:6]
    sid, _ = run(store, rows=small)
    pe1 = results(store, sid)['ASM-PE-01']
    assert pe1['metric'] is not None and not any(d['measure'].startswith('women in') for d in pe1['detail'])


# 3. Differencing ------------------------------------------------------------------------------------------------

def test_a_rerun_without_one_person_is_withheld_whole(store):
    run(store, run_id='r1')
    no_gender = next(r['id'] for r in ROWS if not r.get('gender'))
    sid, rec = run(store, rows=[r for r in ROWS if r['id'] != no_gender], run_id='r2')
    assert {'ASM-DQ-01'} <= {a['check'] for a in rec['differencing']['actions']}
    dq = results(store, sid)['ASM-DQ-01']
    assert dq['withheld'] and dq['metric'] is None and not {'attribution', 'population', 'suppressed_groups'} & set(dq)
    sid3, rec3 = run(store, rows=[r for r in ROWS if r['id'] != 'W0010'], run_id='r3')
    res = results(store, sid3)
    for cid in ('ASM-PE-01', 'ASM-PE-03', 'ASM-DQ-01'):
        assert res[cid]['withheld'], cid
    assert report.render(filed(store, sid3, 'results.json'))


def test_a_swap_at_equal_counts_is_withheld(store):
    run(store, run_id='r1')
    swapped = copy.deepcopy(ROWS)
    w = next(r for r in swapped if r['gender'] == 'F' and r['id'] != 'W0001')
    w['id'] = 'W9999'                                         # one woman leaves, another joins: counts unchanged
    sid, rec = run(store, rows=swapped, run_id='r2')
    res = results(store, sid)
    assert res['ASM-PE-01']['withheld'] and res['ASM-PE-03']['withheld']


def test_a_rerun_that_moves_one_person_merges_both_cells_and_recomputes_the_metric(store):
    sid1, _ = run(store, run_id='r1')
    shown = sorted(d['category'] for d in results(store, sid1)['ASM-PE-02']['detail'])
    assert len(shown) >= 2
    a, b = shown[:2]
    moved = copy.deepcopy(ROWS)
    w = next(r for r in moved if f"{r['grade']} / {r['grade_profile']}" == a and r['gender'] == 'M')
    w['grade'], w['grade_profile'] = b.split(' / ')
    sid, rec = run(store, rows=moved, run_id='r2')
    assert {a, b} <= {x['cell'] for x in rec['differencing']['actions'] if x['action'] == 'merged'}
    pe2 = results(store, sid)['ASM-PE-02']
    assert not {a, b} & {d['category'] for d in pe2['detail']}
    assert pe2['population'] == len(pe2['detail'])
    assert pe2['metric'] == sum(d['at_or_over_trigger'] for d in pe2['detail'])


def test_small_cells_never_reach_the_ledger(store):
    sid, _ = run(store, run_id='r1')
    ledger = json.loads((store / '_ledgers' / 'pay_equity_sealed.json').read_text())
    for cell in ledger[0]['groups']['ASM-PE-02']['cells'].values():
        assert cell['women'] >= sealed.MIN_COHORT and cell['men'] >= sealed.MIN_COHORT
    assert results(store, sid)['ASM-PE-02'].get('suppressed_groups')


def test_relabelled_categories_withhold_the_category_check(store):
    run(store, run_id='r1')
    relabelled = copy.deepcopy(ROWS)
    small = next(r for r in relabelled if r.get('grade'))
    for r in relabelled:
        if r['grade'] == small['grade'] and r['grade_profile'] == small['grade_profile']:
            r['grade_profile'] = r['grade_profile'] + ' (renamed)'
    sid, rec = run(store, rows=relabelled, run_id='r2')
    assert results(store, sid)['ASM-PE-02']['withheld']


def test_the_population_is_not_shown_when_it_moved(store):
    run(store, run_id='r1')
    sid, _ = run(store, rows=[r for r in ROWS if r['id'] != 'W0010'], run_id='r2')
    assert filed(store, sid, 'results.json')['population'] == 'not shown'
    assert filed(store, sid, 'run_record.json')['population'] is None
    text = (store / sid / 'results.json').read_text() + report.render(filed(store, sid, 'results.json'))
    assert f'{len(ROWS) - 1} workers' not in text and 'size_note' not in text


def test_turnover_does_not_hide_a_swap(store):
    run(store, run_id='r1')
    rows = copy.deepcopy(ROWS)
    w = next(r for r in rows if r['gender'] == 'F' and r['id'] != 'W0001')
    w['id'] = 'W9999'                                            # one woman swapped...
    men = [dict(r, id=f'W98{i:02d}') for i, r in enumerate([r for r in ROWS if r['gender'] == 'M'][:5])]
    sid, _ = run(store, rows=rows + men, run_id='r2')          # ...while five men join
    res = results(store, sid)
    assert res['ASM-PE-01']['withheld'] and res['ASM-PE-03']['withheld']


def test_a_change_to_the_engine_changes_every_definition(monkeypatch):
    c = sealed.reviewed_pack()['checks'][0]
    before = sealed._definition(c)
    monkeypatch.setattr(sealed, '_engine_version', lambda: 'edited')
    assert sealed._definition(c) != before


def test_a_wording_edit_does_not_change_the_definition():
    pack = sealed.reviewed_pack()
    c = copy.deepcopy(pack['checks'][0])
    before = sealed._definition(c)
    c['title'] = c.get('title', '') + ' (reworded)'
    c['why'] = 'clearer wording'
    assert sealed._definition(c) == before
    c['params'] = dict(c.get('params') or {}, min_n=99)
    assert sealed._definition(c) != before


def test_a_new_or_changed_check_against_the_ledger_is_refused(store, monkeypatch):
    run(store, run_id='r1')
    tuned = sealed.reviewed_pack()
    tuned['checks'][2]['params']['min_n'] = 10
    monkeypatch.setattr(sealed, 'reviewed_pack', lambda: copy.deepcopy(tuned))   # as if the reviewed file changed
    with pytest.raises(sealed.SealedRunError, match='differs from released run r1'):
        run(store, run_id='r2')
    assert list((store / '_inbox').iterdir()) == []


def test_a_deleted_ledger_refuses_the_next_run(store):
    run(store, run_id='r1')
    (store / '_ledgers' / 'pay_equity_sealed.json').unlink()
    with pytest.raises(sealed.SealedRunError, match='not in the ledger'):
        run(store, rows=[r for r in ROWS if r['id'] != 'W0010'], run_id='r2')


def test_an_unchanged_rerun_releases_the_same_figures(store):
    sid1, _ = run(store, run_id='r1')
    sid2, rec = run(store, run_id='r2')
    assert rec['differencing']['actions'] == []
    assert filed(store, sid1, 'results.json')['results'] == filed(store, sid2, 'results.json')['results']


def test_the_ledger_holds_no_person(store):
    run(store, run_id='r1')
    text = (store / '_ledgers' / 'pay_equity_sealed.json').read_text()
    assert sealed.scan_row_values([store / '_ledgers'], ROWS, KEY) == []
    assert all(len(d) == 4 for d in __import__('re').findall(r'"(?:women_|men_)?digest": "([0-9a-f]+)"', text))


# 4. No row-level value anywhere after a run ---------------------------------------------------------------------

def test_no_row_level_value_in_the_store_logs_or_prompt(store, tmp_path):
    rows = copy.deepcopy(ROWS)
    rows[4]['fte'] = 0.5                      # a part-timer: pay per FTE differs from pay
    logs = []
    sid, rec = run(store, rows=rows, logs=logs)
    log = tmp_path / 'run.log'
    log.write_text('\n'.join(logs))
    prompt = tmp_path / 'prompt.md'       # what a model would be shown: the rendered findings
    prompt.write_text(report.render(filed(store, sid, 'results.json')))
    assert sealed.scan_row_values([store, log, prompt], rows, KEY) == []


def test_the_scan_finds_a_planted_row_level_value(tmp_path):
    rows = copy.deepcopy(ROWS)
    rows[5]['fte'] = 0.5
    (tmp_path / 'evidence.json').write_text(json.dumps({'note': f"see {rows[3]['id']}"}))
    (tmp_path / 'debug.log').write_text(f"pay per fte {rows[5]['base_pay'] / 0.5:,.2f}\n")
    (tmp_path / 'x.txt').write_text(sealed.person_hash(rows[7]['id'], KEY))
    hits = sealed.scan_row_values([tmp_path], rows, KEY)
    assert {(Path(f).name, k) for f, k in hits} >= {('evidence.json', 'worker id'), ('debug.log', 'pay'), ('x.txt', 'person hash')}


# 5. DQ-02 and the written exception ----------------------------------------------------------------------------

def test_the_consultant_gets_counts_and_only_the_customer_side_has_the_list(store, tmp_path):
    missing = sealed.hr_missing_gender(ROWS)
    assert missing and all(m.startswith('W') for m in missing)
    sid, _ = run(store)
    dq = results(store, sid)['ASM-DQ-01']
    assert next(d['missing'] for d in dq['detail'] if d['field'] == 'no gender') == len(missing)
    assert sealed.scan_row_values([store], [r for r in ROWS if r['id'] in missing], KEY) == []
    hashes = [sealed.person_hash(m, KEY) for m in missing]
    assert sealed.resolve(hashes, [r['id'] for r in ROWS], KEY) == missing


def test_the_sec010_exception_lists_exactly_the_sealed_columns():
    text = (ROOT / 'security' / 'sealed_run' / 'README.md').read_text()
    section = text.split('## Exception to SEC-010')[1].split('\n## ')[0]
    listed = set(__import__('re').findall(r'`([a-z_]+\.[a-z_]+)`', section))
    assert listed == {v for v in sealed.SEALED_COLUMNS.values() if '.' in v and ' ' not in v}
    for s in ['PE-01', 'PE-02', 'DQ-02', 'Purpose']:
        assert s in section, s


def test_an_all_women_or_all_men_quartile_hides_the_quartiles(store):
    rows = copy.deepcopy(ROWS)
    for r in rows:                                   # every man below every woman: the top quartile is all women
        if r['gender'] == 'M' and r.get('base_pay'):
            r['base_pay'] = 1000
    sid, _ = run(store, rows=rows)
    pe1 = results(store, sid)['ASM-PE-01']
    assert not any(d['measure'].startswith('women in') for d in pe1['detail']) and pe1['note'] == 'pay quartiles not shown'


def test_an_extract_whose_content_is_a_path_is_not_followed(store, tmp_path):
    outside = tmp_path / 'other-customer.tsv'
    sealed.write_tsv(outside, sealed.seal(ROWS, 'other-customer-key-' + 'P4q5' * 5), list(sealed.SEALED_COLUMNS))
    before = outside.read_bytes()
    p = deliver(store, ROWS)
    p.write_text(str(outside))
    with pytest.raises(sealed.SealedRunError, match='header'):
        sealed.run(p, AS_OF, str(store), log=lambda _: None)
    assert outside.read_bytes() == before and not p.exists()


def test_a_file_in_another_stores_inbox_is_left_alone(store, tmp_path):
    other = tmp_path / 'store-b'
    p = deliver(other, ROWS, register=False)
    before = p.read_bytes()
    with pytest.raises(sealed.SealedRunError, match='first'):
        sealed.run(p, AS_OF, str(store), log=lambda _: None)
    assert p.read_bytes() == before


def test_an_interrupt_while_waiting_for_the_lock_still_destroys_the_files(store, monkeypatch):
    import contextlib

    @contextlib.contextmanager
    def interrupted(root):
        raise KeyboardInterrupt
        yield
    p = deliver(store, ROWS)
    monkeypatch.setattr(sealed, 'locked', interrupted)
    with pytest.raises(KeyboardInterrupt):
        sealed.run(p, AS_OF, str(store), log=lambda _: None)
    assert list((store / '_inbox').iterdir()) == []


def test_a_file_that_was_not_overwritten_refuses_the_run(store, monkeypatch):
    real = sealed._shred
    monkeypatch.setattr(sealed, '_shred', lambda path, fd=None: (False, real(path, fd)[1]))
    with pytest.raises(sealed.SealedRunError, match='not overwritten'):
        run(store)
    rec = [json.loads(p.read_text()) for p in store.glob('*/run_record.json')]
    assert rec and rec[0]['status'] == 'refused' and rec[0]['extract']['overwritten'] is False
