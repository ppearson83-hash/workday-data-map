// finance/accounting_journal_event: human_only, family journals (security/autonomy). An agent can draft a manual
// journal against blueprint/finance/schema.sql; an Accountant decides and posts it. Nothing reaches journal or
// journal_line until then.
import { ActError } from '../engine.mjs';

const cents = (x) => Math.round(Number(x || 0) * 100);

export default {
  id: 'finance/accounting_journal_event',
  title: 'Draft a manual journal',
  bp_type: 'accounting_journal_event',
  event_prefix: 'journal',
  writes: ['journal', 'journal_line'],
  // SEC-006: the amount checked against ceilings.csv and the agent's daily ceiling.
  amount: (plan) => Number(plan.reads.total ?? 0),   // NaN is refused by the engine, never read as 0
  input_schema: {
    type: 'object', required: ['company_code', 'accounting_date', 'lines'],
    properties: {
      company_code: { type: 'string' }, accounting_date: { type: 'date' }, memo: { type: 'string' },
      lines: { type: 'array', minItems: 2, items: { type: 'object', required: ['account_code'], properties: {
        account_code: { type: 'string' }, debit: { type: 'number', minimum: 0 }, credit: { type: 'number', minimum: 0 }, memo: { type: 'string' } } } },
    },
  },

  async plan(tx, input) {
    const co = (await tx.query(`select id, code, name, base_currency from company where code = $1`, [input.company_code])).rows[0];
    if (!co) throw new ActError('INPUT_INVALID', `No company ${input.company_code}`);
    const fp = (await tx.query(`select id, year, period, status from fiscal_period where company_id = $1 and $2::date between starts_on and ends_on`,
      [co.id, input.accounting_date])).rows[0];
    if (!fp) throw new ActError('INPUT_INVALID', `No fiscal period for ${input.accounting_date}`);
    if (fp.status !== 'open') throw new ActError('INPUT_INVALID', `Period ${fp.year}-${fp.period} is ${fp.status}`);
    const codes = [...new Set(input.lines.map((l) => l.account_code))];
    const accts = (await tx.query(`select id, code, name, account_type from ledger_account where code = any($1) and (valid_to is null or valid_to >= $2::date) order by code`,
      [codes, input.accounting_date])).rows;
    const byCode = new Map(accts.map((a) => [a.code, a]));
    const missing = codes.filter((c) => !byCode.has(c));
    if (missing.length) throw new ActError('INPUT_INVALID', `No open ledger account ${missing.join(', ')}`);
    let dr = 0, cr = 0;
    input.lines.forEach((l, i) => {
      const d = cents(l.debit), c = cents(l.credit);
      if ((d > 0) === (c > 0)) throw new ActError('INPUT_INVALID', `lines[${i}] needs a debit or a credit, not both or neither`);
      dr += d; cr += c;
    });
    if (dr !== cr) throw new ActError('INPUT_INVALID', `The journal does not balance: debits ${dr / 100}, credits ${cr / 100}`);
    const accountant = (await tx.query(`select person_id from fixture_role_holder where role = 'Accountant' order by person_id limit 1`)).rows[0]?.person_id ?? null;
    return {
      subject_type: 'journal', subject_id: null, effective_date: input.accounting_date,
      summary: `Manual journal for ${co.name} on ${input.accounting_date}, ${(dr / 100).toFixed(2)} ${co.base_currency}${input.memo ? `: ${input.memo}` : ''}`,
      reads: { company_id: co.id, fiscal_period: fp, accounts: accts, total: dr / 100 },
      approver: { role: 'Accountant', person_id: accountant },
      warnings: [],
      changes: [
        { op: 'insert', table: 'journal', as: 'journal', row: { company_id: co.id, fiscal_period_id: fp.id, journal_source: 'manual',
          accounting_date: input.accounting_date, memo: input.memo ?? null } },
        ...input.lines.map((l) => ({ op: 'insert', table: 'journal_line', row: { journal_id: { $ref: 'journal' }, ledger_account_id: byCode.get(l.account_code).id,
          debit: cents(l.debit) / 100, credit: cents(l.credit) / 100, currency: co.base_currency,
          txn_amount: (cents(l.debit) + cents(l.credit)) / 100, base_amount: (cents(l.debit) - cents(l.credit)) / 100 } })),
      ],
    };
  },

  conformance: {
    session: { person: 42, via_agent: 'act-reference-agent' },
    valid: { company_code: 'DEMO-UK', accounting_date: '2026-11-30', memo: 'Accrue November travel',
      lines: [{ account_code: '6100', debit: 120 }, { account_code: '2100', credit: 120 }] },
    variant: { company_code: 'DEMO-UK', accounting_date: '2026-11-30', memo: 'Accrue November taxis',
      lines: [{ account_code: '6100', debit: 80 }, { account_code: '2100', credit: 80 }] },
    // The account is renamed between the preview and the submit, so the preview no longer shows what would post.
    async perturb(db) { await db.query(`update ledger_account set name = 'Travel and subsistence' where code = '6100'`); },
  },
};
