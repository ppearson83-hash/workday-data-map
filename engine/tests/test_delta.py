"""INT-005: a delta run keeps a snapshot of the last delivered run outside any git checkout and sends only adds,
changes and the spec's leaver record. All data here is the engine's synthetic SCIM sample, changed in memory."""
import copy, json, os, sys
import pytest
import yaml

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import delta, host, runtime, signoff, specmodel, validate   # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCIM = os.path.join(HERE, 'examples', 'scim')
SPEC = yaml.safe_load(open(os.path.join(SCIM, 'spec.yaml')))
MAPPING = yaml.safe_load(open(os.path.join(SCIM, 'out', 'mapping.yaml')))


def clean_entries():
    """The synthetic sample without its deliberate bad row, so every run validates."""
    entries = json.load(open(os.path.join(SCIM, 'out', 'test', 'raas_sample.json')))['Report_Entry']
    return [e for e in entries if validate.validate(SPEC, runtime.render(SPEC, MAPPING, [e]))['status'] == 'pass']


def run(tmp_path, entries, monkeypatch, name, **kw):
    """One real (not synthetic) run with the sign-off check stubbed: the extract is synthetic but changed per test."""
    monkeypatch.setattr(signoff, 'check', lambda *a, **k: [])
    x = tmp_path / f'{name}.json'
    x.write_text(json.dumps({'Report_Entry': entries}))
    drop = tmp_path / 'drop' / name
    code, e = host.run(SCIM, str(x), f'dir:{drop}', str(tmp_path / 'run.jsonl'), state=str(tmp_path / 'state'), **kw)
    files = list(drop.iterdir()) if drop.exists() else []
    sent = json.loads(files[0].read_text())['Resources'] if files else []
    return code, e, sent


def test_the_scim_spec_declares_its_delta_and_the_spec_model_checks_it():
    assert specmodel.validate(SPEC) == []
    bad = copy.deepcopy(SPEC)
    bad['delta']['leaver']['keep'] = ['no_such_field']
    assert any('not a detail field' in p for p in specmodel.validate(bad))
    bad = copy.deepcopy(SPEC)
    bad['delta'] = {'key': 'external_id'}
    assert any('needs key and leaver' in p for p in specmodel.validate(bad))


def test_two_runs_over_changed_data_send_only_the_changes_and_the_leaver(tmp_path, monkeypatch):
    base = clean_entries()
    assert len(base) >= 4
    code, e, sent = run(tmp_path, base, monkeypatch, 'first')
    assert code == 0 and e['mode'] == 'delta' and (e['adds'], e['changes'], e['leavers']) == (len(base), 0, 0)
    assert len(sent) == len(base)
    snap = tmp_path / 'state' / 'scim.json'
    assert snap.exists() and oct(snap.stat().st_mode & 0o777) == '0o600'

    second = copy.deepcopy(base)
    left = second.pop(0)                                     # a leaver
    second[0]['title'] = 'Senior ' + second[0]['title']      # a change
    starter = second[1]['user_name'].replace('@', '.starter@')         # a made-up address on the sample's own domain
    new = dict(second[1], external_id='E99999', user_name=starter, email_work=starter)
    second.append(new)                                       # an add
    code, e, sent = run(tmp_path, second, monkeypatch, 'second')
    assert code == 0 and (e['adds'], e['changes'], e['unchanged'], e['leavers']) == (1, 1, len(base) - 2, 1)
    by_id = {r['externalId']: r for r in sent}
    assert set(by_id) == {second[0]['external_id'], 'E99999', left['external_id']}
    # the leaver is exactly the record the spec defines: who it was, as last sent, and active=false, nothing else
    assert by_id[left['external_id']] == {'externalId': left['external_id'], 'userName': left['user_name'], 'active': False}

    code, e, sent = run(tmp_path, second, monkeypatch, 'third')   # nothing changed since
    assert code == 0 and e['status'] == 'no_changes' and sent == []
    assert e['adds'] == e['changes'] == e['leavers'] == 0


def test_the_snapshot_holds_hashes_and_the_leaver_fields_only(tmp_path, monkeypatch):
    base = clean_entries()
    run(tmp_path, base, monkeypatch, 'first')
    snap = json.loads((tmp_path / 'state' / 'scim.json').read_text())
    for r in snap['records'].values():
        assert set(r) == {'h', 'keep'} and set(r['keep']) == {'external_id', 'user_name'}
    text = json.dumps(snap)
    for e in base:
        for k in ('given_name', 'family_name', 'title', 'department', 'manager_id'):
            if e.get(k):
                assert json.dumps(e[k])[1:-1] not in text, k
    log = (tmp_path / 'run.jsonl').read_text()
    for e in base:
        assert e['external_id'] not in log and e['user_name'] not in log


def test_a_failed_delivery_keeps_the_last_snapshot_so_the_changes_are_sent_again(tmp_path, monkeypatch):
    base = clean_entries()
    run(tmp_path, base, monkeypatch, 'first')
    before = (tmp_path / 'state' / 'scim.json').read_text()
    changed = copy.deepcopy(base)
    changed[0]['title'] = 'Changed'

    def boom(*a, **k):
        raise host.RunError('delivery_failed', 'stub', host.EXIT_DELIVERY)
    monkeypatch.setattr(host, 'deliver', boom)
    code, e, _ = run(tmp_path, changed, monkeypatch, 'second')
    assert code == host.EXIT_DELIVERY and (tmp_path / 'state' / 'scim.json').read_text() == before


@pytest.mark.parametrize('where', ['repo', 'public', 'checkout'])
def test_the_run_fails_when_the_state_folder_is_inside_a_git_checkout(tmp_path, monkeypatch, where):
    monkeypatch.setattr(signoff, 'check', lambda *a, **k: [])
    repo = os.path.realpath(os.path.join(HERE, '..'))
    state = {'repo': os.path.join(HERE, 'state'), 'public': os.path.join(repo, 'public', 'state'),
             'checkout': str(tmp_path / 'customer' / 'state')}[where]
    (tmp_path / 'customer' / '.git').mkdir(parents=True)
    x = tmp_path / 'x.json'
    x.write_text(json.dumps({'Report_Entry': clean_entries()}))
    code, e = host.run(SCIM, str(x), f'dir:{tmp_path / "drop"}', str(tmp_path / 'run.jsonl'), state=state)
    assert code == host.EXIT_REFUSED and 'git checkout' in e['error'] and not os.path.exists(state)
    assert not (tmp_path / 'drop').exists()


def test_a_short_extract_is_not_sent_as_mass_leavers(tmp_path, monkeypatch):
    base = clean_entries()
    run(tmp_path, base, monkeypatch, 'first')
    code, e, sent = run(tmp_path, base[:1], monkeypatch, 'short')
    assert code == host.EXIT_REFUSED and 'leavers' in e['error'] and sent == []
    code, e, sent = run(tmp_path, base[:1], monkeypatch, 'allowed', allow_mass_leavers=True)
    assert code == 0 and e['leavers'] == len(base) - 1


def test_a_blank_or_repeated_key_and_a_spec_without_delta_are_refused(tmp_path, monkeypatch):
    base = clean_entries()
    for bad in ([dict(base[0], external_id='')], [base[0], dict(base[1], external_id=base[0]['external_id'])]):
        with pytest.raises(delta.DeltaError):
            delta.plan(SPEC, MAPPING, bad, {}, None)
    no_delta = {k: v for k, v in SPEC.items() if k != 'delta'}
    with pytest.raises(delta.DeltaError, match='no delta block'):
        delta.plan(no_delta, MAPPING, base, {}, None)
    with pytest.raises(delta.DeltaError, match='another spec'):
        p = tmp_path / 's.json'
        p.write_text(json.dumps({'format': 1, 'spec_id': 'other', 'key': 'external_id', 'records': {}}))
        delta.load(str(p), SPEC['spec_id'], 'external_id')


def test_a_full_run_is_unchanged_without_a_state_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(signoff, 'check', lambda *a, **k: [])
    x = tmp_path / 'x.json'
    x.write_text(json.dumps({'Report_Entry': clean_entries()}))
    code, e = host.run(SCIM, str(x), f'dir:{tmp_path / "drop"}', str(tmp_path / 'run.jsonl'))
    assert code == 0 and e['mode'] == 'full' and 'adds' not in e


def test_a_leaver_that_would_fail_the_spec_is_refused_before_any_run(tmp_path, monkeypatch):
    bad = copy.deepcopy(SPEC)
    bad['delta']['leaver']['keep'] = ['external_id']             # userName is mandatory and would be blank
    with pytest.raises(delta.DeltaError, match='mandatory field blank'):
        delta.config(bad, MAPPING)
    bad = copy.deepcopy(SPEC)
    bad['delta']['leaver']['set'] = {'active': 'no'}              # not one of active's allowed codes
    with pytest.raises(delta.DeltaError, match='allowed codes'):
        delta.config(bad, MAPPING)


def test_a_snapshot_with_other_leaver_fields_is_refused(tmp_path):
    p = tmp_path / 's.json'
    p.write_text(json.dumps({'format': 1, 'spec_id': SPEC['spec_id'], 'key': 'external_id', 'keep': ['external_id'], 'records': {}}))
    with pytest.raises(delta.DeltaError, match='another spec'):
        delta.load(str(p), SPEC['spec_id'], 'external_id', ['external_id', 'user_name'])


def test_nothing_is_delivered_when_the_snapshot_cannot_be_written(tmp_path, monkeypatch):
    (tmp_path / 'afile').write_text('x')
    monkeypatch.setattr(signoff, 'check', lambda *a, **k: [])
    x = tmp_path / 'x.json'
    x.write_text(json.dumps({'Report_Entry': clean_entries()}))
    code, e = host.run(SCIM, str(x), f'dir:{tmp_path / "drop"}', str(tmp_path / 'run.jsonl'), state=str(tmp_path / 'afile' / 'state'))
    assert code == host.EXIT_REFUSED and 'cannot be written' in e['error'] and not (tmp_path / 'drop').exists()
    code, e = host.run(SCIM, str(x), f'dir:{tmp_path / "drop"}', str(tmp_path / 'run.jsonl'), state='')
    assert code == host.EXIT_REFUSED and 'empty' in e['error'] and not (tmp_path / 'drop').exists()


def test_one_or_two_leavers_in_a_small_population_are_normal(tmp_path, monkeypatch):
    base = clean_entries()[:2]
    run(tmp_path, base, monkeypatch, 'first')
    code, e, sent = run(tmp_path, [], monkeypatch, 'both_left')
    assert code == 0 and e['leavers'] == 2 and {r['active'] for r in sent} == {False}
