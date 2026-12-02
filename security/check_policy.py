"""Check the SEC-002 autonomy policy data (security/autonomy/).

Fails (exit 1) when:
- a business process in any KB snapshot (HR, PSA, Finance) has no row, or a row names no known process;
- a row has a tier other than draft_only, rule_completed or human_only, or the same command twice;
- a row falls in a human_only family (pay, employment, bank details, payments, journals, invoices, revenue,
  role assignment, identity records) but is not human_only;
- a rule_completed row (command or Workday write operation) has no rule, or its rule lacks a version, threshold,
  amount limit, accountable role, exception route or review sample rate;
- the sign-off has no name or date.

Run: python security/check_policy.py   (also run by security/tests via pytest in CI)
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUT = ROOT / 'security' / 'autonomy'
TIERS = {'draft_only', 'rule_completed', 'human_only'}
JOB_KB = 'job'  # scheduled jobs a service account runs (SEC-029); not KB business processes
# A job's name is free text, not a KB process id, so it is held to a wider list of words a job may never carry: anything
# touching pay, money, employment, roles or the ledger stays a person's (or an agent draft's) business.
JOB_FORBIDDEN_NAME = re.compile(
    r'pay|wage|salar|bonus|compens|overtime|money|amount|bank|invoice|bill|revenue|journal|ledger|gl$|_gl_|^gl_|post|'
    r'close|period|accounting|hire|terminat|employ|offboard|onboard|contract|role|security|access|permission|grant_|'
    r'legal|government|benefit|refund|settle|tax',
    re.I)
KB_BPS = [  # every file that names a business process the KB expects a system to run
    ('hr', 'kb/snapshot/hr/data/business_processes_hr.csv'),
    ('hr', 'kb/snapshot/hr/data/bp_steps_hr.csv'),
    ('psa', 'kb/snapshot/psa/business_processes/business_processes.csv'),
    ('psa', 'kb/snapshot/psa/security/bp_security.csv'),
    ('finance', 'kb/snapshot/finance/business_processes/business_processes.csv'),
    ('finance', 'kb/snapshot/finance/security/bp_security.csv'),
]
# The check holds the family rules itself, so a row can't leave human_only by clearing its own family column.
# First match on bp_id wins; PINNED adds processes whose name doesn't show what they touch.
FAMILY_RULES = [
    ('employment', r'^(hire|offer|termination|end_contingent_worker_contract|offboarding|contract_contingent_worker|new_hire_provisioning|change_job|add_additional_job|end_additional_job|place_worker_on_leave|return_from_leave|mass_operation_management)$'),
    ('identity_records', r'^(change_legal_name|edit_government_ids|change_personal_information)$'),
    ('pay', r'compensation|one_time_payment|pay_group|payroll|on_demand_payment|payment_election|benefit|open_enrollment'),
    ('bank_details', r'^(supplier_event|supplier_change_event|supplier_request_event|customer_event|customer_request_event|bank_account_event)$'),
    ('payments', r'intercompany_receipt|payment|settlement|bank_|print_checks|refund|netting|deposit|cash_sale|receivable_repayment|stop_void'),
    ('journals', r'journal|ledger|period_close|consolidation|allocation|accounting|revaluation|cta_run|equity_pickup|noncontrolling|cash_basis|depreciate|^asset_|interest_and_late_fee|bad_debt|write_off|writeoff|prepaid|receipt_accrual|form_1099|tax_declaration|reconciliation|account_certification|average_daily_balance|roll_forward_close|funding_source_reclass|project_transaction_adjustment|ad_hoc_project_transaction'),
    ('customer_invoices', r'customer_invoice|billing|billable|customer_statement|dunning|consolidated_invoice|customer_dispute'),
    ('supplier_invoices', r'supplier_invoice|recurring_supplier_invoice|supplier_accounts_match'),
    ('revenue', r'revenue|percent_complete|deferred_cost|asset_liability_reclass|customer_contract|contract_rate_sheet|^quote_event$|^award_event|award_amendment|award_closeout|award_costing'),
    ('role_assignment', r'assign_roles|security_group'),
]
PINNED = {'hr/onboarding': 'pay'}  # onboarding collects payment (bank) and withholding elections


def expected_family(kb: str, bp_id: str) -> str:
    if f'{kb}/{bp_id}' in PINNED:
        return PINNED[f'{kb}/{bp_id}']
    return next((f for f, rx in FAMILY_RULES if re.search(rx, bp_id)), '')


# Names that put a command in a human_only family whatever its row says (same families as mcp/write_allowlist.js).
HUMAN_ONLY_NAME = re.compile(
    r'hire|terminat|offboarding|compensation|salary|bonus|payroll|pay_group|payment|bank|settlement|refund|'
    r'journal|ledger|invoice|billing|billable|revenue|assign_roles|security_group|government_id|legal_name|benefit',
    re.I)


def read_csv(p: Path) -> list[dict]:
    with p.open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def check() -> list[str]:
    errs: list[str] = []
    policy = json.loads((AUT / 'policy.json').read_text())
    families = set(policy['human_only_families'])
    so = policy.get('sign_off') or {}
    if not so.get('by') or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', so.get('on', '')):
        errs.append('policy.json: sign_off needs a name (by) and a date (on, YYYY-MM-DD)')

    rules = {r['rule_id']: r for r in read_csv(AUT / 'rules.csv')}
    for rid, r in rules.items():
        for k in ('version', 'threshold', 'amount_limit', 'accountable_role', 'exception_route', 'review_sample_rate', 'kill_switch'):
            if not (r.get(k) or '').strip():
                errs.append(f'rules.csv {rid}: missing {k}')
        try:
            if not 0 < float(r['review_sample_rate']) <= 1:
                raise ValueError
        except ValueError:
            errs.append(f'rules.csv {rid}: review_sample_rate must be a fraction in (0, 1]')
        if not re.fullmatch(r'\d+(\.\d+)?', (r.get('amount_limit') or '').strip()):
            errs.append(f'rules.csv {rid}: amount_limit must be a number (0 when no money moves)')

    def check_row(where: str, key: str, r: dict) -> None:
        tier = r.get('tier', '')
        if tier not in TIERS:
            errs.append(f'{where} {key}: tier "{tier}" is not one of {sorted(TIERS)}')
            return
        if r.get('family') and r['family'] not in families:
            errs.append(f'{where} {key}: unknown family "{r["family"]}"')
        fam = expected_family(r['kb'], r['bp_id']) if r.get('bp_id') else ''
        if fam and r.get('family') != fam:
            errs.append(f'{where} {key}: family must be {fam} (the check derives it from the process name)')
        if (fam or r.get('family') or HUMAN_ONLY_NAME.search(key)) and tier != 'human_only':
            errs.append(f'{where} {key}: in a human_only family ({fam or r.get("family") or "by name"}) but tier is {tier}')
        if tier == 'rule_completed':
            rule = rules.get(r.get('rule_id') or '')
            if not rule:
                errs.append(f'{where} {key}: rule_completed needs a rule_id from rules.csv (has "{r.get("rule_id")}")')
            elif key_for_rule(where, key) not in [x.strip() for x in rule['applies_to'].split('|')]:
                errs.append(f'{where} {key}: rule {rule["rule_id"]} does not apply to it (rules.csv applies_to)')
        elif r.get('rule_id'):
            errs.append(f'{where} {key}: only rule_completed rows name a rule')

    def key_for_rule(where: str, key: str) -> str:
        return key if where == 'commands.csv' else f'workday:{key}'

    rows = read_csv(AUT / 'commands.csv')
    seen: set[str] = set()
    for r in rows:
        cid = r['command_id']
        if cid in seen:
            errs.append(f'commands.csv {cid}: listed twice')
        seen.add(cid)
        if cid != f'{r["kb"]}/{r["bp_id"]}':
            errs.append(f'commands.csv {cid}: command_id must be kb/bp_id')
        check_row('commands.csv', cid, r)
    expected = set()
    for kb, rel in KB_BPS:
        for r in read_csv(ROOT / rel):
            expected.add(f'{kb}/{r["bp_id"]}')
    for cid in sorted(expected - seen):
        errs.append(f'commands.csv: {cid} has no tier (add a row)')
    # A scheduled job (kb "job") is not a business process: it runs only under a rule, as a service account (SEC-029).
    jobs = {r['command_id']: r for r in rows if r['kb'] == JOB_KB}
    with (AUT / 'ceilings.csv').open(newline='', encoding='utf-8') as f:
        ceilings = {c['command_id']: c for c in csv.DictReader(f)}
    for cid, r in sorted(jobs.items()):
        if r['tier'] != 'rule_completed':
            errs.append(f'commands.csv {cid}: a scheduled job must be rule_completed under a named rule (has {r["tier"]})')
        if JOB_FORBIDDEN_NAME.search(r['bp_id']) or HUMAN_ONLY_NAME.search(r['bp_id']) or any(re.search(rx, r['bp_id']) for _, rx in FAMILY_RULES):
            errs.append(f'commands.csv {cid}: a scheduled job may not touch pay, money, employment, roles or the ledger (by name)')
        if not (ceilings.get(cid, {}).get('max_rows') or '').strip():
            errs.append(f'commands.csv {cid}: a scheduled job needs a max_rows ceiling in ceilings.csv')
    for cid in sorted(seen - expected - set(jobs)):
        errs.append(f'commands.csv: {cid} is not a business process in the KB snapshots')

    ops = read_csv(AUT / 'workday_write_ops.csv')
    seen_ops: set[str] = set()
    for r in ops:
        if r['operation'] in seen_ops:
            errs.append(f'workday_write_ops.csv {r["operation"]}: listed twice')
        seen_ops.add(r['operation'])
        if r['tier'] == 'human_only':
            errs.append(f'workday_write_ops.csv {r["operation"]}: human_only operations are never sent by the live tools; remove the row')
        check_row('workday_write_ops.csv', r['operation'], r)
    return errs


def main() -> int:
    errs = check()
    for e in errs:
        print('ERROR', e)
    if errs:
        return 1
    rows = read_csv(AUT / 'commands.csv')
    counts: dict[str, int] = {}
    for r in rows:
        counts[r['tier']] = counts.get(r['tier'], 0) + 1
    print(f'autonomy policy OK: {len(rows)} commands', ', '.join(f'{k} {v}' for k, v in sorted(counts.items())))
    return 0


if __name__ == '__main__':
    sys.exit(main())
