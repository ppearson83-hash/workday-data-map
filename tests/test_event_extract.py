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
from urllib.parse import parse_qs, urlparse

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
PRIMARY = evx.load_mappings()          # bp_step at step level (event records); period_close with no period end field
# The instance-level shaper and the status-history shaper are tested with the secondary bp_step mapping and with a
# period end named for the ledger source. That source has no such field (it is a prompt): the name stands in for a
# source that has one, so the shaper stays tested until a fiscal period source is joined.
MAPPINGS = copy.deepcopy(PRIMARY)
MAPPINGS['bp_step'] = evx.load_mapping(evx.MAPPINGS / 'bp_step_wql.json')
MAPPINGS['period_close']['fields']['period_end']['field'] = 'fiscalPeriodEndDate'
CLOSES = {**PRIMARY, 'period_close': evx.load_mapping(evx.MAPPINGS / 'period_close_closes_wql.json')}
SALT = 'ab' * 32
NAME, COMMENT, AMOUNT = 'Jane Example', 'Please approve before Friday', '98765.43'
HOST, TENANT, CLIENT = 'acme-services1.myworkday.com', 'acme_demo7', 'TestClientIdNotReal01'
ENV = {'MIGRATE_SETTINGS': json.dumps({'WORKDAY_SERVICES_HOST': HOST, 'WORKDAY_TENANT_URL': f'https://impl.myworkday.com/{TENANT}',
                                       'WORKDAY_CLIENT_ID': CLIENT}),
       'WORKDAY_MIGRATE_CLIENT_SECRET': 'notreal-test-client-secret-0001', 'WORKDAY_REFRESH_TOKEN': 'notreal-test-refresh-token-0001',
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


ROLE_LABEL = {'manager': 'Manager', 'hr_partner': 'HR Partner', 'finance_partner': 'Finance Partner', 'employee': 'Employee As Self'}
STATUS = {'approved': 'Successfully Completed', 'sent_back': 'Sent Back', 'open': 'Awaiting Action'}


def _who(approver, ids):
    """A synthetic approver key as one worker id: the same key, the same person."""
    kind, _, n = approver.rpartition('-')
    base = {'manager': 0, 'hr_partner': 10, 'finance_partner': 20}.get(kind)
    return ids[base + int(n)] if base is not None else ids[30 + int(n)]


@pytest.fixture(scope='module')
def step_pages(workers):
    """One WQL row per event record, as businessProcessSteps (Business Process Event Records) returns them: the
    synthetic step history with the field names of that source, the person who acted in one of three person fields,
    and the things that must not load (names in the transaction label, comments, cycle times) planted in every row.
    Then the records nobody waited on, and the ones that cannot be measured."""
    steps, _ = synthetic_events.build(workers, AS_OF)
    ids = [w['id'] for w in workers]
    rows = []
    for n, s in enumerate(steps['bp_step']):
        who = person(_who(s['approver'], ids))
        r = {'workdayID': f'er{n:05d}', 'step': label(s['step']), 'stepType': label('To Do' if s['waiting_on'] == 'employee' else 'Approval'),
             'businessProcessName': label(s['process']), 'createdOn': s['started'] + 'T08:00:00.000Z',
             'status': label(STATUS[s['outcome']]), 'statusAsText': STATUS[s['outcome']],
             'businessProcessTransaction': {'descriptor': f"{s['process']}: {NAME}", 'id': f"txn-{s['instance']}"},
             'process': {'descriptor': f"{s['process']}: {NAME}", 'id': f"evt-{s['instance']}"},
             'order1': str(s['step_order']) if s['process'] != 'Hire' else 'abc'[s['step_order'] - 1],
             'awaitingRoles': [label(ROLE_LABEL[s['waiting_on']])], 'comments': [label(COMMENT)], 'lastComment': COMMENT,
             'cycleTime': 12, 'hoursAwaitingActionByCurrentAssignees': 30, 'dueDate': '2026-12-24'}
        if s['completed']:
            r['completedOn'] = s['completed'] + 'T17:30:00.000Z'
            r['completedBy' if n % 2 else 'assignedToWorker'] = who if n % 2 else [who]
        else:
            r['awaitingPersons'] = [who]
        rows.append(r)
    for i in range(12):                   # still awaiting one of six managers: half for three weeks, half for three days
        rows.append({'workdayID': f'open{i:03d}', 'step': label('Manager approval'), 'stepType': label('Approval'),
                     'businessProcessName': label('Hire'), 'createdOn': '2026-11-10T09:00:00.000Z' if i % 2 else '2026-11-28T09:00:00.000Z',
                     'status': label('Awaiting Action'), 'awaitingRoles': [label('Manager')], 'awaitingPersons': [person(ids[i % 6])],
                     'businessProcessTransaction': {'descriptor': f'Hire: {NAME}', 'id': f'txn-open-{i}'}, 'order1': 'a'})
    base = {'businessProcessName': label('Hire'), 'createdOn': '2026-10-01T08:00:00Z', 'completedOn': '2026-10-01T08:00:01Z'}
    rows += [dict(base, workdayID='er-auto1', stepType=label('Initiation'), status=label('Successfully Completed')),      # nobody waited
             dict(base, workdayID='er-auto2', stepType=label('Service'), status=label('Successfully Completed')),
             dict(base, workdayID='er-skip1', stepType=label('Approval'), status=label('Not Required')),                 # a status not listed
             dict(base, workdayID='er-skip2', stepType=label('Approval'), status=label('Skipped')),
             {'workdayID': 'er-ended', 'stepType': label('Approval'), 'createdOn': '2026-10-01', 'status': label('Canceled')},   # no end date
             {'workdayID': 'er-nostart', 'stepType': label('Approval'), 'status': label('Awaiting Action')},
             dict(rows[5]), {'stepType': label('Approval'), 'createdOn': '2026-10-01'}]                                 # a repeat, and no id
    return rows


@pytest.fixture(scope='module')
def closes_pages(workers):
    """Period close events as periodCloses returns them: a fiscal period, a company, a status, the completion and the
    expected completion. No period end: the source has none."""
    rows = []
    for n, c in enumerate(synthetic_events.build(workers, AS_OF)[0]['period_close']):
        expected = dt.date.fromisoformat(c['period_end']) + dt.timedelta(days=5)
        rows.append({'fiscalPeriod': label(c['period']), 'company': label('Company One'), 'status': 'Complete',
                     'periodCloseType': label('Month End'), 'dateAndTimeCompleted': c['closed'] + 'T18:00:00.000Z',
                     'dateAndTimeInitiated': c['period_end'] + 'T08:00:00.000Z', 'expectedCompletionDate': expected.isoformat(),
                     'numberOfStepsComplete': 14, 'totalSteps': 14, 'workersThatCompletedMostRecentStep': person('W0007')})
    rows.append({'fiscalPeriod': label('2026-12'), 'company': label('Company One'), 'status': 'In Progress',
                 'periodCloseType': label('Month End'), 'expectedCompletionDate': '2027-01-05'})
    return rows


GATED = ('workdayID', 'dateAndTimeInitiated', 'dateAndTimeCompleted', 'transactionStatus')
STEP_GATED = ['workdayID', 'createdOn', 'completedOn', 'status', 'step', 'stepType', 'businessProcessName', 'awaitingRoles']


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
    assert set(MAPPINGS) == {'bp_step', 'period_close', 'journal'} and set(evx.GAPS) == {'time_block', 'account_reconciliation', 'project_plan', 'holiday'}
    assert set(evx.ROLES) | set(evx.GAPS) == set(engine.EXTRA) - engine.PACK_TABLES  # health pack tables are not event tables
    every = evx.load_all()
    assert sorted((m['table'], m.get('shape') or '', bool(m.get('secondary'))) for m in every) == [
        ('bp_step', '', True), ('bp_step', 'step', False), ('journal', '', False), ('period_close', '', False),
        ('period_close', 'close', True)], 'step-level rows are the primary bp_step mapping; instances are the fallback'
    assert PRIMARY['bp_step']['data_source'] == 'businessProcessSteps' and PRIMARY['bp_step']['where_field'] == 'createdOn'
    for m in every:                        # no period end is named anywhere: the sources read so far have none
        if m['table'] == 'period_close':
            assert m['fields']['period_end']['field'] is None
    steps = json.loads((evx.MAPPINGS / 'bp_step_steps_wql.json').read_text())
    for breakit in (lambda m: m.update(shape='instance'), lambda m: m['fields'].update(awaiting_step={'field': 'x'}),
                    lambda m: m['fields'].pop('created'), lambda m: m['prompts'].append(['company', 'any']),
                    lambda m: m['prompts'].append(['a b', 'run_value']), lambda m: m.pop('since_days'),
                    lambda m: m.update(data_source='businessProcessSteps(a=b)'), lambda m: m.update(secondary='yes'),
                    lambda m: m.update(automated_step_types=['', 5])):
        bad = copy.deepcopy(steps)
        breakit(bad)
        f = tmp_path / 's.json'
        f.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            evx.load_mapping(f)
    for name, change in (('two primaries', lambda m: m.pop('secondary')), ('one source twice', lambda m: m.update(data_source='businessProcessSteps'))):
        d = tmp_path / name.replace(' ', '_')
        d.mkdir()
        for q in evx.MAPPINGS.glob('*.json'):
            m = json.loads(q.read_text())
            if q.name == 'bp_step_wql.json':
                change(m)
            (d / q.name).write_text(json.dumps(m))
        with pytest.raises(ValueError):
            evx.load_all(d)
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
    for name, file, want in (('demo-events-bp', 'bp_step_steps_wql.json', STEP_GATED),
                             ('demo-events-bp-instances', 'bp_step_wql.json', list(GATED))):
        t = dp.load_template(name)
        assert t['kind'] == 'events' and t['run']['tenant'] == {'host': None, 'name': None} and t['run']['run_id'] is None
        assert t['mapping'] == file
        m = evx.load_mapping(evx.MAPPINGS / file)
        plan = cx.planmod.build_plan(t['run']['packs'])
        pf = set(plan['fields'])
        assert evx.outside_plan(m, pf) == []
        assert evx.fields(m, pf) == want
        q = evx.query(m, pf, TODAY)
        assert '*' not in q and cx.wql_fields(q) == want and cx.planmod.wql_froms(q) == [m['data_source']]
        assert m['read_source'] in cx.source_covers(plan)
        for role, spec in m['fields'].items():                     # no person field is ever in a gated query
            if evx.roles(m)[role][0] == 'persons':
                assert spec.get('field') not in want
    # the step read: the source's two prompts and a window on the day the record was created (never dateAndTimeInitiated)
    sm = PRIMARY['bp_step']
    pf = set(cx.planmod.build_plan(['BP-02'])['fields'])
    assert {'event_record.step', 'event_record.created_on', 'event_record.completed_on', 'event_record.status'} <= pf
    q = evx.query(sm, pf, TODAY)
    assert q == ('SELECT workdayID, createdOn, completedOn, status, step, stepType, businessProcessName, awaitingRoles FROM businessProcessSteps('
                 'eventRecordStartMoment = "2026-09-02T00:00:00Z", eventRecordEndMoment = "2026-12-02T00:00:00Z") '
                 'WHERE createdOn >= "2026-09-02"')
    assert 'dateAndTimeInitiated' not in json.dumps(sm) and 'businessProcessTransaction' not in q
    # SEC-043: the awaiting roles are read, never a person field
    assert 'awaitingRoles' in q and not any(f in q for f in ('awaitingPersons', 'assignedToWorker', 'completedBy'))
    st = evx.scope(sm, pf, TODAY)
    assert st[0] == ('Workday data source businessProcessSteps: one row per business process event record (a step) of every '
                     'business process type, not performance reviews only.')
    assert st[1].startswith('Fields selected, and no others: workdayID (the row key') and st[1].endswith(
        'createdOn, completedOn, status, step, stepType, businessProcessName, awaitingRoles.')
    assert st[2] == sm['fields']['awaiting_roles']['notice'] and 'not who holds them' in st[2]
    assert st[3:] == ['Filtered on createdOn (not selected): rows on or after 2026-09-02 only.',
                      'Prompted with eventRecordStartMoment and eventRecordEndMoment (not selected): records last updated from '
                      '2026-09-02 to the day of the read only.']
    assert evx.outside_plan(sm, set()) == ['created', 'status']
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
    # the ledger status source has no period end field, so its template is refused; periodCloses joins one (ASM-029)
    close = dp.load_template('demo-events-close')
    assert evx.outside_plan(PRIMARY['period_close'], set(cx.planmod.build_plan(close['run']['packs'])['fields'])) == ['period_end']
    closes = dp.load_template('demo-events-period-closes')
    assert closes['mapping'] == 'period_close_closes_wql.json'
    assert evx.outside_plan(CLOSES['period_close'], set(cx.planmod.build_plan(closes['run']['packs'])['fields'])) == []


def test_a_prompt_that_is_a_tenant_value_is_supplied_by_the_run_never_by_a_file():
    m = CLOSES['period_close']
    assert m['prompts'] == [['company', 'run_value']]
    with pytest.raises(evx.Refused, match='needs a value for its prompt company'):
        evx.query(m)
    for bad in ('Company One', 'ab' * 16 + '") OR x = ("', 'AB' * 16, ''):
        with pytest.raises(evx.Refused):
            evx.query(m, values={'company': bad})
    q = evx.query(m, values={'company': 'ab' * 16})
    assert q == ('SELECT workdayID, fiscalPeriod, status, dateAndTimeCompleted, expectedCompletionDate, company, periodCloseType '
                 f'FROM periodCloses(company = "{"ab" * 16}")')
    assert cx.planmod.wql_froms(q) == ['periodCloses'] and 'WHERE' not in q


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


# ---------------------------------------------------------------- step level (event records) --------------------

def test_event_records_become_step_rows_and_bp_02_gets_its_figure(step_pages, workers):
    """The synthetic step history, dressed as event records and shaped back, is the same table: the same steps,
    dates, owners and outcomes, so BP-02 reports what the engine reports on the history itself."""
    synth, expected = synthetic_events.build(workers, AS_OF)
    tables, observed = evx.shape({'bp_step': step_pages}, PRIMARY, SALT, worker_ids={w['id'] for w in workers})
    rows, o = tables['bp_step'], observed['bp_step']
    assert all(list(r) == engine.EXTRA['bp_step'] for r in rows)
    assert (o['grain'], o['instance_only'], o['step_gap'], o['approver_read']) == ('step', False, None, True)
    rd = o['reader']
    assert rd.dropped == {'automated_step_type': 2, 'status_not_in_the_mapping': 2, 'ended_with_no_end_date': 1, 'no_start': 1,
                          'repeated_id': 1, 'no_id': 1} and rd.kept == {}
    first, waiting = rows[:len(synth['bp_step'])], rows[len(synth['bp_step']):]
    cols = ('process', 'step', 'waiting_on', 'started', 'completed', 'outcome')
    assert [tuple(r[c] for c in cols) for r in first] == [tuple(x[c] for c in cols) for x in synth['bp_step']]
    # one key per person and one per transaction, the same wherever the person sits (awaiting, assigned, completed by)
    for col in ('approver', 'instance'):
        pairs = {(x[col], r[col]) for x, r in zip(synth['bp_step'], first)}
        assert len(pairs) == len({a for a, _ in pairs}) == len({b for _, b in pairs})
    assert all(re.fullmatch(r'a-[0-9a-f]{20}', r['approver']) and re.fullmatch(r'i-[0-9a-f]{20}', r['instance']) for r in rows)
    # the order is a number only where the source gives one (Workday often gives letters), and absence is never made up
    assert {r['step_order'] for r in first if r['process'] == 'Hire'} == {None}
    assert [r['step_order'] for r in first if r['process'] != 'Hire'] == [x['step_order'] for x in synth['bp_step'] if x['process'] != 'Hire']
    assert {r['absent_no_delegate'] for r in rows} == {0}
    assert len(waiting) == 12 and {(r['completed'], r['outcome'], r['waiting_on']) for r in waiting} == {('', 'open', 'manager')}
    res = _run(tables, workers, observed)
    bp02, bp06 = res[evx.BP02], res[evx.BP06]
    direct = _run({'bp_step': synth['bp_step'] + [dict(r, approver=f'manager-{n % 6}', instance=f'o{n}') for n, r in enumerate(waiting)]}, workers)[evx.BP02]
    assert bp02['metric'] == pytest.approx(direct['metric']) and bp02['status'] == direct['status'] == expected[evx.BP02] == 'red'
    assert bp02['note'] == evx.STEP_NOTE, 'the approvers were read and there was no date window'
    assert [{k: v for k, v in d.items() if k != 'days_absent_no_delegate'} for d in bp02['detail']] == [
        {k: v for k, v in d.items() if k != 'days_absent_no_delegate'} for d in direct['detail']]
    assert bp02['detail'] and all(d['n'] >= engine.MIN_COHORT and d['days_absent_no_delegate'] == 0 for d in bp02['detail'])
    # the share of instances reworked is not taken from step rows: the source hides send-backs unless asked
    assert (bp06['status'], bp06['metric'], bp06['detail'], bp06['note']) == ('not_assessable', None, [], evx.STEP_NO_REWORK)
    assert res['ASM-EV-FIN-03']['status'] == 'not_assessable'
    windowed = {r['id']: r for r in evx.qualify(engine.run_pack(PACK, workers, AS_OF, 's', extra=tables), observed, {'bp_step'})['results']}
    assert windowed[evx.BP02]['note'] == f'{evx.STEP_NOTE}; {evx.WINDOW_NOTE}'
    md = evx.limits_markdown(evx.limits(observed, PRIMARY))
    assert 'Read from `businessProcessSteps`' in md and 'Step level: one row per event record' in md and 'Instance level' not in md
    assert 'absent_no_delegate is 0 on every row' in md and '| awaiting_persons (person: compared or keyed, never written) |' in md
    by = {e['table']: e for e in evx.limits(observed, PRIMARY)}
    assert {'comments', 'lastComment', 'cycleTime', 'process', 'dueDate', 'statusAsText'} <= set(by['bp_step']['not_loaded_fields'])


def test_step_rows_say_what_they_could_not_read(step_pages, workers):
    # a gated pull reads no person or transaction: every step is still a row and nobody is keyed. Since SEC-043 it
    # reads the awaiting roles, so the owner is the same fixed code a full read gives
    gated_rows = [{k: v for k, v in r.items() if k in STEP_GATED} for r in step_pages]
    tables, observed = evx.shape({'bp_step': gated_rows}, PRIMARY, SALT)
    rows, o = tables['bp_step'], observed['bp_step']
    assert (o['step_gap'], o['approver_read']) == (None, False)
    assert {r['approver'] for r in rows} == {None}
    full_rows = evx.shape({'bp_step': step_pages}, PRIMARY, SALT)[0]['bp_step']
    assert [r['waiting_on'] for r in rows] == [r['waiting_on'] for r in full_rows]
    # without the roles the step type decides, as before
    no_roles = evx.shape({'bp_step': [{k: v for k, v in r.items() if k != 'awaitingRoles'} for r in gated_rows]},
                         PRIMARY, SALT)[0]['bp_step']
    assert {r['waiting_on'] for r in no_roles} == {'other'}
    assert len({r['instance'] for r in rows}) == len(rows), 'no transaction read: each record is its own instance'
    res = _run(tables, workers, observed)
    full = _run(*[x for x in [evx.shape({'bp_step': step_pages}, PRIMARY, SALT)[0]]], workers)[evx.BP02]
    assert res[evx.BP02]['metric'] == pytest.approx(full['metric']) and res[evx.BP02]['status'] == 'red'
    assert res[evx.BP02]['note'] == f'{evx.STEP_NOTE}; {evx.NO_APPROVER_NOTE}' and res[evx.BP02]['detail'] == []
    assert res[evx.BP06]['status'] == 'not_assessable'
    # without the completion dates every record would age to the run date; without step and type a row is no step
    for drop, what in ((('completedOn',), 'completion dates were'), (('step', 'stepType'), 'step and its type were')):
        t, ob = evx.shape({'bp_step': [{k: v for k, v in r.items() if k not in drop} for r in step_pages]}, PRIMARY, SALT)
        if 'bp_step' in t:
            assert ob['bp_step']['step_gap'] == evx.STEP_GAP.format(what=what)
            got = _run(t, workers, ob)[evx.BP02]
            assert (got['status'], got['metric'], got['note']) == ('not_assessable', None, ob['bp_step']['step_gap'])
    assert 'bp_step' in evx.shape({'bp_step': [{k: v for k, v in r.items() if k != 'step'} for r in step_pages]}, PRIMARY, SALT)[0]

    def one(**over):
        r = {'workdayID': 'x1', 'stepType': label('Approval'), 'createdOn': '2026-11-01T08:00:00Z', 'completedOn': '2026-11-03T08:00:00Z',
             'status': label('Successfully Completed'), **over}
        t, ob = evx.shape({'bp_step': [r]}, PRIMARY, SALT)
        return (t.get('bp_step') or [None])[0], ob['bp_step']
    row, _ = one()
    assert (row['step'], row['process'], row['waiting_on'], row['started'], row['completed'], row['outcome']) == (
        'Approval', evx.NO_PROCESS, 'other', '2026-11-01', '2026-11-03', 'approved')
    # statuses are matched exactly, on the instance label or the plain text; nothing unlisted is assumed
    for status, want in (('Awaiting Action', None), (' successfully  COMPLETED ', 'approved'), ('Denied', 'cancelled'), ('Sent Back', 'sent_back'),
                         ('Not Successfully Completed', None), ('Awaiting Action by Manager', None), ('Not Required', None)):
        row, ob = one(status=status)
        assert (row['outcome'] if row else None) == (want if status != 'Awaiting Action' else 'open'), status
    assert one(status=label('Awaiting Action'), completedOn=None)[0]['completed'] == ''
    assert one(status=label('Canceled'), completedOn=None)[1]['reason'] == 'no row of the extract could be shaped'
    assert one(createdOn='01/11/2026')[1]['reason'].startswith('a value arrived but none could be read')
    assert one(completedOn='2026-10-30')[0]['completed'] == '2026-11-01', 'never a negative wait'
    # who a step waits on: the awaiting roles first, by the mapping's words; then the step type; otherwise other
    for roles, want in ((['Manager'], 'manager'), (['HR Partner'], 'hr_partner'), (['Cost Center Manager'], 'finance_partner'),
                        (['Employee As Self'], 'employee'), (['Recruiter'], 'other'), ([], 'other')):
        assert one(awaitingRoles=[label(x) for x in roles])[0]['waiting_on'] == want, roles
    assert one(stepType=label('Approval by Manager'))[0]['waiting_on'] == 'manager'
    # SEC-043: a role that was read but matches no word is 'other', even when the step type would match; the raw
    # label (here an org and a person's name) reaches no field of the row
    raw = 'Northwind EMEA Close Committee (Jo Bloggs)'
    row = one(awaitingRoles=[label(raw)], stepType=label('Approval by Manager'))[0]
    assert row['waiting_on'] == 'other' and not any(w in json.dumps(row) for w in ('Northwind', 'Close Committee', 'Bloggs'))
    assert one(step=label('Finance step b - Approval'))[0]['waiting_on'] == 'other', 'the step label names a definition, not a role'
    # several awaiting people get no key (n counts people, never sets); the order of the fields is awaiting, assigned, completed by
    a = one(awaitingPersons=[person('W0001'), person('W0002')], completedBy=person('W0009'))[0]['approver']
    assert a is None and one(assignedToWorker=[person('W0003')], completedBy=person('W0009'))[0]['approver'] == evx.key(SALT, 'W0003')
    assert one(order1='2')[0]['step_order'] == 2 and one(order1='b')[0]['step_order'] is None and one(order1='1.5')[0]['step_order'] == 1.5


def test_no_person_survives_a_step_row(step_pages, workers, tmp_path):
    ids = {w['id'] for w in workers}
    tables, observed = evx.shape({'bp_step': step_pages}, PRIMARY, SALT, worker_ids=ids)
    evx.write_table('bp_step', tables['bp_step'], tmp_path / 'bp_step.tsv')
    text = (tmp_path / 'bp_step.tsv').read_text() + json.dumps(tables) + json.dumps(evx.limits(observed, PRIMARY))
    text += evx.limits_markdown(evx.limits(observed, PRIMARY))
    cells = set(re.split(r'[\t\n" ]', text))
    assert not ids & cells and not {r.get('workdayID') for r in step_pages} & cells
    for planted in (NAME, COMMENT, 'txn-', 'evt-', 'Employee As Self', 'HR Partner"'):
        assert planted not in text, planted
    one = step_pages[1]
    # a step or process label that holds a person seen in a person field, or a worker id, refuses the whole table
    for bad in (dict(one, step=label(f'Approval by {NAME}')), dict(one, businessProcessName=label(f'Hire: {NAME}')),
                dict(one, step=label(f"Approval by {sorted(ids)[3]}")), dict(one, step=None, stepType=label(sorted(ids)[4]))):
        with pytest.raises(evx.Refused, match='survived shaping'):
            evx.shape({'bp_step': [bad]}, PRIMARY, SALT, worker_ids=ids)
    # a step named by free text is not a label: it is not taken at all
    t, _ = evx.shape({'bp_step': [dict(one, step=f'Approval by {NAME}', businessProcessName='Hire for someone')]}, PRIMARY, SALT)
    assert (t['bp_step'][0]['step'], t['bp_step'][0]['process']) == ('Approval', evx.NO_PROCESS)


# ---------------------------------------------------------------- period close events ----------------------------

def test_the_period_close_source_has_no_period_end_so_fin_03_has_no_figure(closes_pages, workers, tmp_path):
    tables, observed = evx.shape({'period_close': closes_pages}, CLOSES, SALT)
    o = observed['period_close']
    assert tables == {} and (o['state'], o['grain'], o['reason']) == ('not shaped', 'close', evx.NO_FISCAL_PERIODS)
    fin03 = _run(tables, workers, observed)[evx.FIN03]
    assert (fin03['status'], fin03['metric'], fin03['detail'], fin03['note']) == ('not_assessable', None, [], evx.NO_FISCAL_PERIODS)
    text = run_events.render({'as_of': AS_OF, 'results': [fin03]}, {'period_close': 'not shaped'})
    assert f'Could not assess: {evx.NO_FISCAL_PERIODS}.' in text
    # what the source holds is counted for the private detail file only, and never becomes a figure of the check
    ctx = evx.detail(observed, tables)['period_close']['context']
    assert ctx == {'period_close_events': 13, 'complete': 12, 'not_complete': 1, 'complete_after_the_expected_date': 6,
                   'average_days_from_expected_completion_to_completion': 0.5}
    entries = evx.limits(observed, CLOSES)
    md = evx.limits_markdown(entries) + json.dumps(entries)
    assert 'Read from `periodCloses`' in md and 'has no period end date' in md and 'context' in md and 'fiscalPeriods' in md
    assert not re.search(r'\d{2,}', re.sub(r'(BP|FIN)-\d+', '', md)), 'no count, date or id in the limits report'
    assert NAME not in md and 'Company One' not in md
    by = {r['role']: r for r in next(e for e in entries if e['table'] == 'period_close')['roles']}
    assert by['period_end']['state'] == 'not in the extract' and by['expected']['state'] == 'read'
    assert by['period_end']['wql_field'] == 'fiscalPeriods.fiscalPeriodEndDate (joined)'
    # the expected completion date is never used as the period end, whatever a mapping says about other fields
    assert not any('expectedCompletionDate' == spec.get('field') for m in evx.load_all() for r, spec in m['fields'].items() if r == 'period_end')
    # the day a source with a period end is mapped, the same shaper gives rows, and FIN-03 its figure
    named = copy.deepcopy(CLOSES)
    named['period_close']['fields']['period_end'] = {'field': 'periodEndDate', 'stands_for': None}
    ends = {c['period']: c['period_end'] for c in synthetic_events.build(workers, AS_OF)[0]['period_close']}
    with_end = [dict(r, periodEndDate=ends.get(r['fiscalPeriod']['descriptor'], '2026-12-31')) for r in closes_pages]
    t, ob = evx.shape({'period_close': with_end}, named, SALT)
    rows = {r['period']: r for r in t['period_close']}
    assert len(rows) == 13 and rows['Company One / Month End / 2026-12'] == {'period': 'Company One / Month End / 2026-12',
                                                                           'period_end': '2026-12-31', 'closed': ''}
    got = _run(t, workers, ob)[evx.FIN03]
    assert got['status'] == 'amber' and 5 <= got['metric'] <= 6
    # the ledger status source has no period end either: the same reason on the check
    t2, o2 = evx.shape({'period_close': [{'ledgerPeriod': label('P1'), 'ledgerPeriodStatus': label('Closed'), 'lastUpdateDate': '2026-02-04'}]},
                       PRIMARY, SALT)
    assert t2 == {} and o2['period_close']['reason'] == evx.NO_PERIOD_END and o2['period_close']['reader'] is None
    assert _run(t2, workers, o2)[evx.FIN03]['note'] == evx.NO_PERIOD_END


def test_the_runner_shapes_each_pull_with_the_mapping_of_the_source_it_read(tmp_path, step_pages, bp_pages, closes_pages, capsys):
    s = _store(tmp_path, 'steps', {'businessProcessSteps.jsonl': step_pages})
    s2 = _store(tmp_path, 'closes', {'periodCloses.jsonl': closes_pages})
    assert run_events.main([str(s), str(s2)]) == 0
    out = capsys.readouterr().out
    assert {'bp_step: shaped', 'period_close: not shaped', 'journal: not read', 'events pack: ok'} <= set(out.strip().split('\n'))
    assert not re.search(r'\d{2,}', re.sub(r'snapshot/\S+', '', out)), 'no count in the log'
    res = {r['id']: r for r in json.loads((s / 'results' / 'events.json').read_text())['results']}
    assert res[evx.BP02]['status'] == 'red' and res[evx.BP02]['note'] == evx.STEP_NOTE
    assert res[evx.BP06]['note'] == evx.STEP_NO_REWORK and res[evx.FIN03]['note'] == evx.NO_FISCAL_PERIODS
    assert not (s / 'events' / 'period_close.tsv').exists()
    detail = json.loads((s / 'events_detail.json').read_text())
    assert detail['period_close']['context']['period_close_events'] == 13 and detail['bp_step']['rows'] > 0
    limits = (s / 'events_limits.md').read_text() + (s / 'events_limits.json').read_text()
    assert 'businessProcessSteps' in limits and 'periodCloses' in limits
    assert not re.search(r'\d{2,}', re.sub(r'(BP|FIN)-\d+', '', limits)), 'no count, date or id in the limits report'
    report_md = (s / 'results' / 'events_report.md').read_text()
    assert f'Could not assess: {evx.NO_FISCAL_PERIODS}.' in report_md and f'**Read this figure with care:** {evx.STEP_NOTE}.' in report_md
    # a file named for the table is read with the table's primary mapping: the step-level one
    by_table = _store(tmp_path, 'by-table', {'bp_step.jsonl': step_pages})
    assert run_events.run([by_table])[1]['tables']['bp_step'] == 'shaped'
    assert json.loads((by_table / 'events_limits.json').read_text())['tables'][0]['data_source'] == 'businessProcessSteps'
    # the instance source still works on its own, with its own mapping; both sources for one table are refused
    inst = _store(tmp_path, 'inst', {'businessProcessTransactions.jsonl': bp_pages})
    assert run_events.run([inst])[1]['tables']['bp_step'] == 'shaped'
    assert json.loads((inst / 'events_limits.json').read_text())['tables'][0]['data_source'] == 'businessProcessTransactions'
    both = _store(tmp_path, 'both', {'businessProcessTransactions.jsonl': bp_pages, 'businessProcessSteps.jsonl': step_pages})
    with pytest.raises(run_events.Refused, match='two extracts for bp_step'):
        run_events.run([both])
    with pytest.raises(run_events.Refused, match='two extracts for bp_step'):
        run_events.run([_store(tmp_path, 'a', {'businessProcessSteps.jsonl': step_pages}),
                        _store(tmp_path, 'b', {'businessProcessTransactions.jsonl': bp_pages})])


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


@pytest.fixture
def with_a_period_end(tmp_path, monkeypatch):
    """The mappings folder with a period end named for the ledger source (see MAPPINGS above)."""
    d = tmp_path / 'mappings'
    d.mkdir()
    for q in evx.MAPPINGS.glob('*.json'):
        m = json.loads(q.read_text())
        if q.name == 'period_close_wql.json':
            m['fields']['period_end']['field'] = 'fiscalPeriodEndDate'
        (d / q.name).write_text(json.dumps(m))
    monkeypatch.setattr(evx, 'MAPPINGS', d)


def test_the_runner_writes_only_under_the_store_and_prints_names_not_numbers(tmp_path, bp_pages, close_pages, workers, capsys,
                                                                             with_a_period_end):
    s = _store(tmp_path, 'bp', {'businessProcessTransactions.jsonl': bp_pages})
    s2 = _store(tmp_path, 'close', {'period_close.jsonl': close_pages})
    before = set(tmp_path.rglob('*'))
    assert run_events.main([str(s), str(s2)]) == 0
    out = capsys.readouterr().out
    lines = out.strip().split('\n')
    assert all(re.fullmatch(r'wrote [A-Za-z0-9_./-]+|[a-z_]+: (shaped|not shaped|not read|supplied|not supplied)|events pack: ok', x) for x in lines), lines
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

@pytest.mark.parametrize('template,table,check', [('demo-events-bp', 'steps', 'ASM-EV-BP-02'),
                                                  ('demo-events-bp-instances', 'bp_step', 'ASM-EV-BP-06'),
                                                  ('demo-events-close', 'period_close', 'ASM-EV-FIN-03')])
def test_an_event_request_runs_through_the_gate_with_one_read_only_get(tmp_path, bp_pages, close_pages, step_pages, template, table,
                                                                       check, request):
    if table == 'period_close':
        request.getfixturevalue('with_a_period_end')
    t = dp.load_template(template)
    m = evx.load_mapping(evx.MAPPINGS / t['mapping'])
    pf = set(cx.planmod.build_plan(t['run']['packs'])['fields'])
    want = evx.fields(m, pf)
    pages = {'steps': step_pages, 'bp_step': bp_pages, 'period_close': close_pages}[table]
    table = 'bp_step' if table == 'steps' else table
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
    if template == 'demo-events-bp':
        assert 'business process event record (a step) of every business process type' in notice and 'workdayID (the row key' in notice
        assert 'Filtered on createdOn (not selected): rows on or after 2026-09-02 only.' in notice
        assert 'Prompted with eventRecordStartMoment and eventRecordEndMoment (not selected)' in notice
        # SEC-043: the notice names the role field, as organisation data, and says it is not who holds the role
        assert 'The names of the roles or security groups a step is waiting on (awaitingRoles), not who holds them.' in notice
        org = notice.split('## What is read about the organisation', 1)[1].split('##', 1)[0]
        assert 'Awaiting Roles (`event_record.awaiting_roles`)' in org
        q = [parse_qs(urlparse(u).query)['query'][0] for meth, u in tr.requests if meth == 'GET'][0]
        assert q.startswith('SELECT workdayID, createdOn, completedOn, status, step, stepType, businessProcessName, awaitingRoles FROM businessProcessSteps(')
        # step-level rows give BP-02 its figure; the share of instances reworked needs the transaction source
        assert res[evx.BP02]['status'] in ('green', 'amber', 'red') and evx.STEP_NOTE in res[evx.BP02]['note']
        assert evx.NO_APPROVER_NOTE in res[evx.BP02]['note'] and evx.WINDOW_NOTE in res[evx.BP02]['note']
        assert (res[evx.BP06]['status'], res[evx.BP06]['metric'], res[evx.BP06]['note']) == ('not_assessable', None, evx.STEP_NO_REWORK)
        tsv = (out / 'events' / 'bp_step.tsv').read_text()
        assert NAME not in tsv and 'Manager approval' in tsv and '\ta-' not in tsv, 'no approver is keyed: no person field was read'
    elif table == 'bp_step':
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


def test_the_close_template_is_refused_before_any_read_because_no_source_has_a_period_end(tmp_path):
    tr = cx.ReplayTransport(tmp_path)
    out = tmp_path / 'out'
    code, said = dp.run({'template': 'demo-events-close', 'reason': 'test'}, '0003-close.json', out, env=ENV, transport=tr,
                        today=TODAY, now=lambda: NOW)
    assert code == 1 and said[-1] == 'REFUSED: the data source has no field for: period_end; nothing is read'
    assert tr.requests == [], 'not even the token call'
    assert not (out / 'extract').exists() and not (out / 'events').exists() and not (out / 'results').exists()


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


# ---------------------------------------------------------------- the capture request (0021) ---------------------

def test_the_capture_request_reads_only_mapped_fields_and_holds_no_tenant_id():
    sys.path.insert(0, str(ROOT / '.github' / 'scripts'))
    import handoff
    path = ROOT / 'capture' / 'requests' / '0021-asm025-event-rows.json'
    text = path.read_text()
    req = json.loads(text)
    handoff._capture(req)
    assert not re.search(r'\b[0-9a-f]{32}\b|myworkday|\*"\s*,\s*"where', text), 'no instance id and no host in the request'
    items = {it['name']: it for it in req['items']}
    steps, closes = PRIMARY['bp_step'], CLOSES['period_close']
    for name in ('bp_steps_created_on', 'bp_steps_created_on_prompted'):       # the mapped fields, by name, and the createdOn window
        q = items[name]['query']
        assert cx.wql_fields(q) == evx.fields(steps) and cx.planmod.wql_froms(q) == ['businessProcessSteps']
        assert q.endswith(' WHERE createdOn >= "2026-11-01"') and 'dateAndTimeInitiated' not in q and '*' not in q
    assert [a for a, _ in steps['prompts']] == re.findall(r'(\w+) = "2026', items['bp_steps_created_on_prompted']['query'].split(' WHERE ')[0])
    assert 'period_closes' not in items and 'prompt_from' not in text, 'period closes wait for a later request'
    assert items['asm025_fiscal_sources_describe']['describe'] == ['fiscalPeriods', 'companies'] and items['fiscal_periods']['source'] == 'fiscalPeriods'



def test_a_set_of_people_is_never_one_approver_key_and_sent_back_steps_do_not_age(workers):
    """Review fixes: n counts people, so a record awaiting several people has no approver key; a sent-back record with
    no completion date has ended and is not aged to the run date."""
    ids = [w['id'] for w in workers]
    base = {'businessProcessName': label('Hire'), 'stepType': label('Approval'), 'createdOn': '2026-11-02T08:00:00Z'}
    rows = [dict(base, workdayID='pair', step=label('Approval by Manager'), status=label('Awaiting Action'),
                 awaitingPersons=[person(ids[0]), person(ids[1])]),
            dict(base, workdayID='one', step=label('Approval by Manager'), status=label('Awaiting Action'),
                 awaitingPersons=[person(ids[2])]),
            dict(base, workdayID='back', step=label('Approval by Manager'), status=label('Sent Back'))]
    tables, observed = evx.shape({'bp_step': rows}, PRIMARY, SALT, worker_ids=set(ids))
    got = {r['instance']: r for r in tables['bp_step']}
    assert len(got) == 2, 'the sent-back record with no end date is dropped, not aged'
    approvers = sorted(r['approver'] is None for r in got.values())
    assert approvers == [False, True], 'one person gets a key; a pair gets none'


def test_a_role_label_read_by_a_gated_pull_reaches_no_output(tmp_path, step_pages):
    # SEC-043 review F4: plant distinctive role labels, run the gated BP-02 pull end to end, and scan every file it
    # wrote and every line it printed. Only the private raw extract (and its frozen snapshot copy) may hold them.
    planted = ['Zqxalpha Close Committee', 'Vorpal Payroll Approvers', 'Kestrel Benefits Desk']
    t = dp.load_template('demo-events-bp')
    m = evx.load_mapping(evx.MAPPINGS / t['mapping'])
    pf = set(cx.planmod.build_plan(t['run']['packs'])['fields'])
    want = evx.fields(m, pf)
    assert 'awaitingRoles' in want
    answer = [dict({k: v for k, v in r.items() if k in want}, awaitingRoles=[label(planted[i % 3])])
              for i, r in enumerate(step_pages)]
    d = tmp_path / 'replay'
    d.mkdir()
    url = cx.wql_url(HOST, TENANT, evx.query(m, pf, TODAY), 0)
    (d / (cx.replay_key('GET', url) + '.json')).write_text(json.dumps({'total': len(answer), 'data': answer}))
    out = tmp_path / 'out'
    code, said = dp.run({'template': 'demo-events-bp', 'reason': 'test'}, '0002-demo-events-bp.json', out, env=ENV,
                        transport=cx.ReplayTransport(d), today=TODAY, now=lambda: NOW)
    assert code == 0, said
    words = [p.split()[0] for p in planted]                       # made-up words no output holds otherwise
    for line in said:
        assert not any(w in line for w in words), line
    raw, scanned = [], 0
    for p in sorted(x for x in out.rglob('*') if x.is_file()):
        text = p.read_bytes().decode('utf-8', 'replace')
        hit = any(w in text for w in words)
        if p.name.startswith('wql_any') and p.suffix == '.jsonl':
            raw.append(p)
            assert hit and (p.stat().st_mode & 0o077) == 0, 'the raw extract is private'
            continue
        scanned += 1
        assert not hit, f'{p.relative_to(out)} holds a role label'
    assert raw and scanned >= 8, (raw, scanned)

# ---------------------------------------------------------------- ASM-029: the fiscal period join and the company prompt

def wid(text):
    """A Workday-style instance id (32 hex characters) for a test value."""
    import hashlib
    return hashlib.md5(text.encode()).hexdigest()


@pytest.fixture(scope='module')
def fiscal_rows(workers):
    """fiscalPeriods as the capture of 2026-12-01 showed it: workdayID is the fiscal period's id, the end date a plain
    date. One row with an id that is not an instance id and one with no end date, which must not join."""
    rows = [{'workdayID': wid(c['period']), 'fiscalPeriodEndDate': c['period_end'], 'fiscalPeriod': {'id': wid(c['period']), 'descriptor': c['period']}}
            for c in synthetic_events.build(workers, AS_OF)[0]['period_close']]
    rows += [{'workdayID': wid('2026-12'), 'fiscalPeriodEndDate': '2026-12-31'}, {'workdayID': 'P-2027-01', 'fiscalPeriodEndDate': '2027-01-31'},
             {'workdayID': wid('2027-02'), 'fiscalPeriodEndDate': None}]
    return rows


def company_closes(workers, company, late=0):
    """periodCloses as a gated read returns it for one company: the row key, the fiscal period, status, completion."""
    rows = []
    for c in synthetic_events.build(workers, AS_OF)[0]['period_close']:
        closed = dt.date.fromisoformat(c['closed']) + dt.timedelta(days=late)
        rows.append({'workdayID': wid(f"{company}|{c['period']}"), 'fiscalPeriod': {'id': wid(c['period']), 'descriptor': c['period']},
                     'status': 'Complete', 'dateAndTimeCompleted': f'{closed}T18:00:00.000Z'})
    rows.append({'workdayID': wid(f'{company}|2026-12'), 'fiscalPeriod': {'id': wid('2026-12'), 'descriptor': '2026-12'}, 'status': 'In Progress'})
    rows.append({'workdayID': wid(f'{company}|old'), 'fiscalPeriod': {'id': wid('not read'), 'descriptor': '2019-01'},
                 'status': 'Complete', 'dateAndTimeCompleted': '2019-02-09T18:00:00.000Z'})
    return rows


def test_lookups_are_checked_and_read_only_ids_and_dates():
    lks = evx.load_lookups()
    assert set(lks) == {'fiscal_period_end', 'company'}
    fp, co = lks['fiscal_period_end'], lks['company']
    assert evx.lookup_query(fp) == 'SELECT workdayID, fiscalPeriodEndDate FROM fiscalPeriods'
    assert evx.lookup_query(co) == 'SELECT workdayID FROM companies'
    assert evx.lookups_of(CLOSES['period_close']) == ['fiscal_period_end', 'company']
    assert evx.lookups_of(PRIMARY['bp_step']) == [] and evx.lookups_of(PRIMARY['period_close']) == []
    assert evx.read_lookup([{'workdayID': 'ab' * 16, 'fiscalPeriodEndDate': '2026-01-31T00:00:00'}, {'workdayID': 'Company One', 'fiscalPeriodEndDate': '2026-01-31'},
                            {'workdayID': 'cd' * 16, 'fiscalPeriodEndDate': 'January'}], fp) == {'ab' * 16: '2026-01-31'}
    ids = [{'workdayID': wid(str(n))} for n in range(120)] + [{'workdayID': 'GMS_USA'}, {'workdayID': wid('1')}]
    got, capped = evx.read_lookup(ids, co)
    assert len(got) == co['max_values'] == 100 and capped and got == sorted(got) and 'GMS_USA' not in got
    assert evx.read_lookup(ids[:3], co) == (sorted(wid(str(n)) for n in range(3)), False)


def test_a_bad_lookup_or_a_bad_join_is_refused(tmp_path):
    good = json.loads((evx.LOOKUPS / 'company.json').read_text())
    for bad in ({'kind': 'table'}, {'data_source': 'companies(x = "y")'}, {'key': 'workday id'}, {'max_values': 0},
                {'max_values': True}, {'scope': 'every company <b>'}, {'kind': 'join'}):
        p = tmp_path / 'lk.json'
        p.write_text(json.dumps({**good, **bad}))
        with pytest.raises(ValueError, match='lookup lk.json'):
            evx.load_lookup(p)
    m = json.loads((evx.MAPPINGS / 'period_close_closes_wql.json').read_text())
    for change in (lambda d: d['fields']['period_end'].update(field='periodEnd'),          # a joined role names no field
                   lambda d: d['fields']['period_end'].update(join='company'),             # a join names a join lookup
                   lambda d: d['fields']['status'].update(join='fiscal_period_end'),      # only a date role is joined
                   lambda d: d.update(prompt_lookups={'company': 'fiscal_period_end'}),
                   lambda d: d.update(prompt_lookups={'period': 'company'})):
        d = copy.deepcopy(m)
        change(d)
        p = tmp_path / 'm.json'
        p.write_text(json.dumps(d))
        with pytest.raises(ValueError, match='mapping m.json'):
            evx.load_mapping(p)


def test_the_period_end_is_joined_from_the_fiscal_periods_and_fin_03_has_its_figure(workers, fiscal_rows):
    rows = company_closes(workers, 'one') + company_closes(workers, 'two', late=2)
    joins = {'fiscal_period_end': evx.read_lookup(fiscal_rows, evx.load_lookups()['fiscal_period_end'])}
    tables, observed = evx.shape({'period_close': rows}, CLOSES, SALT, joins=joins)
    o = observed['period_close']
    assert o['state'] == 'shaped'
    got = tables['period_close']
    # two companies' closes of one period stay two rows; the open close has no close date; a period the fiscal
    # period read does not hold is dropped, never given an end date
    assert len(got) == 2 * 12 + 2 and sum(not r['closed'] for r in got) == 2
    assert o['reader'].dropped == {'period_not_in_the_fiscal_period_read': 2}
    assert {r['period_end'] for r in got} <= {f['fiscalPeriodEndDate'] for f in fiscal_rows if f['fiscalPeriodEndDate']}
    assert not any(wid(x) in json.dumps(got) for x in ('one|2026-12', '2026-12')), 'no instance id is written'
    res = _run(tables, workers, observed)[evx.FIN03]
    ref = _run({'period_close': [{'period': c['period'], 'period_end': c['period_end'], 'closed': c['closed']}
                                 for c in synthetic_events.build(workers, AS_OF)[0]['period_close']]}, workers)[evx.FIN03]
    assert res['status'] in ('green', 'amber', 'red') and res['metric'] == pytest.approx(ref['metric'] + 1, abs=0.01)
    entries = evx.limits(observed, CLOSES)
    by = {r['role']: r for r in next(e for e in entries if e['table'] == 'period_close')['roles']}
    assert (by['period_end']['state'], by['period_end']['source_types']) == ('read', ['date (joined)'])
    md = evx.limits_markdown(entries)
    assert 'joined from the fiscal period read' in md and not re.search(r'\b[0-9a-f]{32}\b', md)
    # a fiscal period read that holds none of the close events' periods: said exactly, no figure
    t2, o2 = evx.shape({'period_close': rows}, CLOSES, SALT, joins={'fiscal_period_end': {wid('x'): '2026-01-31'}})
    assert t2 == {} and o2['period_close']['reason'] == evx.NO_JOINED_END
    assert _run(t2, workers, o2)[evx.FIN03]['note'] == evx.NO_JOINED_END


def test_the_runner_joins_a_fiscal_period_extract_from_any_store(tmp_path, workers, fiscal_rows, capsys):
    s = _store(tmp_path, 'closes', {'periodCloses.jsonl': company_closes(workers, 'one')})
    s2 = _store(tmp_path, 'fiscal', {'fiscalPeriods.jsonl': fiscal_rows})
    assert run_events.main([str(s), str(s2)]) == 0
    out = capsys.readouterr().out
    assert 'period_close: shaped' in out and not re.search(r'\d{2,}', re.sub(r'snapshot/\S+', '', out))
    res = {r['id']: r for r in json.loads((s / 'results' / 'events.json').read_text())['results']}
    assert res[evx.FIN03]['metric'] is not None and res[evx.FIN03]['status'] != 'not_assessable'
    assert all(c.get('who_can_fix') for c in PACK['checks']), 'every events check says who can fix it'
    report_md = (s / 'results' / 'events_report.md').read_text()
    if res[evx.FIN03]['status'] in ('red', 'amber'):
        assert '**Who can fix it:** The financial controller' in report_md
    snaps = list((s / 'snapshot').glob('*-pull2'))
    assert snaps and (snaps[0] / 'fiscalPeriods.jsonl').is_file(), 'the joined read is kept with its pull'
    with pytest.raises(run_events.Refused, match='two extracts for the fiscal_period_end lookup'):
        run_events.run([_store(tmp_path, 'c2', {'periodCloses.jsonl': []}), _store(tmp_path, 'f1', {'fiscalPeriods.jsonl': fiscal_rows}),
                        _store(tmp_path, 'f2', {'fiscalPeriods.jsonl': fiscal_rows})])


def _replay_period_closes(d, companies, fiscal_rows, workers, missing=()):
    """Recordings for the period closes run: the two lookups, then one periodCloses read per company. A company in
    missing has no recording, so its read fails."""
    m, lks = CLOSES['period_close'], evx.load_lookups()
    pf = set(cx.planmod.build_plan(['FIN-03'])['fields'])
    d.mkdir(exist_ok=True)

    def put(query, rows):
        (d / (cx.replay_key('GET', cx.wql_url(HOST, TENANT, query, 0)) + '.json')).write_text(json.dumps({'total': len(rows), 'data': rows}))
    put(evx.lookup_query(lks['fiscal_period_end']), [{k: r.get(k) for k in ('workdayID', 'fiscalPeriodEndDate')} for r in fiscal_rows])
    put(evx.lookup_query(lks['company']), [{'workdayID': wid(c)} for c in companies] + [{'workdayID': 'GMS_USA'}])
    for n, c in enumerate(companies):
        if c not in missing:
            put(evx.query(m, pf, TODAY, {'company': wid(c)}), company_closes(workers, c, late=n))


@pytest.mark.parametrize('companies,missing', [(['one'], ()), (['one', 'two', 'three'], ()), (['one', 'two', 'three'], ('two',))])
def test_the_period_closes_template_reads_the_lookups_then_once_per_company_and_logs_the_same_lines(
        tmp_path, workers, fiscal_rows, companies, missing):
    _replay_period_closes(tmp_path / 'replay', companies, fiscal_rows, workers, missing)
    tr = cx.ReplayTransport(tmp_path / 'replay')
    out = tmp_path / 'out'
    code, said = dp.run({'template': 'demo-events-period-closes', 'reason': 'test'}, '0004-closes.json', out, env=ENV,
                        transport=tr, today=TODAY, now=lambda: NOW)
    assert code == 0, said
    gets = [parse_qs(urlparse(u).query)['query'][0] for meth, u in tr.requests if meth == 'GET']
    assert all(meth in ('GET', 'POST') for meth, _ in tr.requests) and all(u.endswith('/token') for meth, u in tr.requests if meth == 'POST')
    assert gets[:2] == ['SELECT workdayID, fiscalPeriodEndDate FROM fiscalPeriods', 'SELECT workdayID FROM companies']
    assert gets[2:] == [evx.query(CLOSES['period_close'], set(cx.planmod.build_plan(['FIN-03'])['fields']), TODAY, {'company': wid(c)})
                        for c in sorted(companies, key=wid)], 'once per company id, in id order; GMS_USA is not an id'
    # the public log is the same whatever the tenant holds: how many companies, and whether a read failed
    rest = [x for x in said if not x.startswith('::add-mask::') and not x.startswith('wrote snapshot/')]
    assert rest == ['gate inputs written: run.json, granted.csv, notice.md, reads.json, what-we-read.md',
                    'lookup reads done: fiscalPeriods, companies',
                    "periodCloses reads done, one for each id of the lookup (how many, and each read's status, are in the sealed artifact)",
                    'wrote events/period_close.tsv', 'wrote events_limits.md', 'wrote events_limits.json', 'wrote events_detail.json',
                    'wrote results/events.json', 'wrote results/events_report.md', 'wrote events_summary.json',
                    'bp_step: not read', 'period_close: shaped', 'journal: not read', 'time_block: not shaped',
                    'account_reconciliation: not shaped', 'project_plan: not shaped', 'holiday: not supplied', 'events pack: ok']
    text = '\n'.join(said)
    for c in companies + ['GMS_USA']:
        assert wid(c) not in text and c.upper() not in text
    res = {r['id']: r for r in json.loads((out / 'results' / 'events.json').read_text())['results']}
    assert res[evx.FIN03]['metric'] is not None and res[evx.FIN03]['status'] != 'not_assessable'
    tsv = (out / 'events' / 'period_close.tsv').read_text()
    assert len(tsv.strip().split('\n')) - 1 == 13 * (len(companies) - len(missing)) and not re.search(r'\b[0-9a-f]{32}\b', tsv)
    failed = sorted(p.parent.name for p in (out / 'pulls').glob('read-*/failed.txt'))
    assert len(failed) == len(missing), 'a failed company read is kept private'
    assert (evx.PARTIAL_NOTE in (res[evx.FIN03].get('note') or '')) == bool(missing), 'a figure on part of the companies says so'
    assert not list((out / 'pulls' / 'lookup-company').glob('extract/*')), 'the company ids are used, not kept as rows'
    assert json.loads((out / 'pulls' / 'lookup-company' / 'ids.json').read_text()) == {'ids': len(companies), 'capped_at_max_values': False}
    cfg = json.loads((out / 'run.json').read_text())
    notice = (out / 'notice.md').read_text()
    assert all(f'- {line}' in notice for line in cfg['read_scope']) and len(cfg['read_scope']) == 7
    assert 'periodCloses is read once for each id the companies read gave' in notice and 'fiscalPeriodEndDate' in notice
    assert cx.gatemod.noticemod.text_hash(notice) == cfg['notice']['notice_sha256']
    for p in (out / 'pulls').glob('*/pull_record.json'):
        assert json.loads(p.read_text())['notice_sha256'] == cfg['notice']['notice_sha256'], 'every read runs under the one notice'
    assert (out / 'pull_record.json').is_file() and (out / 'extract' / 'fiscalPeriods.jsonl').is_file()


class _Expiring(cx.ReplayTransport):
    """A tenant that answers one company's read the way an expired token looks (a 401): it can depend on the company."""

    def __init__(self, folder, bad):
        super().__init__(folder)
        self.bad = bad

    def __call__(self, method, url, body=None, headers=None):
        if method == 'GET' and self.bad in url:
            self.requests.append((method, url))
            raise cx.TokenExpired(cx.ENV_EXPIRED.format(code=401))
        return super().__call__(method, url, body, headers)


@pytest.mark.parametrize('companies,missing,expired', [([], (), None), (['one'], ('one',), None), (['one', 'two'], (), 'two')])
def test_no_company_a_failed_one_or_an_expired_looking_one_changes_neither_the_exit_code_nor_the_lookup_lines(
        tmp_path, workers, fiscal_rows, companies, missing, expired):
    _replay_period_closes(tmp_path / 'replay', companies, fiscal_rows, workers, missing)
    tr = _Expiring(tmp_path / 'replay', wid(expired)) if expired else cx.ReplayTransport(tmp_path / 'replay')
    out = tmp_path / 'out'
    code, said = dp.run({'template': 'demo-events-period-closes', 'reason': 'test'}, '0005-closes.json', out, env=ENV,
                        transport=tr, today=TODAY, now=lambda: NOW)
    assert code == 0, said
    assert 'lookup reads done: fiscalPeriods, companies' in said and 'events pack: ok' in said
    assert not [x for x in said if x.startswith(('FAILED', 'REFUSED'))] and 'TokenExpired' not in '\n'.join(said)
    assert (out / 'pull_record.json').is_file(), 'a signed record at the top whatever the reads gave'
    res = {r['id']: r for r in json.loads((out / 'results' / 'events.json').read_text())['results']}
    if expired:
        assert res[evx.FIN03]['metric'] is not None and evx.PARTIAL_NOTE in res[evx.FIN03].get('note', '')
    else:
        assert res[evx.FIN03]['status'] == 'not_assessable'


def test_a_prompt_value_is_matched_whole_and_a_period_with_no_label_is_never_named_by_its_id(workers, fiscal_rows):
    m = CLOSES['period_close']
    with pytest.raises(evx.Refused):
        evx.query(m, values={'company': 'a' * 32 + '\n'})
    lk = evx.load_lookups()
    assert evx.read_lookup([{'workdayID': 'a' * 32 + '\n'}], lk['company']) == (['a' * 32], False), 'stripped text, whole match'
    rows = [dict(r, fiscalPeriod={'id': r['fiscalPeriod']['id']}) for r in company_closes(workers, 'one')]
    joins = {'fiscal_period_end': evx.read_lookup(fiscal_rows, lk['fiscal_period_end'])}
    tables, _ = evx.shape({'period_close': rows}, CLOSES, SALT, joins=joins)
    assert tables['period_close'] and not re.search(r'[0-9a-f]{32}', json.dumps(tables['period_close']))
    # a journal mapping beside the close shape does not trip over the close shape's join
    jm = copy.deepcopy(PRIMARY['journal'])
    for role in jm['fields']:
        jm['fields'][role]['field'] = jm['fields'][role].get('field') or f'f_{role}'
    evx.shape({'period_close': rows, 'journal': []}, {**CLOSES, 'journal': jm}, SALT, joins=joins)
