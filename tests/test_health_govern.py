"""TH-016: governance of backlog/health/checks.json. The committed catalogue passes; every rule is shown to bite."""
import copy, importlib.util, json, os, subprocess, sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


hg = _load('health_govern', 'pipeline', 'health_govern.py')
hs = _load('health_score_g', 'backlog', 'health', 'score.py')
library = _load('benchmark_library', 'assessment', 'benchmarks', 'library.py')

CATALOGUE, LOCK, LIMITS = hg.load_json(hg.CATALOGUE), hg.load_json(hg.LOCK), hg.load_json(hg.LIMITS)
TABLES, OPERATIONS = hg.load_tables(), hg.load_operations()
PERSONA_IDS = hg.load_persona_ids(CATALOGUE)


AUTO = object()


def govern(cat, lock=AUTO, limits=LIMITS):
    """Every problem. By default a properly bumped change is checked against the lock --accept would write, so a
    test sees only the rule it breaks; pass lock=LOCK to see what CI says before --accept."""
    if lock is AUTO:
        try:
            lock = hg.accept(cat, LOCK)
        except ValueError:
            lock = LOCK
    return hg.govern(cat, lock, limits, TABLES, OPERATIONS, PERSONA_IDS)


def changed(edit, bump=True):
    """A copy of the catalogue after edit(cat), with the version raised unless bump=False."""
    cat = copy.deepcopy(CATALOGUE)
    edit(cat)
    if bump:
        cat['catalogue_version'] = '99.0'
    return cat


def rules(errs):
    return {e.split(':')[0] for e in errs}


def by_id(cat, cid):
    return next(c for c in cat['checks'] if c['id'] == cid)


def test_committed_catalogue_passes():
    assert govern(CATALOGUE) == []
    r = subprocess.run([sys.executable, hg.__file__], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_run_sh_runs_the_check_before_publishing_the_catalogue():
    sh = open(os.path.join(ROOT, 'pipeline', 'run.sh'), encoding='utf-8').read()
    assert 0 < sh.index('pipeline/health_govern.py') < sh.index('pipeline/health_checks.py backlog')


# ---- tables and operations ----

def test_unknown_table_fails():
    errs = govern(changed(lambda c: c['checks'][0]['tables'].append('no_such_table')))
    assert errs == ["tables: HC-C-001 names table 'no_such_table', which is not in data/tables.parquet"]


def test_write_operation_fails():
    write = next(n for n, ro in OPERATIONS.items() if not ro and '_put_' in n)
    errs = govern(changed(lambda c: by_id(c, 'HC-C-003')['query'].update(source=f'SOAP {write}')))
    assert errs == [f'operations: HC-C-003 names {write}, which is not marked read_only in workday_api_operations.csv']


def test_operation_not_in_the_list_fails():
    def edit(c):
        q = by_id(c, 'HC-C-003')['query']
        q['source'] += '; human_resources_get_made_up_thing'
    errs = govern(changed(edit))
    assert errs == ['operations: HC-C-003 names human_resources_get_made_up_thing, which is not in workday_api_operations.csv']


def test_operations_with_hyphens_are_recognised():
    assert OPERATIONS['human_resources_get_user-based_security_group_assignments'] is True
    named, unknown = hg.operation_tokens('SOAP human_resources_get_user-based_security_group_assignments and '
                                         'human_resources_put_user-based_security_group_assignments', OPERATIONS, TABLES)
    assert len(named) == 2 and unknown == []


def test_soap_check_without_an_operation_and_unknown_query_type_fail():
    errs = govern(changed(lambda c: by_id(c, 'HC-C-003')['query'].update(source='some SOAP call')))
    assert errs == ['operations: HC-C-003 is a SOAP check but names no operation from workday_api_operations.csv']
    errs = govern(changed(lambda c: by_id(c, 'HC-C-003')['query'].update(type='EIB')))
    assert len(errs) == 1 and errs[0].startswith("operations: HC-C-003 has query type 'EIB'")
    rest = next(c['id'] for c in CATALOGUE['checks'] if c['query']['type'] == 'REST')
    errs = govern(changed(lambda c: by_id(c, rest)['query'].update(source='POST /workers')))
    assert errs == [f'operations: {rest} is a REST check whose source names a write method']


# ---- severity and pillar shares ----

def test_too_many_severity_5_fails():
    def edit(c):
        for x in c['checks']:
            if x['severity'] == 4:
                x['severity'] = 5
    errs = govern(changed(edit))
    assert len(errs) == 1 and errs[0].startswith('shape: ') and 'the limit is 15% (HG-SEV-TOP)' in errs[0]


def test_severity_5_limit_is_exact():
    cat = {'checks': [{'id': f'HC-D-{i:03d}', 'pillar': p, 'severity': 5 if i < 3 else 2}
                      for i, p in enumerate(['data'] * 8 + ['config'] * 6 + ['integration'] * 6)]}
    assert hg.check_shape(cat, LIMITS) == []          # 3 of 20 is exactly 15%
    cat['checks'][3]['severity'] = 5                   # 4 of 20 is 20%
    assert len(hg.check_shape(cat, LIMITS)) == 1


def test_thin_pillar_fails():
    def edit(c):
        keep = [x for x in c['checks'] if x['pillar'] != 'integration']
        thin = [x for x in c['checks'] if x['pillar'] == 'integration'][:12]
        gone = [x for x in c['checks'] if x['pillar'] == 'integration'][12:]
        c['checks'] = keep + thin
        c['retired'] = [{'id': x['id'], 'retired_in': '99.0', 'reason': 'test', 'source_checks': x['source_checks']} for x in gone]
    errs = govern(changed(edit))
    assert len(errs) == 1 and errs[0].startswith('shape: pillar integration has 12 of ') and 'floor is 20% (HG-PILLAR-MIN)' in errs[0]


def test_limits_come_from_the_sourced_entries():
    limits = copy.deepcopy(LIMITS)
    limits['entries'][0]['thresholds']['max_share'] = 0.05
    assert rules(govern(CATALOGUE, limits=limits)) == {'shape'}
    assert hg.limit(LIMITS, 'HG-SEV-TOP', 'max_share') == 0.15 and hg.limit(LIMITS, 'HG-PILLAR-MIN', 'min_share') == 0.2


# ---- ids: stable, retired not removed ----

def test_removed_id_fails_and_retired_id_passes():
    victim = CATALOGUE['checks'][-1]

    def remove(c):
        c['checks'] = c['checks'][:-1]
    errs = govern(changed(remove))
    assert f'ids: {victim["id"]} was removed or renumbered; ids are stable, so move it to "retired" with a reason instead' in errs

    def retire(c):
        remove(c)
        c['retired'] = [{'id': victim['id'], 'retired_in': '99.0', 'reason': 'superseded', 'source_checks': victim['source_checks']}]
    errs = govern(changed(retire), lock=LOCK)
    assert rules(errs) == {'version'} and 'run pipeline/health_govern.py --accept' in errs[0]  # only the lock is stale
    lock = hg.accept(changed(retire), LOCK)
    assert govern(changed(retire), lock=lock) == [] and victim['id'] in lock['ids']


def _retire(cid, version):
    def edit(c):
        gone = by_id(c, cid)
        c['checks'] = [x for x in c['checks'] if x['id'] != cid]
        c['retired'] = [{'id': cid, 'retired_in': version, 'reason': 'superseded', 'source_checks': gone['source_checks']}]
        c['catalogue_version'] = version
    return edit


def test_retired_id_cannot_come_back():
    """Retire HC-C-005 in 0.8 and accept; in 0.9 delete it from retired and re-add it with a new meaning."""
    v3 = changed(_retire('HC-C-005', '0.8'), bump=False)
    lock3 = hg.accept(v3, LOCK)
    assert lock3['retired_ids'] == {'HC-C-005': '0.8'} and govern(v3, lock=lock3) == []

    def reissue(c):
        c['checks'].append(dict(copy.deepcopy(by_id(CATALOGUE, 'HC-C-005')), title='Something else'))
        c['retired'] = []
        c['catalogue_version'] = '0.9'
    v4 = copy.deepcopy(v3); reissue(v4)
    errs = govern(v4, lock=lock3)
    assert any('ids: HC-C-005 was retired in 0.8 and is active again' in e for e in errs)
    with pytest.raises(ValueError, match='HC-C-005 was retired in 0.8 and is active again'):
        hg.accept(v4, lock3)

    v4b = copy.deepcopy(v3); v4b['retired'] = []; v4b['catalogue_version'] = '0.9'   # quietly forgotten
    assert any('HC-C-005 was retired in 0.8 but is no longer listed under "retired"' in e for e in govern(v4b, lock=lock3))
    with pytest.raises(ValueError, match='no longer listed'):
        hg.accept(v4b, lock3)

    v4c = copy.deepcopy(v3); v4c['retired'][0]['retired_in'] = '0.9'; v4c['catalogue_version'] = '0.9'
    assert any('its retired_in cannot change to 0.9' in e for e in govern(v4c, lock=lock3))

    v4d = copy.deepcopy(v3); _retire('HC-C-006', '0.9')(v4d)          # a later release keeps the memory
    v4d['retired'] = v3['retired'] + v4d['retired']
    lock4 = hg.accept(v4d, lock3)
    assert lock4['retired_ids'] == {'HC-C-005': '0.8', 'HC-C-006': '0.9'} and govern(v4d, lock=lock4) == []


def test_retired_in_must_be_the_version_that_retires():
    wrong = changed(_retire('HC-C-005', '9.9'), bump=False)
    wrong['catalogue_version'] = '0.8'
    msg = 'ids: HC-C-005 is newly retired, so its retired_in must be this catalogue_version (0.8), not 9.9'
    assert msg in govern(wrong, lock=LOCK)
    with pytest.raises(ValueError, match='newly retired'):
        hg.accept(wrong, LOCK)
    assert LOCK['retired_ids'] == {}


def test_renumbered_id_fails():
    def edit(c):
        c['checks'][0]['id'] = 'HC-C-031'
    errs = govern(changed(edit))
    assert 'ids: HC-C-001 was removed or renumbered; ids are stable, so move it to "retired" with a reason instead' in errs


TOP_I = max(i for i in LOCK['ids'] if i.startswith('HC-I-'))


def test_reused_or_malformed_ids_fail():
    def reuse(c):
        c['retired'] = [{'id': 'HC-C-001', 'retired_in': '99.0', 'reason': 'x'}]
    assert any('both active and retired' in e for e in govern(changed(reuse)))

    def fill_gap(c):  # retire HC-I-020 in one release, then try to issue a lower free number in the next
        new = copy.deepcopy(c['checks'][-1]); new['id'] = 'HC-I-015'; new['source_checks'] = []
        c['checks'] = [x for x in c['checks'] if x['id'] != 'HC-I-015'] + [new]
    lock = dict(LOCK, ids=[i for i in LOCK['ids'] if i != 'HC-I-015'])
    assert any(f'new id HC-I-015 is not above the highest number already issued ({TOP_I})' in e
               for e in hg.check_ids(changed(fill_gap), lock))

    def wrong_letter(c):
        c['checks'][0]['pillar'] = 'data'
    assert any('carries the letter for config' in e for e in govern(changed(wrong_letter)))

    def twice(c):
        c['checks'].append(copy.deepcopy(c['checks'][0]))
    assert any('HC-C-001 appears twice' in e for e in govern(changed(twice)))
    assert any('needs a reason and retired_in' in e
               for e in hg.check_ids(dict(CATALOGUE, retired=[{'id': 'HC-C-099'}])))


def test_a_new_check_gets_the_next_number():
    def add(c):
        new = copy.deepcopy(by_id(c, TOP_I)); new['id'] = f'HC-I-{int(TOP_I[5:]) + 1:03d}'; new['source_checks'] = []
        c['checks'].append(new)
    assert rules(govern(changed(add), lock=LOCK)) == {'version'}  # valid; only waits for --accept
    assert govern(changed(add)) == []


# ---- persona checks: merged or dropped ----

def test_every_persona_check_is_merged_or_dropped():
    assert len(PERSONA_IDS) == 120 and hg.check_personas(CATALOGUE, PERSONA_IDS) == []

    def lose(c):
        c['dropped'] = c['dropped'][1:]
    assert 'personas: CFO-HC-05 is neither merged into a check (source_checks) nor listed under dropped' in govern(changed(lose))

    def both(c):
        c['checks'][0]['source_checks'].append('CFO-HC-05')
    assert any('CFO-HC-05 is both merged (HC-C-001) and dropped' in e for e in govern(changed(both)))

    def invent(c):
        c['checks'][0]['source_checks'].append('CFO-HC-999')
    assert 'personas: CFO-HC-999 is cited by the catalogue but is not in the raw persona input' in govern(changed(invent))


# ---- thresholds carry a source tag in the ASM-007 library format ----

def test_every_threshold_has_a_source_tag_in_the_library_format():
    assert hg.BASIS_TYPES == library.TYPES
    lib_entry = library.load()['entries'][0]
    for c in CATALOGUE['checks']:
        b = c['threshold_basis']
        assert b['type'] in library.TYPES and b['citation'].strip(), c['id']
        assert set(b['population']) == set(lib_entry['population']) - {'note'}, c['id']
    for e in LIMITS['entries']:  # the governance limits themselves are sourced the same way
        assert {'id', 'type', 'citation', 'thresholds', 'population'} <= set(e) and e['type'] in library.TYPES
        assert set(hg.POPULATION_KEYS) <= set(e['population'])


@pytest.mark.parametrize('edit, want', [
    (lambda b: b.pop('citation'), 'has no citation'),
    (lambda b: b.update(type='guess'), "has type 'guess'"),
    (lambda b: b.update(population={}), 'does not record its population'),
])
def test_bad_source_tag_fails(edit, want):
    errs = govern(changed(lambda c: edit(c['checks'][0]['threshold_basis'])))
    assert len(errs) == 1 and errs[0].startswith('basis: HC-C-001') and want in errs[0]


def test_missing_source_tag_or_threshold_fails():
    errs = govern(changed(lambda c: c['checks'][0].pop('threshold_basis')))
    assert errs == ['basis: HC-C-001 has no threshold_basis, so its threshold is uncited']
    errs = govern(changed(lambda c: c['checks'][0]['threshold'].update(amber=' ')))
    assert errs == ['basis: HC-C-001 lacks a green, amber or red threshold']
    limits = copy.deepcopy(LIMITS)
    limits['entries'][1]['citation'] = ''
    assert govern(CATALOGUE, limits=limits) == ['basis: governance.json HG-PILLAR-MIN has no citation']


# ---- version bump and restatement ----

def test_change_without_a_version_bump_fails():
    errs = govern(changed(lambda c: c['checks'][0].update(severity=4), bump=False))
    assert len(errs) == 1 and errs[0].startswith('version: the catalogue changed but catalogue_version is still')
    errs = govern(changed(lambda c: c['checks'][0]['threshold'].update(red='any'), bump=False))
    assert rules(errs) == {'version'}
    errs = govern(changed(lambda c: c.update(catalogue_version='0.1'), bump=False))  # going back is not a bump either
    assert rules(errs) == {'version'}


def test_bump_needs_the_lock_and_accept_refuses_an_unbumped_change():
    cat = changed(lambda c: c['checks'][0].update(severity=4))
    errs = govern(cat, lock=LOCK)
    assert errs == ['version: catalogue 99.0 is not recorded in the lock; run pipeline/health_govern.py --accept and commit it']
    lock = hg.accept(cat, LOCK)
    assert govern(cat, lock=lock) == []
    assert [h['catalogue_version'] for h in lock['history']] == [h['catalogue_version'] for h in LOCK['history']] + ['99.0']
    with pytest.raises(ValueError, match='bump it above'):
        hg.accept(changed(lambda c: c['checks'][0].update(severity=4), bump=False), LOCK)
    with pytest.raises(ValueError, match='nothing in the catalogue changed'):
        hg.accept(changed(lambda c: None), LOCK)
    assert any('same content' in e for e in govern(changed(lambda c: None)))
    assert hg.accept(CATALOGUE, LOCK) is LOCK


def test_fingerprint_ignores_layout_only():
    shuffled = copy.deepcopy(CATALOGUE)
    shuffled['checks'] = [dict(reversed(list(c.items()))) for c in reversed(shuffled['checks'])]
    shuffled['notes'] = []
    assert hg.fingerprint(shuffled) == hg.fingerprint(CATALOGUE) == LOCK['fingerprint']
    assert hg.version_key('0.10') > hg.version_key('0.9')


def test_hand_edited_lock_fails():
    lock = dict(LOCK, fingerprint='0' * 64)
    assert any('write it with --accept, not by hand' in e for e in govern(CATALOGUE, lock=lock))
    assert govern(CATALOGUE, lock=None) == ['version: backlog/health/catalogue_lock.json is missing; run pipeline/health_govern.py --accept']


def test_lock_matches_the_published_catalogue_version():
    trimmed = json.load(open(os.path.join(ROOT, 'health', 'catalogue.json'), encoding='utf-8'))
    assert trimmed['catalogue_version'] == CATALOGUE['catalogue_version'] == LOCK['catalogue_version']
    assert len(LOCK['history']) >= 2 and LOCK['history'][0]['catalogue_version'] == '0.1'


def test_a_version_bump_forces_restatement():
    """A run scored under the version before this one cannot be compared until it is restated under the new one."""
    previous = LOCK['history'][-2]['catalogue_version']
    old_catalogue = dict(CATALOGUE, catalogue_version=previous)
    results = {c['id']: {'status': 'green'} for c in CATALOGUE['checks']}
    snap = lambda run, at: {'run_id': run, 'extracted_at': at, 'results': results}
    params = {'materiality': {'overall': 1000000}, 'currency': 'GBP', 'set_by': 'cfo', 'set_at': '2026-12-01'}
    before = hs.run_record(old_catalogue, snap('r1', '2026-11-01T00:00:00Z'), params)
    after = hs.run_record(CATALOGUE, snap('r2', '2026-12-01T00:00:00Z'), params)
    assert before['catalogue_version'] != after['catalogue_version']
    with pytest.raises(hs.NotComparable):
        hs.explain_runs(CATALOGUE, before, after)
    restated = hs.restate(before, CATALOGUE, restated_at='2026-12-02T00:00:00Z')
    assert restated['restated'] is True and restated['restates']['catalogue_version'] == previous
    assert restated['catalogue_version'] == CATALOGUE['catalogue_version'] and before['restated'] is False
    hs.explain_runs(CATALOGUE, restated, after)  # like for like now


def test_accept_cli_writes_nothing_when_up_to_date():
    before = open(hg.LOCK, 'rb').read()
    r = subprocess.run([sys.executable, hg.__file__, '--accept'], capture_output=True, text=True)
    assert r.returncode == 0 and open(hg.LOCK, 'rb').read() == before
