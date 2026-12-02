"""ASM-025: the event extract step. The pages here are the synthetic event history (assessment/events/synthetic_events.py)
dressed the way the WQL data endpoint returns rows, with the field names of the real data sources, and with the things
that must never load planted in them: worker ids as people, names, comments and amounts."""
import copy
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'assessment'))
sys.path.insert(0, str(ROOT / 'assessment' / 'connector'))
sys.path.insert(0, str(ROOT / 'assessment' / 'events'))
import connector as cx  # noqa: E402
import demo_pull as dp  # noqa: E402
import engine  # noqa: E402
import event_extract as evx  # noqa: E402
import run_events  # noqa: E402
import synthetic  # noqa: E402
import synthetic_events  # noqa: E402

AS_OF = '2026-12-01'
TODAY = dt.date(2026, 12, 1)
NOW = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)
PACK = json.loads((ROOT / 'assessment/packs/events.json').read_text())
MAPPINGS = evx.load_mappings()
SALT = 'ab' * 32
NAME, COMMENT, AMOUNT = 'Jane Example', 'Please approve before Friday', '98765.43'
HOST, TENANT, CLIENT = 'acme-services1.myworkday.com', 'acme_demo7', 'TestClientIdNotReal01'
ENV = {'MIGRATE_SETTINGS': json.dumps({'WORKDAY_SERVICES_HOST': HOST, 'WORKDAY_TENANT_URL': f'https://impl.myworkday.com/{TENANT}',
                                       'WORKDAY_CLIENT_ID': CLIENT}),
       'WORKDAY_MIGRATE_CLIENT_SECRET': 'test-not-real-client-secret-0001', 'WORKDAY_REFRESH_TOKEN': 'test-not-real-refresh-token-0001',
       'GITHUB_ACTIONS': 'true', 'GITHUB_WORKFLOW': 'assessment-pull', 'GITHUB_EVENT_NAME': 'workflow_run'}


def person(wid):
    return {'descriptor': NAME, 'id': wid}


def label(text):
    return {'descriptor': text, 'id': f'{abs(hash(text)) % 10 ** 8:08x}'}


@pytest.fixture(scope='module')
def workers():
    return synthetic.build()[0]


@pytest.fixture(scope='module')
def bp_pages(workers):
    """One WQL row per business process instance, as businessProcessTransactions returns them. Finished instances
    carry their dates and status; twelve more are still in progress awaiting one of six managers, ten awaiting one
    of five HR partners."""
    steps, _ = synthetic_events.build(workers, AS_OF)
    by = {}
    for s in steps['bp_step']:
        by.setdefault((s['process'], s['instance']), []).append(s)
    ids = [w['id'] for w in workers]
    rows = []
    for n, ((proc, inst), ss) in enumerate(sorted(by.items())):
        if any(s['outcome'] == 'open' for s in ss):
            continue
        r = {'workdayID': f'evt{n:05d}', 'businessProcessType': label(proc), 'dateAndTimeInitiated': ss[0]['started'] + 'T08:00:00.000Z',
             'dateAndTimeCompleted': ss[-1]['completed'] + 'T17:30:00.000Z', 'transactionStatus': label('Successfully Completed'),
             'status': 'Successfully Completed', 'sentBack': any(s['outcome'] == 'sent_back' for s in ss),
             'initiator': person(ids[n % 50]), 'worker': person(ids[(n + 7) % 50]), 'manager1': [person(ids[n % 6])],
             'comments': [label(COMMENT)], 'proposedPay': {'currency': 'USD', 'value': AMOUNT}, 'daysSinceInitiated': 12}
        rows.append(r)
    rows[0].update(transactionStatus=label('Rescinded'), dateRescinded='2026-10-02')
    rows[1].update(transactionStatus=label('Canceled'))
    del rows[2]['dateAndTimeCompleted']
    rows[2].update(transactionStatus=label('Process Terminated'))        # ended, with no end date: kept, zero length
    rows[3].update(transactionStatus=label('Incomplete'))                # a status the mapping does not list
    for i in range(12):
        m = ids[i % 6]
        rows.append({'workdayID': f'open{i:03d}', 'businessProcessType': label('Hire'), 'dateAndTimeInitiated': '2026-10-20T09:00:00.000Z',
                     'transactionStatus': label('In Progress'), 'businessProcessStepAwaitingAction': label('Approval by Manager'),
                     'assignmentDate': '2026-11-10' if i % 2 else '2026-11-28', 'awaitingPersons': [person(m)], 'manager1': [person(m)],
                     'HRPartner': [person(ids[40])], 'worker': person(ids[20 + i]), 'comments': [label(COMMENT)]})
    for i in range(10):                    # a second group, so the engine's secondary suppression leaves one to show
        h = ids[40 + i % 5]
        rows.append({'workdayID': f'openhr{i:03d}', 'businessProcessType': label('Change Job'), 'dateAndTimeInitiated': '2026-11-25T09:00:00.000Z',
                     'transactionStatus': label('In Progress'), 'businessProcessStepAwaitingAction': label('Review by HR Partner'),
                     'awaitingPersons': [person(h)], 'HRPartner': [person(h), person(ids[46])], 'manager1': [person(ids[i % 6])]})
    rows.append({'workdayID': 'open-self', 'businessProcessType': label('Request Time Off'), 'dateAndTimeInitiated': '2026-11-20',
                 'transactionStatus': label('In Progress'), 'businessProcessStepAwaitingAction': label('To Do: Upload document'),
                 'awaitingPersons': [person(ids[33])], 'worker': person(ids[33])})
    rows.append({'workdayID': 'open-step', 'businessProcessType': label('Change Job'), 'dateAndTimeInitiated': '2026-11-20',
                 'transactionStatus': label('In Progress'), 'businessProcessStepAwaitingAction': label('Review by HR Partner')})
    rows += [dict(rows[5]), {'businessProcessType': label('Hire')}]       # a repeat, and a row with no id
    return rows


@pytest.fixture(scope='module')
def close_pages(workers):
    """Ledger period status rows as a history: each period opens, closes, is reopened a day before its real close
    and closes again; the newest period was closed by mistake and is open again."""
    extra, _ = synthetic_events.build(workers, AS_OF)
    rows = []
    for c in extra['period_close']:
        closed = dt.date.fromisoformat(c['closed'])
        log = [('Open', f"{c['period_end'][:8]}01T08:00:00.000Z"), ('Closed', f'{closed - dt.timedelta(days=2)}T18:00:00.000Z'),
               ('Open', f'{closed - dt.timedelta(days=1)}T09:00:00.000Z'), ('Closed', f'{closed}T23:10:00.000Z')]
        for status, moment in reversed(log):                       # the order of the rows must not matter
            rows.append({'ledgerPeriod': label(f"Actuals {c['period']}"), 'ledgerPeriodStatus': label(status), 'lastUpdateDate': moment,
                         'fiscalPeriodEndDate': c['period_end'], 'lastUpdatedBy': NAME})
    rows += [{'ledgerPeriod': label('Actuals 2026-12'), 'ledgerPeriodStatus': label('Closed'), 'lastUpdateDate': '2026-11-01T10:00:00Z',
              'fiscalPeriodEndDate': '2026-12-31'},
             {'ledgerPeriod': label('Actuals 2026-12'), 'ledgerPeriodStatus': label('Open'), 'lastUpdateDate': '2026-11-01T10:05:00Z',
              'fiscalPeriodEndDate': '2026-12-31'}]
    return rows


GATED = ('workdayID', 'dateAndTimeInitiated', 'dateAndTimeCompleted', 'transactionStatus')


def gated(rows):
    """The rows as a gated pull returns them today: only the four fields the plan lets the query select."""
    return [{k: v for k, v in r.items() if k in GATED} for r in rows]


def _tables(bp_pages, close_pages, workers, mappings=MAPPINGS, **more):
    return evx.shape({'bp_step': bp_pages, 'period_close': close_pages, **more}, mappings, SALT, worker_ids={w['id'] for w in workers})


def _run(tables, workers, observed=None):
    res = engine.run_pack(PACK, workers, AS_OF, 's', extra=tables)
    return {r['id']: r for r in (evx.qualify(res, observed) if observed else res)['results']}


# ---------------------------------------------------------------- mappings ---------------------------------------

def test_a_mapping_outside_the_shape_is_refused(tmp_path):
    assert set(MAPPINGS) == {'bp_step', 'period_close', 'journal'} and set(evx.GAPS) == {'time_block'}
    assert set(evx.ROLES) | set(evx.GAPS) == set(engine.EXTRA)
    base = json.loads((evx.MAPPINGS / 'bp_step_wql.json').read_text())
    breaks = [lambda m: m.update(table='payroll'), lambda m: m.update(table='time_block'),
              lambda m: m['fields'].update(amount={'field': 'proposedPay'}),          # an input the shape does not know
              lambda m: m['fields'].update(comment={'field': 'comments'}),
              lambda m: m['fields'].pop('status'), lambda m: m['fields']['process'].update(field='a b'),
              lambda m: m.update(data_source='x; DROP'), lambda m: m.update(where_field='1=1 OR x'),
              lambda m: m['outcomes'].append(['done', 'finished']), lambda m: m['step_roles'].append(['boss', 'boss'])]
    for breakit in breaks:
        bad = copy.deepcopy(base)
        breakit(bad)
        f = tmp_path / 'm.json'
        f.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            evx.load_mapping(f)
    text = ''.join(p.read_text() for p in evx.MAPPINGS.glob('*.json'))
    assert not re.search(r'[a-z0-9-]+\.(myworkday|workday)\.com|\b[0-9a-f]{32}\b', text), 'no tenant host or instance id in a mapping'


def test_a_gated_read_selects_only_fields_the_plan_names(workers):
    for name, table, want in (('demo-events-bp', 'bp_step', ['workdayID', 'dateAndTimeInitiated', 'dateAndTimeCompleted', 'transactionStatus']),
                              ('demo-events-close', 'period_close', ['ledgerPeriod', 'ledgerPeriodStatus', 'lastUpdateDate', 'fiscalPeriodEndDate'])):
        t = dp.load_template(name)
        assert t['kind'] == 'events' and t['run']['tenant'] == {'host': None, 'name': None} and t['run']['run_id'] is None
        m = MAPPINGS[table]
        assert t['mapping'] == f'{table}_wql.json'
        plan = cx.planmod.build_plan(t['run']['packs'])
        pf = set(plan['fields'])
        assert evx.outside_plan(m, pf) == []
        assert evx.fields(m, pf) == want
        q = evx.query(m, pf, TODAY)
        assert '*' not in q and cx.wql_fields(q) == want and cx.planmod.wql_froms(q) == [m['data_source']]
        assert m['read_source'] in cx.source_covers(plan)
        for role, spec in m['fields'].items():                     # no person field is ever in a gated query
            if evx.ROLES[table][role][0] == 'persons':
                assert spec.get('field') not in want
    assert evx.query(MAPPINGS['bp_step'], set(), TODAY).endswith(' WHERE dateInitiated >= "2025-12-01"')
    bp = evx.scope(MAPPINGS['bp_step'], set(cx.planmod.build_plan(['BP-02', 'BP-06'])['fields']), TODAY)
    assert bp[0] == ('Workday data source businessProcessTransactions: one row per business process instance of every business '
                     'process type, not performance reviews only.')
    assert bp[1].startswith('Fields selected, and no others: workdayID (the row key') and bp[1].endswith(
        'dateAndTimeInitiated, dateAndTimeCompleted, transactionStatus.')
    assert bp[2] == 'Filtered on dateInitiated (not selected): rows on or after 2025-12-01 only.'
    assert len(evx.scope(MAPPINGS['period_close'], None, TODAY)) == 2, 'no window: no filter sentence'
    # with no plan field for the dates, the needed inputs cannot be read and the pull is refused before it starts
    assert evx.outside_plan(MAPPINGS['bp_step'], set()) == ['initiated', 'status']
    assert not list(dp.TEMPLATES.glob('*journal*')) and not list(dp.TEMPLATES.glob('*time*')), 'no template for a table the plan cannot name'


# ---------------------------------------------------------------- shaping ----------------------------------------

def test_the_loader_accepts_the_shaped_tables_and_bp_02_and_fin_03_produce_a_figure(bp_pages, close_pages, workers):
    tables, observed = _tables(bp_pages, close_pages, workers)
    assert set(tables) == {'bp_step', 'period_close'} and observed['bp_step']['instance_only'] is False
    for t, rows in tables.items():
        assert rows and all(list(r) == engine.EXTRA[t] for r in rows)
    res = _run(tables, workers, observed)                          # raises if the loader refuses anything
    bp02, bp06, fin03 = res['ASM-EV-BP-02'], res['ASM-EV-BP-06'], res['ASM-EV-FIN-03']
    # the awaiting step and its assignment date were read, so BP-02 has a figure, with the mix it rests on stated
    assert bp02['metric'] is not None and 0 < bp02['metric'] < 1 and bp02['status'] in ('green', 'amber', 'red')
    assert bp02['note'] == evx.MIXED_NOTE
    assert fin03['metric'] is not None and 5 <= fin03['metric'] <= 6 and fin03['status'] == 'amber'
    assert bp06['metric'] is not None and bp06['metric'] > 0
    shown = [d for d in bp02['detail'] if d['step'] == 'Approval by Manager']
    assert len(shown) == 1 and shown[0]['waiting_on'] == 'manager' and shown[0]['n'] == 6 and shown[0]['over_a_week'] == 6
    assert all(d['n'] >= engine.MIN_COHORT for d in bp02['detail']), 'a step fewer than five people handle is not shown'
    assert next(d['value'] for d in fin03['detail'] if d['measure'] == 'periods still open') == 1
    assert res['ASM-EV-PSA-01']['status'] == 'not_assessable'


def test_instance_level_rows_never_give_bp_02_a_colour(bp_pages, workers):
    """A gated pull today reads no awaiting step and no assignment date: every row is an end-to-end duration, so
    BP-02 (a wait on a step) is not assessable, with the reason in the results and the report. BP-06 stands."""
    tables, observed = evx.shape({'bp_step': gated(bp_pages)}, MAPPINGS, SALT)
    assert observed['bp_step']['instance_only'] is True
    raw = engine.run_pack(PACK, workers, AS_OF, 's', extra=tables)
    assert next(r for r in raw['results'] if r['id'] == evx.BP02)['status'] in ('green', 'amber', 'red'), 'what the engine alone would publish'
    res = {r['id']: r for r in evx.qualify(raw, observed, windowed={'bp_step'})['results']}
    bp02, bp06 = res[evx.BP02], res[evx.BP06]
    assert (bp02['status'], bp02['metric'], bp02['detail'], bp02['note']) == ('not_assessable', None, [], evx.INSTANCE_ONLY)
    assert bp06['metric'] is not None and bp06['status'] in ('green', 'amber', 'red')
    assert bp06['note'] == evx.WINDOW_NOTE, 'the date window drops old instances, open ones included: said in the result'
    text = run_events.render({'as_of': AS_OF, 'results': list(res.values())}, {'bp_step': 'shaped'})
    assert text.startswith('# Process, close and services (events pack), as of 2026-12-01') and 'People assessment' not in text
    assert 'workers' not in text.split('\n')[2] and f'Could not assess: {evx.INSTANCE_ONLY}.' in text
    assert f'**Read this figure with care:** {evx.WINDOW_NOTE}.' in text
    # assignment date without the step name, or the reverse, is still instance level
    for drop in ('assignmentDate', 'businessProcessStepAwaitingAction'):
        _, o = evx.shape({'bp_step': [{k: v for k, v in r.items() if k != drop} for r in bp_pages]}, MAPPINGS, SALT)
        assert o['bp_step']['instance_only'] is True


def test_outcomes_match_statuses_exactly_on_the_gated_field_set(workers):
    def row(n, status, completed=None):
        r = {'workdayID': f'g{n}', 'dateAndTimeInitiated': '2026-09-01T08:00:00Z', 'transactionStatus': label(status) if status else None}
        return dict(r, dateAndTimeCompleted=completed) if completed else r
    pages = [row(1, 'Successfully Completed', '2026-09-03T10:00:00Z'), row(2, 'Rescinded'), row(3, 'Canceled'), row(4, 'Sent Back'),
             row(5, 'Incomplete', '2026-09-05T10:00:00Z'), row(6, 'Incomplete'), row(7, 'In Progress'), row(8, None, '2026-09-02'),
             row(9, 'Not Successfully Completed', '2026-09-04'), row(10, '  successfully   COMPLETED ', '2026-09-04'),
             row(11, 'Process Terminated', '2026-09-20T10:00:00Z')]
    assert set(pages[0]) <= set(GATED)
    tables, observed = evx.shape({'bp_step': pages}, MAPPINGS, SALT)
    rows = tables['bp_step']
    by = {}
    for r in rows:
        by.setdefault(r['outcome'], []).append(r)
    assert {k: len(v) for k, v in by.items()} == {'approved': 2, 'rescinded': 1, 'cancelled': 2, 'sent_back': 1, 'open': 1}
    rd = observed['bp_step']['reader']
    assert rd.dropped == {'status_not_in_the_mapping': 4}, '"Incomplete" is never approved, and no status is never assumed'
    # ended with no end date: kept for BP-06, with a zero-length duration so it never ages as if still waiting
    assert rd.kept == {'ended_with_no_end_date_as_zero_length': 2}
    for r in by['rescinded'] + [x for x in by['cancelled'] if x['completed'] == '2026-09-01']:
        assert r['started'] == r['completed'] == '2026-09-01' and r['step'] == evx.WHOLE
    assert by['sent_back'][0]['completed'] == '' and by['open'][0]['completed'] == ''
    res = _run(tables, workers, observed)
    assert res[evx.BP06]['metric'] == pytest.approx(2 / 7, abs=1e-3), 'rescinded and sent back, of seven instances'
    assert res[evx.BP02]['status'] == 'not_assessable'


def test_bp_step_is_instance_level_and_says_so(bp_pages, close_pages, workers):
    tables, observed = _tables(bp_pages, close_pages, workers)
    rows = tables['bp_step']
    done = [r for r in rows if r['completed']]
    waiting = [r for r in rows if not r['completed']]
    assert done and all(r['step'] == evx.WHOLE and r['waiting_on'] == 'other' and r['approver'] is None for r in done)
    assert all(r['step_order'] is None and r['absent_no_delegate'] == 0 for r in rows), 'no step order or absence is made up'
    assert len({r['instance'] for r in rows}) == len(rows), 'one row per instance: never a row per step'
    assert {r['outcome'] for r in done} >= {'approved', 'rescinded', 'cancelled', 'sent_back'}
    assert sorted({(r['step'], r['waiting_on']) for r in waiting}) == [
        ('Approval by Manager', 'manager'), ('Review by HR Partner', 'hr_partner'), ('To Do: Upload document', 'employee')]
    assert {r['started'] for r in waiting if r['waiting_on'] == 'manager'} == {'2026-11-10', '2026-11-28'}, 'the wait starts at assignment'
    assert sum(r['approver'] is None for r in waiting if r['waiting_on'] == 'hr_partner') == 1   # nobody named: the step name decides, no key invented
    rd = observed['bp_step']['reader']
    assert rd.dropped == {'repeated_id': 1, 'no_id': 1, 'status_not_in_the_mapping': 1}
    assert rd.kept == {'ended_with_no_end_date_as_zero_length': 1}
    entries = evx.limits(observed, MAPPINGS)
    md = evx.limits_markdown(entries)
    assert 'Instance level, not step level' in md and 'absent_no_delegate is 0 on every row' in md and 'never assumed approved' in md
    by = {e['table']: e for e in entries}
    assert by['time_block']['state'] == 'not shaped' and by['journal']['state'] == 'not read'
    assert {'comments', 'proposedPay', 'initiator', 'daysSinceInitiated'} <= set(by['bp_step']['not_loaded_fields'])
    roles = {r['role']: r for r in by['bp_step']['roles']}
    assert roles['awaiting_persons']['person'] and roles['finance_partners']['state'] == 'not named in the mapping'
    # without the awaiting fields (a gated pull today) an open instance is still one honest row
    t2, o2 = evx.shape({'bp_step': gated(bp_pages)}, MAPPINGS, SALT)
    assert {r['process'] for r in t2['bp_step']} == {evx.NO_PROCESS}
    assert {(r['step'], r['waiting_on'], r['approver']) for r in t2['bp_step'] if not r['completed']} == {(evx.AWAITING, 'other', None)}
    assert {r['role'] for r in evx.limits(o2, MAPPINGS)[0]['roles'] if r['state'] == 'not in the extract'} >= {'process', 'awaiting_persons'}


def test_no_worker_id_name_comment_or_amount_survives(bp_pages, close_pages, workers, tmp_path):
    tables, observed = _tables(bp_pages, close_pages, workers)
    ids = {w['id'] for w in workers}
    raw_ids = {r['workdayID'] for r in bp_pages if 'workdayID' in r}
    for t, rows in tables.items():
        evx.write_table(t, rows, tmp_path / f'{t}.tsv')
        assert (tmp_path / f'{t}.tsv').stat().st_mode & 0o077 == 0
    text = ''.join((tmp_path / f'{t}.tsv').read_text() for t in tables) + json.dumps(tables)
    text += evx.limits_markdown(evx.limits(observed, MAPPINGS)) + json.dumps(evx.limits(observed, MAPPINGS))
    cells = set(re.split(r'[\t\n"]', text))
    assert not ids & cells and not raw_ids & cells
    for planted in (NAME, COMMENT, AMOUNT, 'Jane', 'USD'):
        assert planted not in text, planted
    approvers = {r['approver'] for r in tables['bp_step'] if r['approver']}
    assert len(approvers) == 12 and all(re.fullmatch(r'a-[0-9a-f]{20}', a) for a in approvers) and not approvers & ids
    res = json.dumps(_run(tables, workers))
    assert not any(i in res for i in ids) and not any(a in res for a in approvers)
    # a person id that reaches a cell some other way is refused, and so is a key that equals a worker id
    leak = copy.deepcopy(bp_pages[:3])
    leak[0]['businessProcessType'] = {'descriptor': workers[3]['id'], 'id': 'x'}
    with pytest.raises(evx.Refused, match='survived'):
        evx.shape({'bp_step': leak}, MAPPINGS, SALT, worker_ids=ids)
    # ... and inside a label: an id as a word, or the name of anyone seen in a person field
    one = {'workdayID': 'n1', 'dateAndTimeInitiated': '2026-11-01', 'transactionStatus': label('In Progress'),
           'awaitingPersons': [{'descriptor': 'Jane Doe', 'id': 'EMP123'}]}
    for step, why in (('Approval by Jane Doe (EMP123)', 'id survived shaping inside a label'), ('Approval by JANE  DOE', "name survived"),
                      ('Review for emp123', 'id survived shaping inside a label')):
        with pytest.raises(evx.Refused, match=why):
            evx.shape({'bp_step': [dict(one, businessProcessStepAwaitingAction=label(step))]}, MAPPINGS, SALT)
    with pytest.raises(evx.Refused, match='inside a label'):          # a worker of the people extract, not in this row at all
        evx.shape({'bp_step': [dict(one, businessProcessType=label(f"Hire: {workers[9]['id']}"))]}, MAPPINGS, SALT, worker_ids=ids)
    ok, _ = evx.shape({'bp_step': [dict(one, businessProcessStepAwaitingAction=label('Approval by Manager'))]}, MAPPINGS, SALT)
    assert ok['bp_step'][0]['step'] == 'Approval by Manager'
    # a process or step label is taken from an instance only: free text, which can hold anything, is not read as one
    free, _ = evx.shape({'bp_step': [dict(one, businessProcessType='Hire: Jane Doe', businessProcessStepAwaitingAction='To Do for Jane Doe')]},
                        MAPPINGS, SALT)
    assert (free['bp_step'][0]['process'], free['bp_step'][0]['step']) == (evx.NO_PROCESS, evx.AWAITING)
    with pytest.raises(evx.Refused, match='survived'):
        evx.check_no_ids({'bp_step': [dict(tables['bp_step'][-1], approver=workers[0]['id'])]}, ids)
    with pytest.raises(evx.Refused, match='outside the shape'):
        evx.check_no_ids({'bp_step': [dict(tables['bp_step'][0], amount=5)]}, ids)
    with pytest.raises(evx.Refused, match='outside the shape'):
        evx.write_table('period_close', [dict(tables['period_close'][0], closed_by=NAME)], tmp_path / 'x.tsv')
    with pytest.raises(ValueError, match='worker id'):               # the engine's own rule still stands behind it
        engine.run_pack(PACK, workers, AS_OF, 's', extra={'bp_step': [dict(tables['bp_step'][-1], approver=workers[0]['id'])]})


def test_the_salt_is_private_and_the_key_is_never_the_id(tmp_path):
    d = tmp_path / 'events'
    salt = evx.load_salt(d)
    f = d / evx.SALT
    assert re.fullmatch(r'[0-9a-f]{64}', salt) and f.stat().st_mode & 0o777 == 0o600 and evx.load_salt(d) == salt
    assert [p.name for p in d.iterdir()] == [evx.SALT], 'no temporary file is left'
    k = evx.key(salt, 'W00017')
    assert k == evx.key(salt, 'W00017') and k != evx.key('cd' * 32, 'W00017') and k != evx.key(salt, 'W00018')
    assert 'W00017' not in k and re.fullmatch(r'a-[0-9a-f]{20}', k) and evx.key(salt, 'W00017', 'i').startswith('i-')
    assert evx.key(salt, 'W00017', 'i')[2:] != k[2:], 'the kind of key is part of what is hashed'
    with pytest.raises(evx.Refused):
        evx.key(salt, 'W00017', 'approver')
    for bad in ('', None, 'short', 'W00017'):
        with pytest.raises(evx.Refused):
            evx.key(bad, 'W00017')
    os.chmod(f, 0o644)
    with pytest.raises(evx.Refused, match='readable by others'):
        evx.load_salt(d)
    os.chmod(f, 0o600)
    f.write_text('not a salt')
    with pytest.raises(evx.Refused, match='damaged'):
        evx.load_salt(d)
    wide = tmp_path / 'wide'
    wide.mkdir()
    os.chmod(wide, 0o755)
    with pytest.raises(evx.Refused, match='folder of the approver salt is open'):
        evx.load_salt(wide)
    assert not list(wide.iterdir()), 'no salt is written into a folder others can read'


def test_period_close_reads_the_status_rows_as_a_history(close_pages, workers):
    tables, observed = evx.shape({'period_close': close_pages}, MAPPINGS, SALT)
    rows = {r['period']: r for r in tables['period_close']}
    assert len(rows) == 13 and rows['Actuals 2026-12']['closed'] == '', 'closed, then open again: the latest row says open'
    want = {f"Actuals {c['period']}": c for c in synthetic_events.build(workers, AS_OF)[0]['period_close']}
    for name, c in want.items():       # opened, closed, reopened, closed: the last close, not the first
        assert (rows[name]['period_end'], rows[name]['closed']) == (c['period_end'], c['closed'])
    assert NAME not in json.dumps(tables)

    def one(log, period=label('P1')):
        t, o = evx.shape({'period_close': [{'ledgerPeriod': period, 'ledgerPeriodStatus': label(st), 'lastUpdateDate': m,
                                            'fiscalPeriodEndDate': '2026-01-31'} for st, m in log]}, MAPPINGS, SALT)
        return t['period_close'][0]['closed']
    assert one([('Open', '2026-01-01T00:00:00Z'), ('Closed', '2026-02-04T17:00:00Z')]) == '2026-02-04'
    assert one([('Closed', '2026-02-04T17:00:00Z'), ('Open', '2026-01-01T00:00:00Z')]) == '2026-02-04', 'row order does not matter'
    assert one([('Closed', '2026-02-04T17:00:00Z'), ('Open', '2026-02-06T09:00:00Z'), ('Closed', '2026-02-09T12:00:00Z')]) == '2026-02-09'
    assert one([('Closed', '2026-02-04T17:00:00Z'), ('Open', '2026-02-06T09:00:00Z')]) == ''
    for not_closed in ('Not Closed', 'Closed Pending Review', 'Unclosed', 'Open'):         # exact, never a part of the text
        assert one([('Open', '2026-01-01T00:00:00Z'), (not_closed, '2026-02-04T17:00:00Z')]) == '', not_closed
    assert one([('Open', '2026-01-01T00:00:00Z'), (' CLOSED ', '2026-02-04T17:00:00Z')]) == '2026-02-04'
    assert one([('Closed', '2026-02-04T17:00:00Z'), ('Open', '2026-02-04T17:00:00Z')]) == '', 'a tie at the latest moment is not a close'
    # two ledger periods with one label (two companies) are two rows, told apart, never merged
    same = [{'ledgerPeriod': {'descriptor': 'Jan', 'id': pid}, 'ledgerPeriodStatus': label(st), 'lastUpdateDate': '2026-02-04T17:00:00Z',
             'fiscalPeriodEndDate': '2026-01-31'} for pid, st in (('lp-co-a', 'Closed'), ('lp-co-b', 'Open'))]
    t, _ = evx.shape({'period_close': same}, MAPPINGS, SALT)
    got = sorted((r['period'], r['closed']) for r in t['period_close'])
    assert len(got) == 2 and sorted(c for _, c in got) == ['', '2026-02-04'] and all(re.fullmatch(r'Jan #[0-9a-f]{8}', p) for p, _ in got)
    assert 'lp-co-a' not in json.dumps(t)
    # ... and by company and ledger type when a mapping reads them
    named = copy.deepcopy(MAPPINGS)
    named['period_close']['fields']['company']['field'] = 'company'
    t, _ = evx.shape({'period_close': [dict(r, company=label(f'Co {i}')) for i, r in enumerate(same)]}, named, SALT)
    assert sorted(r['period'] for r in t['period_close']) == ['Co 0 / Jan', 'Co 1 / Jan']


def test_a_table_that_cannot_be_read_honestly_is_not_shaped(close_pages, workers):
    no_end = [{k: v for k, v in r.items() if k != 'fiscalPeriodEndDate'} for r in close_pages]
    t2, o2 = evx.shape({'period_close': no_end}, MAPPINGS, SALT)
    assert t2 == {} and o2['period_close']['state'] == 'not shaped' and 'holds nothing for: period_end' in o2['period_close']['reason']
    assert _run(t2, workers)['ASM-EV-FIN-03']['status'] == 'not_assessable', 'no period end: no figure, never a guess'
    # a needed date that arrived in a form that is not a date: said so, and not shaped
    odd = [dict(r, fiscalPeriodEndDate='31/01/2026', lastUpdateDate='4 Feb') for r in close_pages]
    t3, o3 = evx.shape({'period_close': odd}, MAPPINGS, SALT)
    assert t3 == {} and o3['period_close']['reason'] == ('a value arrived but none could be read as the type the shape needs for: '
                                                         'period_end, updated')
    roles = {r['role']: r['state'] for r in evx.limits(o3, MAPPINGS)[1]['roles']}
    assert roles['period_end'] == roles['updated'] == 'arrived, but no value could be read' and roles['period'] == 'read'
    t4, o4 = evx.shape({'bp_step': [{'workdayID': 'x1', 'dateAndTimeInitiated': '01-09-2026', 'transactionStatus': label('In Progress')}]},
                       MAPPINGS, SALT)
    assert t4 == {} and 'initiated' in o4['bp_step']['reason']
    # every needed input is there, but no row survives: not shaped either, never an empty table that reads as "nothing waits"
    t5, o5 = evx.shape({'bp_step': [{'workdayID': 'x1', 'dateAndTimeInitiated': '2026-09-01', 'transactionStatus': label('Incomplete')}]},
                       MAPPINGS, SALT)
    assert t5 == {} and o5['bp_step']['reason'] == 'no row of the extract could be shaped'


def test_journals_are_not_shaped_until_a_posting_date_is_named(close_pages, workers, tmp_path):
    lines = []
    for n, c in enumerate(synthetic_events.build(workers, AS_OF)[0]['period_close']):
        for i in range(8):
            late = n == 3 and i == 0
            j = {'journal': label(f'Journal {n}-{i} by {NAME}'), 'journalSource': label('Manual Journal' if i % 2 == 0 else 'Payroll Payment'),
                 'journalStatus': label('Posted'), 'accountingDate': c['period_end'], 'ledgerPeriod': label(f"Actuals {c['period']}"),
                 'postedOn': ('2026-11-25' if late else c['period_end']) + 'T12:00:00Z',
                 'ledgerBudgetDebitAmount': {'currency': 'USD', 'value': AMOUNT}, 'lineMemo': COMMENT}
            lines += [j, dict(j)]                                   # two lines of the same journal
    lines.append(dict(lines[0], journal=label('draft'), journalStatus=label('In Progress')))
    lines.append(dict(lines[0], journal=label('stray'), ledgerPeriod=label('Actuals 1999-01')))
    tables, observed = _tables([], close_pages, workers, journal=lines)
    assert 'journal' not in tables and observed['journal']['state'] == 'not shaped'
    assert observed['journal']['reason'] == 'the mapping names no field for: period, posted'
    named = copy.deepcopy(MAPPINGS)
    named['journal']['fields']['posted']['field'] = 'postedOn'
    named['journal']['fields']['period']['field'] = 'ledgerPeriod'
    tables, observed = evx.shape({'period_close': close_pages, 'journal': lines}, named, SALT)
    js = tables['journal']
    assert len(js) == 12 * 8 and {r['source'] for r in js} == {'manual', 'system'} and all(r['journal'].startswith('j-') for r in js)
    assert observed['journal']['reader'].dropped == {'not_posted': 1, 'period_not_in_period_close': 1}
    assert {r['period'] for r in js} <= {r['period'] for r in tables['period_close']}
    text = json.dumps(tables)
    assert NAME not in text and AMOUNT not in text and COMMENT not in text
    fin15 = _run(tables, workers)['ASM-EV-FIN-15']
    assert fin15['metric'] is not None and fin15['metric'] > 0
    alone, o = evx.shape({'journal': lines}, named, SALT)
    assert alone == {} and 'period_close was not shaped' in o['journal']['reason']


# ---------------------------------------------------------------- the runner -------------------------------------

def _store(tmp_path, name, files):
    s = tmp_path / 'pulls' / name
    (s / 'extract').mkdir(parents=True)
    for fname, rows in files.items():
        with open(s / 'extract' / fname, 'w') as f:
            f.writelines(json.dumps(r) + '\n' for r in rows)
    return s


def test_the_runner_writes_only_under_the_store_and_prints_names_not_numbers(tmp_path, bp_pages, close_pages, workers, capsys):
    s = _store(tmp_path, 'bp', {'businessProcessTransactions.jsonl': bp_pages})
    s2 = _store(tmp_path, 'close', {'period_close.jsonl': close_pages})
    before = set(tmp_path.rglob('*'))
    assert run_events.main([str(s), str(s2)]) == 0
    out = capsys.readouterr().out
    lines = out.strip().split('\n')
    assert all(re.fullmatch(r'wrote [A-Za-z0-9_./-]+|[a-z_]+: (shaped|not shaped|not read)|events pack: ok', x) for x in lines), lines
    assert {'bp_step: shaped', 'period_close: shaped', 'journal: not read', 'time_block: not shaped'} <= set(lines)
    assert not re.search(r'\d{2,}', re.sub(r'snapshot/\S+', '', out)), 'no count in the log'
    new = set(tmp_path.rglob('*')) - before
    assert new and all(s in p.parents for p in new), 'nothing is written to the second store or anywhere else'
    for f in ('events/bp_step.tsv', 'events/period_close.tsv', 'events/approver_salt', 'events_limits.md', 'events_limits.json',
              'events_detail.json', 'results/events.json', 'results/events_report.md', 'events_summary.json'):
        assert (s / f).is_file() and (s / f).stat().st_mode & 0o077 == 0, f
    res = {r['id']: r for r in json.loads((s / 'results' / 'events.json').read_text())['results']}
    assert res['ASM-EV-BP-02']['metric'] is not None and res['ASM-EV-FIN-03']['metric'] is not None
    limits = (s / 'events_limits.md').read_text() + (s / 'events_limits.json').read_text()
    assert not re.search(r'\d{2,}', re.sub(r'BP-\d+', '', limits)), 'no count, date or id in the limits report'
    assert json.loads((s / 'events_detail.json').read_text())['bp_step']['rows'] > 0
    snaps = sorted((s / 'snapshot').iterdir())
    assert len(snaps) == 2 and snaps[1].name == snaps[0].name + '-pull2', 'one snapshot folder per pull'
    assert all(run_events.storemod.verify(s / 'snapshot', x.name) == [] for x in snaps)
    assert (snaps[0] / 'businessProcessTransactions.jsonl').is_file() and (snaps[0] / 'events.json').is_file()
    assert sorted(x.name for x in snaps[1].iterdir()) == ['period_close.jsonl', 'snapshot.json'], "the second pull's own files only"
    assert not any((x / evx.SALT).exists() for x in snaps), 'the salt is not copied into a snapshot'
    assert res['ASM-EV-BP-02']['note'] == evx.MIXED_NOTE
    # with the people run's workers in the store, a worker id in the extract's people still never reaches a table
    (s / 'shaped').mkdir()
    engine_rows = '\t'.join(engine.SCHEMA) + '\n' + ''.join('\t'.join(str(w.get(c, '') if w.get(c) is not None else '') for c in engine.SCHEMA) + '\n'
                                                           for w in workers)
    (s / 'shaped' / 'people.tsv').write_text(engine_rows)
    # two gated pulls name their files alike: each keeps its own, and the run date is the later pull's finish
    for store, day in ((s, '2026-11-20'), (s2, '2026-11-27')):
        (store / 'pull_record.json').write_text(json.dumps({'finished': f'{day}T10:00:00Z'}))
        (store / 'reads.json').write_text(json.dumps({'reads': []}))
    written, status = run_events.run([s, s2])
    assert status['events'] == 'ok'
    assert json.loads((s / 'events_summary.json').read_text())['as_of'] == '2026-11-27'
    assert json.loads((s / 'results' / 'events.json').read_text())['as_of'] == '2026-11-27'
    assert run_events.run([s2, s])[1]['events'] == 'ok' and json.loads((s2 / 'events_summary.json').read_text())['as_of'] == '2026-11-27'
    new = sorted(x for x in (s / 'snapshot').iterdir() if x not in snaps)
    assert len(new) == 2 and all((x / 'pull_record.json').is_file() and (x / 'reads.json').is_file() for x in new)
    assert json.loads((new[0] / 'pull_record.json').read_text()) != json.loads((new[1] / 'pull_record.json').read_text())
    ids = {w['id'] for w in workers}
    for f in ('events/bp_step.tsv', 'events/period_close.tsv', 'results/events.json', 'events_limits.json', 'events_detail.json'):
        assert not ids & set(re.split(r'[\t\n" ,]', (s / f).read_text())), f


def test_the_runner_refuses_any_path_git_tracks_and_a_store_with_no_event_extract(tmp_path, bp_pages, capsys):
    for inside in (ROOT / 'assessment', ROOT):
        with pytest.raises(run_events.Refused, match='overlaps the repository'):
            run_events.run([inside])
    other = tmp_path / 'elsewhere'
    other.mkdir()
    subprocess.run(['git', 'init', '-q', str(other)], check=True)
    s = _store(other, 'bp', {'bp_step.jsonl': bp_pages})
    with pytest.raises(run_events.Refused, match='inside a git work tree'):
        run_events.run([s])
    assert not (s / 'events').exists() and not (s / 'results').exists(), 'refused before anything is written'
    empty = _store(tmp_path, 'empty', {'something_else.jsonl': bp_pages})
    with pytest.raises(run_events.Refused, match='no event extract'):
        run_events.run([empty])
    twice = _store(tmp_path, 'twice', {'bp_step.jsonl': bp_pages})
    with pytest.raises(run_events.Refused, match='two extracts'):
        run_events.run([twice, _store(tmp_path, 'again', {'bp_step.jsonl': bp_pages})])
    assert run_events.main([str(ROOT / 'assessment')]) == 1 and 'REFUSED' in capsys.readouterr().err
    assert subprocess.run(['git', '-C', str(ROOT), 'status', '--porcelain', '--', 'assessment/events/approver_salt', 'assessment/results'],
                          capture_output=True, text=True).stdout == ''


# ---------------------------------------------------------------- the gated pull (stage 2) -----------------------

@pytest.mark.parametrize('template,table,check', [('demo-events-bp', 'bp_step', 'ASM-EV-BP-06'),
                                                  ('demo-events-close', 'period_close', 'ASM-EV-FIN-03')])
def test_an_event_request_runs_through_the_gate_with_one_read_only_get(tmp_path, bp_pages, close_pages, template, table, check):
    t = dp.load_template(template)
    m = MAPPINGS[table]
    pf = set(cx.planmod.build_plan(t['run']['packs'])['fields'])
    want = evx.fields(m, pf)
    pages = bp_pages if table == 'bp_step' else close_pages
    answer = [{k: v for k, v in r.items() if k in want} for r in pages]      # the tenant returns only what was selected
    d = tmp_path / 'replay'
    d.mkdir()
    url = cx.wql_url(HOST, TENANT, evx.query(m, pf, TODAY), 0)
    (d / (cx.replay_key('GET', url) + '.json')).write_text(json.dumps({'total': len(answer), 'data': answer}))
    tr = cx.ReplayTransport(d)
    out = tmp_path / 'out'
    code, said = dp.run({'template': template, 'reason': 'test'}, f'0002-{template}.json', out, env=ENV, transport=tr,
                        today=TODAY, now=lambda: NOW)
    assert code == 0, said
    assert [(meth, u.split('?')[0]) for meth, u in tr.requests] == [
        ('POST', f'https://{HOST}/ccx/oauth2/{TENANT}/token'), ('GET', f'https://{HOST}/ccx/api/wql/v1/{TENANT}/data')]
    rest = re.sub(r'snapshot/\S+', '', '\n'.join(x for x in said if not x.startswith('::add-mask::')))
    for secret in (HOST, TENANT, CLIENT, 'acme', str(len(answer)), NAME):
        assert secret not in rest, secret
    assert 'pull complete: wql:any complete' in rest and 'events pack: ok' in rest and f'{table}: shaped' in rest
    reads = json.loads((out / 'reads.json').read_text())
    live = [r for r in reads['reads'] if not r.get('skip')]
    assert [r['source'] for r in live] == ['wql:any'] and live[0]['fields'] == want
    res = {r['id']: r for r in json.loads((out / 'results' / 'events.json').read_text())['results']}
    assert res[check]['metric'] is not None, 'a figure from the gated read alone'
    notice, preview = (out / 'notice.md').read_text(), (out / 'what-we-read.md').read_text()
    cfg = json.loads((out / 'run.json').read_text())
    assert cfg['read_scope'] == evx.scope(m, pf, TODAY)
    for text in (notice, preview):                     # the notice and the preview state the read as it is made
        assert '## Exactly what this run reads' in text and all(f'- {line}' in text for line in cfg['read_scope'])
        assert all(f in text for f in want)
    assert cx.gatemod.noticemod.text_hash(notice) == cfg['notice']['notice_sha256'], 'the scope is part of the notice that was issued'
    rec = json.loads((out / 'pull_record.json').read_text())
    assert rec['notice_sha256'] == cfg['notice']['notice_sha256']
    report_md = (out / 'results' / 'events_report.md').read_text()
    assert report_md.startswith('# Process, close and services (events pack)') and 'People assessment' not in report_md
    if table == 'bp_step':
        assert 'every business process type, not performance reviews only' in notice
        assert 'workdayID (the row key' in notice and 'Filtered on dateInitiated (not selected): rows on or after 2025-12-01 only.' in notice
        # the four fields give end-to-end durations only: BP-02 is not given a colour, and the window is stated
        assert (res[evx.BP02]['status'], res[evx.BP02]['metric'], res[evx.BP02]['note']) == ('not_assessable', None, evx.INSTANCE_ONLY)
        assert res[evx.BP06]['note'] == evx.WINDOW_NOTE and f'Could not assess: {evx.INSTANCE_ONLY}.' in report_md
    else:
        assert 'for every company and ledger type' in notice and 'Filtered on' not in notice
    for f in (f'events/{table}.tsv', 'events_limits.md', 'notice.md', 'what-we-read.md', 'pull_record.json'):
        assert (out / f).is_file(), f
    assert not (out / 'shaped').exists(), 'an event pull does not run the people pack'


def test_the_read_scope_is_checked_and_a_run_file_without_one_gets_the_notice_it_always_got():
    gate, notice = cx.gatemod, cx.gatemod.noticemod
    t = dp.load_template('demo-events-bp')
    cfg = dp.build_config(t, '0009-x.json', dp.settings(ENV), TODAY)
    plan = cx.planmod.build_plan(cfg['packs'])
    plain = notice.render(cfg, plan)
    assert 'Exactly what this run reads' not in plain and notice.render(dict(cfg, read_scope=[]), plan) == plain
    scoped = notice.render(dict(cfg, read_scope=['One sentence.']), plan)
    assert '## Exactly what this run reads' in scoped and '- One sentence.' in scoped
    assert notice.text_hash(scoped) != notice.text_hash(plain), 'a changed scope is a new notice to issue'
    for bad in ('text', ['a\nb'], [5], [''], ['x' * 601], ['s'] * 13):
        with pytest.raises(gate.PullRefused, match='read_scope'):
            gate.load_config(dict(cfg, read_scope=bad))
    assert gate.load_config(dict(cfg, read_scope=['One sentence.']))['read_scope'] == ['One sentence.']
