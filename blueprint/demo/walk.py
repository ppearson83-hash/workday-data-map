"""Walk the demo company from hire to first invoice as signed-in people (AI-014).

    blueprint/demo/build.sh -d demo && python3 blueprint/demo/walk.py -d demo [--json]

Run on a freshly built demo company (blueprint/demo/build.sh). Every decision is made by a signed-in person through the
same functions the app calls, under core_app with token claims, so row security, separation of duties and the agent
rules all apply:

  1. HR partner P-000007 dry-runs, then starts, the hire of Rowan Example into open requisition POS-001441
     (Client Services team 1) from 2026-11-02 (hr_event, HR-002).
  2. Each approver the hire routes to decides it in their inbox (inbox_decide) until the process completes and one
     worker.hired event exists.
  3. Staffing and the first week of time. No signed-in command writes these yet (the staffing write and PSA-003's
     log_time are later rows), so this step loads them as the owner the way the PSA seed loads time: an Analyst
     assignment on PRJ-001 and 5 days of 7 hours as drafts, submitted through timesheet_submission (PSA-002), then
     the weekly routing run (time_route, PSA-004). It is the only owner step and it prints as one.
  4. The project manager approves the project's waiting time, the new hire's week included (approve_time).
  5. The project manager drafts the invoice (draft_invoice, PSA-005); its lines sum to get_unbilled and one line
     carries the new hire's 35 hours.
  6. Invoice approver P-000009, who neither drafted it nor has time on it, approves it, and exactly one
     customer_invoice.approved event leaves through the outbox for Finance (FIN-007).

Signing in: each actor gets an auth id derived from their public id (what an identity provider link would hold), and
every session sets request.jwt.claims to it. The script prints one line per step and exits 1 on the first failure;
--json prints the result as JSON instead. The story's dates are fixed (hire, week of time, invoice cut-off), so two
runs on two fresh builds give the same people, hours and amounts. Workday-style stamps the functions take from the
run day (the invoice and due date, decision and event times, and warnings such as back-dated or past the payroll
cut-off) follow the day it runs, so a checksum taken after the walk is not stable.
"""
import argparse, json, subprocess, sys
from decimal import Decimal

HIRE_DATE = '2026-11-02'
WEEK_END = '2026-11-06'
THROUGH = '2026-11-08'
PROJECT = 'PRJ-001'
HR_PARTNER = 'P-000007'
INVOICE_APPROVER = 'P-000009'
POSITION = 'POS-001441'
NEW_HIRE = {'given': 'Rowan', 'family': 'Example', 'work_email': 'rowan.example@demo.invalid'}


class WalkError(Exception):
    pass


class Db:
    def __init__(self, psql_args):
        self.args = psql_args

    def _run(self, sql):
        return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *self.args], input=sql,
                              capture_output=True, text=True)

    def owner(self, sql):
        """A query as the database owner (the migration role): setup and checks only."""
        r = self._run(f'set search_path = psa, public;\n{sql};\n')
        if r.returncode:
            raise WalkError(r.stderr.strip())
        return r.stdout.strip()

    def sign_in(self, public_id):
        """The auth id an identity provider link would hold for this person; set once, the same on every run."""
        auth = self.owner(f"update person set auth_user_id = coalesce(auth_user_id, md5('auth:' || public_id)::uuid) "
                          f"where public_id = '{public_id}' returning auth_user_id")
        if not auth:
            raise WalkError(f'no person {public_id}')
        return auth.split('\n')[0]

    def as_person(self, public_id, sql):
        """sql in one transaction as the signed-in person, through the app role; returns its last output line."""
        claims = json.dumps({'sub': self.sign_in(public_id)})
        r = self._run(f"begin;\nselect set_config('request.jwt.claims', '{claims}', true) \\g /dev/null\n"
                      f"set local role core_app;\nset local search_path = psa, public;\n{sql};\ncommit;\n")
        if r.returncode:
            raise WalkError(f'as {public_id}: {r.stderr.strip()}')
        out = r.stdout.strip().split('\n')
        return out[-1] if out else ''


def lit(value):
    return "'" + json.dumps(value).replace("'", "''") + "'::jsonb"


def walk(db, say):
    out = {}
    if db.owner(f"select count(*) from position where public_id = '{POSITION}' and status = 'open'") != '1':
        raise WalkError(f'{POSITION} is not open: run this on a freshly built demo company (blueprint/demo/build.sh)')

    # 1. The hire, dry run then real.
    request = {'person': NEW_HIRE, 'hire_date': HIRE_DATE, 'worker_type': 'employee',
               'position_id': db.owner(f"select id from position where public_id = '{POSITION}'"),
               'pay': {'amount': 45000, 'currency': 'GBP', 'frequency': 'annual'},
               # Client Services' company and the first cost centre, as blueprint/demo/seed.sql gives team 1
               'company_id': db.owner("select md5('org_company:2')::uuid"),
               'cost_center_id': db.owner("select md5('cost_center:1')::uuid")}
    db.sign_in(HR_PARTNER)   # linking a sign-in is itself a recorded change, so count after it
    before = db.owner('select count(*) from event_log')
    plan = json.loads(db.as_person(HR_PARTNER, f"select hr_event('hire', {lit(request)}, true, null)"))
    if plan.get('blocked') or db.owner('select count(*) from event_log') != before:
        raise WalkError(f"the hire dry run is blocked or wrote: {plan.get('warnings')}")
    route = [r['step_key'] for r in plan['route']]
    warned = sorted({w['rule_id'] for w in plan.get('warnings') or []})
    out['hire_warnings'] = warned
    say(f"1. {HR_PARTNER} dry-runs the hire into {POSITION}: route {', '.join(route)}"
        f"{'; warnings ' + ', '.join(warned) if warned else ''}; nothing written")
    started = json.loads(db.as_person(HR_PARTNER, f"select hr_event('hire', {lit(request)}, false, 'demo-walk-hire')"))
    inst = started['bp_instance_id']

    # 2. Each routed approver decides in their own inbox.
    decided = []
    for _ in range(10):
        task = db.owner(f"select t.id || '|' || p.public_id from bp_task t join person p on p.id = t.assignee_person_id "
                        f"where t.bp_instance_id = '{inst}' and t.status = 'open' order by t.created_at, t.id limit 1")
        if not task:
            break
        task_id, who = task.split('|')
        res = json.loads(db.as_person(who, f"select inbox_decide('{task_id}', 'approved', null)"))
        if not res.get('ok'):
            raise WalkError(f'{who} could not approve the hire: {res}')
        decided.append(who)
    if db.owner(f"select status from bp_instance where id = '{inst}'") != 'completed':
        raise WalkError('the hire did not complete')
    emp_id = db.owner(f"select subject_id from event_log where bp_instance_id = '{inst}' and event_type = 'worker.hired'")
    if len(emp_id.split('\n')) != 1 or not emp_id:
        raise WalkError('expected exactly one worker.hired event')
    hired = db.owner(f"select p.public_id || '|' || e.worker_number from employment e join person p on p.id = e.person_id "
                     f"where e.id = '{emp_id}'").split('|')
    out['hire'] = {'person': hired[0], 'worker_number': hired[1], 'approved_by': decided,
                   'position_status': db.owner(f"select status from position where public_id = '{POSITION}'")}
    say(f"2. approved in the inbox by {', '.join(decided)}: {hired[0]} ({hired[1]}) hired, {POSITION} "
        f"{out['hire']['position_status']}")

    # 3. Owner step: staffing and the first week of time, then the weekly routing run.
    project = db.owner(f"select id from project where code = '{PROJECT}'")
    db.owner(f"""insert into resource_assignment (project_id, employment_id, project_role_id, booking_type, source)
                 select '{project}', '{emp_id}', id, 'hard', 'manual' from project_role where name = 'Analyst'""")
    db.owner(f"""insert into time_entry (employment_id, project_id, work_date, hours, status, comment)
                 select '{emp_id}', '{project}', d::date, 7, 'draft', 'Onboarding and workshops'
                 from generate_series(date '{HIRE_DATE}', date '{WEEK_END}', interval '1 day') d""")
    db.owner(f"""insert into timesheet_submission (employment_id, period_start, period_end, entry_count, total_hours)
                 values ('{emp_id}', date '{HIRE_DATE}', date '{WEEK_END}', 5, 35)""")
    db.owner(f"select count(*) from time_route(date '{HIRE_DATE}')")
    say(f"3. owner step (no signed-in command yet): {hired[0]} staffed on {PROJECT} as Analyst, 35 hours submitted "
        f"for the week of {HIRE_DATE}, weekly routing run")

    # 4. The project manager approves the project's waiting time.
    pm = db.owner(f"select p.public_id from project j join person p on p.id = j.manager_person_id where j.code = '{PROJECT}'")
    tasks = db.owner(f"""select string_agg(distinct t.id::text, ',') from bp_task t join time_approval a on a.bp_task_id = t.id
                         join time_entry e on e.id = a.time_entry_id
                         where t.status = 'open' and a.outcome = 'waiting' and e.project_id = '{project}'""")
    if not tasks:
        raise WalkError(f'no time is waiting on {PROJECT}')
    db.as_person(pm, f"select approve_time(array[{','.join(repr(t) for t in tasks.split(','))}]::uuid[])")
    new_hours = db.owner(f"select coalesce(sum(hours), 0) from time_entry where employment_id = '{emp_id}' and status = 'approved'")
    if float(new_hours) != 35:
        raise WalkError(f'expected 35 approved hours for the new hire, got {new_hours}')
    say(f"4. project manager {pm} approves {len(tasks.split(','))} time task(s) on {PROJECT}, the new hire's 35 hours included")

    # 5. The project manager drafts the invoice.
    unbilled = db.as_person(pm, f"select coalesce(sum(amount), 0) from get_unbilled('{project}', date '{THROUGH}') "
                                f"where status = 'unbilled'")
    inv = db.as_person(pm, f"select draft_invoice('{project}', null, date '{THROUGH}')")
    x = json.loads(db.as_person(pm, f"select get_invoice('{inv}')"))
    lines_total = sum(Decimal(str(l['amount'])) for l in x['lines'])
    if x['status'] != 'draft' or Decimal(unbilled) != lines_total:
        raise WalkError(f"the draft does not match get_unbilled: {lines_total} against {unbilled}")
    hire_rows = db.owner(f"""select count(*) from invoice_line_source s join invoice_line l on l.id = s.invoice_line_id
                             join billable_transaction b on b.id = s.billable_transaction_id
                             where l.invoice_id = '{inv}' and b.employment_id = '{emp_id}'""")
    if hire_rows != '5':
        raise WalkError(f'expected the new hire\'s 5 days on the draft, found {hire_rows}')
    say(f"5. {pm} drafts invoice {x.get('number') or inv}: {len(x['lines'])} line(s), net {lines_total} "
        f"(equal to get_unbilled), the new hire's 5 days on it")

    # 6. The invoice approver approves; one event goes to Finance.
    db.as_person(INVOICE_APPROVER, f"select approve_invoice('{inv}')")
    status = db.owner(f"select status from invoice where id = '{inv}'")
    events = db.owner(f"select count(*) from outbox where topic = 'customer_invoice.approved' and subject_id = '{inv}'")
    if status != 'approved' or events != '1':
        raise WalkError(f'expected an approved invoice and one outbox event, got {status} and {events}')
    out['invoice'] = {'project': PROJECT, 'drafted_by': pm, 'approved_by': INVOICE_APPROVER, 'lines': len(x['lines']),
                      'net_amount': str(lines_total), 'new_hire_rows': int(hire_rows), 'status': status,
                      'outbox_events': int(events)}
    say(f"6. {INVOICE_APPROVER} approves it: status {status}, 1 customer_invoice.approved event in the outbox for Finance")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--json', action='store_true', help='print the result as JSON')
    args, psql_args = ap.parse_known_args(argv)
    db = Db(psql_args)
    say = (lambda s: None) if args.json else print
    try:
        out = walk(db, say)
    except WalkError as e:
        print(f'walk-through stopped: {e}', file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(out, indent=2, sort_keys=True))
    else:
        print('walk-through complete: hire to first approved invoice, every decision by a signed-in person')
    return 0


if __name__ == '__main__':
    sys.exit(main())
