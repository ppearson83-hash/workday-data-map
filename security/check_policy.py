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
KB_BPS = [  # every file that names a business process the KB expects a system to run
    ('hr', 'kb/snapshot/hr/data/business_processes_hr.csv'),
    ('hr', 'kb/snapshot/hr/data/bp_steps_hr.csv'),
    ('psa', 'kb/snapshot/psa/business_processes/business_processes.csv'),
    ('psa', 'kb/snapshot/psa/security/bp_security.csv'),
    ('finance', 'kb/snapshot/finance/business_processes/business_processes.csv'),
    ('finance', 'kb/snapshot/finance/security/bp_security.csv'),
]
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
        if (r.get('family') or HUMAN_ONLY_NAME.search(key)) and tier != 'human_only':
            errs.append(f'{where} {key}: in a human_only family ({r.get("family") or "by name"}) but tier is {tier}')
        if tier == 'rule_completed':
            if r.get('rule_id') not in rules:
                errs.append(f'{where} {key}: rule_completed needs a rule_id from rules.csv (has "{r.get("rule_id")}")')
        elif r.get('rule_id'):
            errs.append(f'{where} {key}: only rule_completed rows name a rule')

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
    for cid in sorted(seen - expected):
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
