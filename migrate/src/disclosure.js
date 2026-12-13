// INT-025 with INT-014: the disclosure record and staff sheet for the recipient of the people scope. The record has
// the integration engine's shape (engine/ie/disclosure.py record()), and the two pages are rendered exactly as the
// engine renders them; engine/tests/test_migrate_disclosure.py renders the committed record with the engine's own
// code and fails if the pages differ. Every personal field is an allow-listed field of the scope, nothing else.
import { scopeHash } from './peoplescope.js';

const CLASS_PLAIN = {
  public: 'Name and basic details', internal: 'Work admin details', employment: 'Job and employment details',
  contact: 'Contact details', compensation: 'Pay and pension details', bank: 'Bank details',
  gov_id: 'Government ID numbers', statutory: 'Legal and statutory details',
  special_category: 'Sensitive personal details', null: 'Unclassified',
};
const SPECIAL = new Set(['special_category']);
const NOT_RECORDED = 'Not recorded yet: agree it in the data processing terms with the recipient';
const esc = v => String(v ?? '').replaceAll('|', '/').replaceAll('\n', ' ');

// Fails, naming what is missing, rather than publish a field without a plain label or a class.
export function record(scope, register) {
  const d = scope.disclosure || {};
  const personal = [], problems = [];
  for (const [entity, allow] of Object.entries(scope.entities || {})) {
    for (const [field, column] of Object.entries(allow.fields || {})) {
      const label = d.labels?.[field];
      if (!label) problems.push(`people scope disclosure: no plain label for ${entity}.${field}`);
      const cls = register.get(column) ?? null;
      personal.push({ record: entity, field_id: field, name: field, label: label || field, class: cls,
        special_category: SPECIAL.has(cls), required: 'M', send_reason: null });
    }
  }
  if (problems.length) throw Object.assign(new Error(problems.join('\n')), { code: 'disclosure_problem' });
  const blank = (scope.not_moved || []).map(x => ({ record: '-', field_id: '-', name: 'Never moves', label: x, required: '-', why: 'excluded by the people scope' }));
  return { spec_id: `people-scope-${scope.target || 'business_central'}`, recipient: scope.recipient, purpose: scope.purpose,
    purpose_plain: d.purpose_plain || scope.purpose, frequency: d.frequency ?? null, delivery: d.delivery ?? null,
    retention: d.retention || null, personal_fields: personal, blank_fields: blank, map_version: scopeHash(scope) };
}

// Line for line the engine's disclosure_md and staff_md.
export function disclosureMd(rec) {
  const out = [`# Disclosure record: ${rec.recipient}`, '', '| | |', '|---|---|',
    `| Recipient | ${esc(rec.recipient)} |`, `| Purpose | ${esc(rec.purpose)} |`,
    `| Frequency | ${esc(rec.frequency || 'not stated')} |`, `| Delivery | ${esc(rec.delivery || 'not stated')} |`,
    `| Retention at the recipient | ${esc(rec.retention || '⚠ ' + NOT_RECORDED)} |`, `| Map version | \`${rec.map_version}\` |`, '',
    `## Personal fields sent (${rec.personal_fields.length})`, '',
    '| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |',
    '|---|---|---|---|---|---|'];
  for (const f of rec.personal_fields)
    out.push(`| ${esc(f.name)} | ${esc(f.label)} | ${f.class || 'unclassified'} | ${f.special_category ? 'yes' : 'no'} | ${f.required} | ${esc(f.send_reason)} |`);
  out.push('', `## Fields left blank (${rec.blank_fields.length})`, '');
  out.push(...(rec.blank_fields.length ? rec.blank_fields.map(f => `- ${f.name} (${f.label}): ${f.why}`) : ['- None']));
  out.push('', 'Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.', '');
  return out.join('\n');
}

export function staffMd(rec) {
  const groups = new Map();
  for (const f of rec.personal_fields) { const k = f.class ?? null; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(f.label); }
  const known = Object.keys(CLASS_PLAIN).map(k => (k === 'null' ? null : k));
  const order = [...known.filter(c => groups.has(c)), ...[...groups.keys()].filter(c => !known.includes(c))];
  const out = [`# What we share with ${rec.recipient}`, '', `**Why:** ${rec.purpose_plain}`, '',
    `**How often:** ${rec.frequency || 'not stated'}.`, '',
    `**How long they keep it:** ${rec.retention || 'still being agreed with them; ask HR'}.`, '', '## What we send about you', ''];
  for (const c of order) {
    const flag = SPECIAL.has(c) ? ' (sensitive: handled with extra care)' : '';
    out.push(`- **${CLASS_PLAIN[c] ?? String(c)}${flag}:** ${[...new Set(groups.get(c))].join(', ')}`);
  }
  out.push('', '## What we do not send', '', 'They have a place for these, but we leave them empty:', '');
  const sent = new Set(rec.personal_fields.map(f => f.label));
  const notSent = [...new Set(rec.blank_fields.map(f => f.label).filter(l => !sent.has(l)))];
  out.push(...(notSent.length ? notSent.map(l => `- ${l}`) : ['- Nothing: every field they accept is needed.']));
  out.push('', '## If something is wrong', '',
    'The details come from your HR record. Check and correct them in the HR self-service app under your '
    + 'personal information. If you cannot change something yourself, ask HR; the next file sends the corrected value.', '');
  return out.join('\n');
}

// Python's json.dumps(indent=2, ensure_ascii=False) + '\n' for this record's plain values.
export const recordJson = rec => JSON.stringify(rec, null, 2) + '\n';
