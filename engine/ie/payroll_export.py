"""HR-010: one company's payroll period, as the core hands it over, turned into a payroll export file run.

The core (blueprint/core, migration 0074) owns the export: who may run it, which employees and values belong to the
period, the control totals, what changed since the last file, and the locked record of each version. Its function
payroll_export_plan(company, month) returns one period as JSON in this shape (the input contract; amounts are decimal
text):

    {"export": {"company_code": "...", "period_start": "YYYY-MM-DD", "period_end": "YYYY-MM-DD", "version": 1,
                "kind": "full" | "delta" | "rerun", "content_sha256": "...", "recorded_file_sha256": null | "..."},
     "control": {"employee_count": 0, "starters": 0, "leavers": 0, "total_base_pay": "0.00", "currency": "GBP"},
     "file": {"lines": 0, "total_base_pay": "0.00"},
     "employees": [{"employee_number": "...", "first_name": "...", "last_name": "...", "date_of_birth": "YYYY-MM-DD",
                    "legal_sex": "Female", "email": "...", "start_date": "YYYY-MM-DD", "end_date": "",
                    "annual_salary": "0.00", "salary_effective_from": "YYYY-MM-DD", "payment_type": "Salary",
                    "change": "new" | "changed"}],
     "removed": [{"employee_number": "..."}],
     "next_period": [{"employee_number": "...", "change": "hire", "effective_date": "YYYY-MM-DD"}],
     "exceptions": [{"employee_number": "...", "problem": "..."}],
     "blocked": false, "reasons": []}

control holds the period's totals as the core counts them; file holds the figures of this file (for a delta, the
changed employees only). The payroll export run (ie.run_integration with a money block, INT-017) ties the file it
writes to file.lines and file.total_base_pay and refuses on any difference. For a full file the control totals must
also be the file's own: this module recounts employees, starters, leavers and base pay from the employee records and
refuses the hand-off when they differ.

    python3 -m ie payroll-export <plan.json> <folder outside git> --payroll-calendar-id ID --earnings-rate-id ID

writes <folder>/entries.json, params.yaml, control.json, report.json and report.md. The report is the export report:
Xero has no period file, so the period, version, control totals, the list of changes and the next-period section live
there and in the core's export record, not in the file. Then

    python3 -m ie.run_integration examples/payroll_export_xero <folder>/entries.json --params <folder>/params.yaml \\
        --control <folder>/control.json --runs <runs folder> -o <file>
    python3 -m ie payroll-export-verify <plan.json> <file>

The second prints the file's sha256 and size for payroll_export_lock, and for a rerun refuses a file whose sha256 is
not the one the export record holds. Nothing here talks to the provider or pays anyone (SEC-002). Messages name
problems and positions, never names, dates of birth or amounts (safe to log).
"""
import datetime, hashlib, json, os, re, sys
from decimal import Decimal
import yaml
from . import delta

AMOUNT = re.compile(r'\d{1,13}(\.\d{1,2})?')
DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
SHA = re.compile(r'[0-9a-f]{64}')
UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
KEYS = ('employee_number', 'first_name', 'last_name', 'date_of_birth', 'legal_sex', 'email', 'start_date', 'end_date',
        'annual_salary', 'salary_effective_from', 'payment_type')
NOT_HELD = ('title', 'address', 'niCategories', 'numberOfUnitsPerWeek')   # as the spec's format.json_schema.not_held


class PlanRefused(ValueError):
    """The hand-off cannot make a payroll file. The message carries no personal data and no amounts."""


def _day(v):
    try:
        return isinstance(v, str) and bool(DAY.fullmatch(v)) and bool(datetime.date.fromisoformat(v))
    except ValueError:
        return False


def _amount(v):
    return Decimal(v) if isinstance(v, str) and AMOUNT.fullmatch(v) else None


def _obj(v):
    return v if isinstance(v, dict) else {}


def _count(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def read(doc, payroll_calendar_id='', earnings_rate_id=''):
    """(entries, params, control, report) for one export plan. Raises PlanRefused listing every problem."""
    if not isinstance(doc, dict):
        raise PlanRefused('the payroll export hand-off is not a JSON object')
    ex, ctl, fil, emps = _obj(doc.get('export')), _obj(doc.get('control')), _obj(doc.get('file')), doc.get('employees')
    p = [f'{k} must be an object' for k in ('export', 'control', 'file') if not isinstance(doc.get(k), dict)]
    if doc.get('blocked') is not False:
        p.append('the plan is blocked: ' + '; '.join(str(r) for r in doc.get('reasons') or ['no reason given']))
    code = ex.get('company_code')
    if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}', code):
        p.append('export.company_code must be 1 to 40 letters, digits, - or _ (it is part of the file name)')
    start, end = ex.get('period_start'), ex.get('period_end')
    if not (_day(start) and _day(end) and start <= end):
        p.append('export.period_start and period_end must be dates, YYYY-MM-DD, in order')
        start = end = ''
    version, kind = ex.get('version'), ex.get('kind')
    if not _count(version) or version < 1:
        p.append('export.version must be a whole number from 1')
    if kind not in ('full', 'delta', 'rerun'):
        p.append('export.kind must be full, delta or rerun')
    if not SHA.fullmatch(str(ex.get('content_sha256') or '')):
        p.append('export.content_sha256 must be the sha256 the core gave the plan')
    recorded = ex.get('recorded_file_sha256')
    if (kind == 'rerun') != bool(recorded) or (recorded and not SHA.fullmatch(str(recorded))):
        p.append('export.recorded_file_sha256 is the sha256 of the file already recorded: given for a rerun, and only then')
    for k in ('employee_count', 'starters', 'leavers'):
        if not _count(ctl.get(k)):
            p.append(f'control.{k} must be a whole number')
    total, ftotal = _amount(ctl.get('total_base_pay')), _amount(fil.get('total_base_pay'))
    if total is None or ftotal is None:
        p.append('control.total_base_pay and file.total_base_pay must be decimal text with up to 2 decimals')
    if not _count(fil.get('lines')):
        p.append('file.lines must be the whole number of employee records in this file')
    for k in ('next_period', 'removed', 'exceptions'):
        if not isinstance(doc.get(k), list) or not all(isinstance(x, dict) for x in doc[k]):
            p.append(f'{k} must be a list of objects')
    if not isinstance(emps, list) or not all(isinstance(e, dict) for e in emps):
        p.append('employees must be a list of objects')
        emps = []
    if not emps:
        p.append('employees is empty: a period with nothing to send makes no file')
    for name, v in (('payroll calendar id', payroll_calendar_id), ('earnings rate id', earnings_rate_id)):
        if not UUID.fullmatch(str(v)):
            p.append(f"the provider's {name} must be a uuid, as Xero gives it")
    entries, seen, starters, leavers, summed = [], set(), 0, 0, Decimal(0)
    for i, e in enumerate(emps, 1):
        no = e.get('employee_number')
        if not isinstance(no, str) or not no.strip():
            p.append(f'employee {i}: employee_number is missing')
        elif no in seen:
            p.append(f'employee {i}: employee_number repeats an earlier employee')
        seen.add(no)
        if any(not isinstance(e.get(k, ''), str) for k in KEYS):
            p.append(f'employee {i}: every value must be text')
            continue
        if e.get('change') not in ('new', 'changed'):
            p.append(f'employee {i}: change must be new or changed')
        amt = _amount(e.get('annual_salary', ''))
        if e.get('annual_salary', '') != '' and amt is None:
            p.append(f'employee {i}: annual_salary must be decimal text with up to 2 decimals')
        summed += amt or 0
        starters += bool(start) and start <= e.get('start_date', '') <= end
        leavers += bool(start) and start <= e.get('end_date', '') <= end
        entries.append({k: e.get(k, '') for k in KEYS})
    if not p:
        if fil['lines'] != len(entries) or ftotal != summed:
            p.append('file.lines and file.total_base_pay are not the count and total of the employee records given')
        if kind == 'full' and (ctl['employee_count'], ctl['starters'], ctl['leavers'], total) != (len(entries), starters, leavers, summed):
            p.append('a full file must carry the control totals: the employee count, starters, leavers or total base pay '
                     'counted from the employee records differ from control')
    if p:
        raise PlanRefused('payroll export refused, no file made:\n- ' + '\n- '.join(p))
    params = {'company_code': code, 'period_end': end, 'export_version': str(version),
              'payroll_calendar_id': str(payroll_calendar_id), 'earnings_rate_id': str(earnings_rate_id)}
    control = {'source': 'payroll_export', 'ref': f'{code} {end} v{version}', 'lines': fil['lines'],
               'totals': {'annual_salary': format(ftotal, 'f')}}
    report = {
        'export': {'company_code': code, 'period_start': start, 'period_end': end, 'version': version, 'kind': kind,
                   'content_sha256': ex['content_sha256'], 'recorded_file_sha256': recorded or None},
        'control_totals': {'employee_count': ctl['employee_count'], 'starters': ctl['starters'], 'leavers': ctl['leavers'],
                           'total_base_pay': format(total, 'f'), 'currency': ctl.get('currency')},
        'this_file': {'employee_records': fil['lines'], 'total_base_pay': format(ftotal, 'f'),
                      'new': sum(1 for e in emps if e['change'] == 'new'),
                      'changed': sum(1 for e in emps if e['change'] == 'changed')},
        'changes': [{'employee_number': e['employee_number'], 'change': e['change']} for e in emps] if kind != 'full' else [],
        'removed': [{'employee_number': x.get('employee_number')} for x in doc['removed']],
        'next_period': [{k: x.get(k) for k in ('employee_number', 'change', 'effective_date')} for x in doc['next_period']],
        'exceptions': [{k: x.get(k) for k in ('employee_number', 'problem')} for x in doc['exceptions']],
        'provider_requires_not_held': list(NOT_HELD),
    }
    return entries, params, control, report


def report_md(r):
    """The export report as text: totals and worker numbers only, no names, dates of birth or individual pay."""
    ex, c, f = r['export'], r['control_totals'], r['this_file']
    what = {'full': 'full file', 'delta': 'changes since the last file', 'rerun': 'the recorded file again'}[ex['kind']]
    L = [f"# Payroll export {ex['company_code']} {ex['period_start']} to {ex['period_end']}, version {ex['version']} ({what})", '',
         '## Control totals for the period', '',
         f"- Employees: {c['employee_count']}", f"- Starters: {c['starters']}", f"- Leavers: {c['leavers']}",
         f"- Total annual base pay: {c['total_base_pay']} {c['currency'] or ''}".rstrip(), '',
         '## This file', '',
         f"- Employee records: {f['employee_records']} ({f['new']} new, {f['changed']} changed)",
         f"- Total annual base pay in the file: {f['total_base_pay']}",
         f"- Content sha256: {ex['content_sha256']}"]
    if ex['recorded_file_sha256']:
        L.append(f"- Recorded file sha256: {ex['recorded_file_sha256']} (this run must reproduce it)")

    def section(title, rows, fmt, none):
        L.extend(['', f'## {title}', ''])
        L.extend([fmt(x) for x in rows] or [none])
    if ex['kind'] != 'full':
        section('Changed since the last file', r['changes'], lambda x: f"- {x['employee_number']}: {x['change']}", 'Nothing changed.')
    section('No longer in the period', r['removed'], lambda x: f"- {x['employee_number']}: take out of this period with the provider",
            'Nobody.')
    section('Next period', r['next_period'], lambda x: f"- {x['employee_number']}: {x['change']} from {x['effective_date']}",
            'No change is recorded for after the cut-off.')
    section('Exceptions', r['exceptions'], lambda x: f"- {x['employee_number']}: {x['problem']}", 'None.')
    L += ['', '## The provider needs, and the HR record does not hold', '',
          '- ' + ', '.join(r['provider_requires_not_held']) + ': set them in the provider for a new employee.', '']
    return '\n'.join(L)


def load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def _flag(argv, name):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1] if i + 1 < len(argv) else ''
        del argv[i:i + 2]
        return v
    return ''


def main(argv):
    argv = list(argv)
    cal, rate = _flag(argv, '--payroll-calendar-id'), _flag(argv, '--earnings-rate-id')
    if len(argv) != 2:
        sys.exit('python3 -m ie payroll-export <plan.json> <folder outside any git checkout> '
                 '--payroll-calendar-id ID --earnings-rate-id ID')
    src, out = argv
    try:
        delta.state_file(out, 'x')
    except delta.DeltaError:
        sys.exit('payroll-export: the output folder is inside a git checkout; it will hold pay and dates of birth, keep it outside')
    try:
        entries, params, control, report = read(load(src), cal, rate)
    except PlanRefused as e:
        print(f'payroll-export: {e}', file=sys.stderr)
        return 3
    os.makedirs(out, exist_ok=True)
    w = lambda name, text: open(os.path.join(out, name), 'w', encoding='utf-8').write(text)
    w('entries.json', json.dumps(entries, indent=2, ensure_ascii=False))
    w('params.yaml', yaml.safe_dump(params, sort_keys=False, allow_unicode=True))
    w('control.json', json.dumps(control, indent=2))
    w('report.json', json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    w('report.md', report_md(report))
    print(f"payroll-export: {control['ref']}: {len(entries)} employee records written to {out}", file=sys.stderr)
    return 0


def verify(argv):
    """Print {"file_sha256", "file_bytes", "content_sha256"} for payroll_export_lock. A rerun must reproduce the
    recorded file byte for byte: a different sha256 is refused (exit 3)."""
    if len(argv) != 2:
        sys.exit('python3 -m ie payroll-export-verify <plan.json> <file>')
    ex = _obj(_obj(load(argv[0])).get('export'))
    data = open(argv[1], 'rb').read()
    sha = hashlib.sha256(data).hexdigest()
    if ex.get('recorded_file_sha256') and ex['recorded_file_sha256'] != sha:
        print('payroll-export-verify: this file is not the one the export record holds (sha256 differs); the recorded '
              'file stands, do not send this one', file=sys.stderr)
        return 3
    print(json.dumps({'file_sha256': sha, 'file_bytes': len(data), 'content_sha256': ex.get('content_sha256')}))
    return 0
