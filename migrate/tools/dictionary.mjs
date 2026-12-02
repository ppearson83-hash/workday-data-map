// Builds migrate/DATA_DICTIONARY.md: every field the pipeline moves, from the Workday field to the Business
// Central field, with the blueprint (staging) column that holds the same value and the rule applied.
// Which fields exist, their Workday sources and the entity targets come from the config the pipeline runs on.
// The rule text and the Business Central targets for setup, history and open invoices are written by hand in
// config/dictionary.json; a field whose transform steps change fails the check until its rule is reviewed.
//   node migrate/tools/dictionary.mjs           write the file
//   node migrate/tools/dictionary.mjs --check   fail if the committed file is out of date
import { readFileSync, writeFileSync, readdirSync } from 'node:fs';

const root = new URL('../../', import.meta.url);
const read = p => readFileSync(new URL(p, root), 'utf8');
const json = p => JSON.parse(read(p));
const TYPES = 'uuid|text|date|numeric|int|integer|boolean|jsonb|json|char|varchar|timestamptz|timestamp|daterange|bigserial|serial|bigint|smallint|citext|inet|bytea';

// Columns the blueprint schemas define, as folder.table.column. Later files can drop or rename what earlier ones made.
export function stagingColumns(files) {
  files ||= { finance: [read('blueprint/finance/schema.sql')], hr: [read('blueprint/hr/schema.sql')],
    core: readdirSync(new URL('blueprint/core/migrations/', root)).sort().map(f => read(`blueprint/core/migrations/${f}`)) };
  const has = new Set();
  for (const [schema, texts] of Object.entries(files)) for (const raw of texts) {
    const sql = raw.replace(/--[^\n]*/g, ' ');
    const events = [];
    for (const m of sql.matchAll(/\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?(\w+)\s*\(([\s\S]*?)\)\s*;/gi))
      events.push([m.index, () => { for (const c of m[2].matchAll(new RegExp(`(?:^|,)\\s*(\\w+)\\s+(?:${TYPES})\\b`, 'gi'))) has.add(`${schema}.${m[1]}.${c[1]}`); }]);
    for (const m of sql.matchAll(/\balter\s+table\s+(?:if\s+exists\s+)?(\w+)\s+([\s\S]*?);/gi)) events.push([m.index, () => {
      for (const c of m[2].matchAll(/\badd\s+(?:column\s+)?(?:if\s+not\s+exists\s+)?(\w+)\s+\w/gi)) if (!/^(constraint|primary|foreign|unique|check)$/i.test(c[1])) has.add(`${schema}.${m[1]}.${c[1]}`);
      for (const c of m[2].matchAll(/\bdrop\s+column\s+(?:if\s+exists\s+)?(\w+)/gi)) has.delete(`${schema}.${m[1]}.${c[1]}`);
      for (const c of m[2].matchAll(/\brename\s+(?:column\s+)?(\w+)\s+to\s+(\w+)/gi)) if (has.delete(`${schema}.${m[1]}.${c[1]}`)) has.add(`${schema}.${m[1]}.${c[2]}`);
    }]);
    for (const m of sql.matchAll(/\bdrop\s+table\s+(?:if\s+exists\s+)?(\w+)/gi)) events.push([m.index, () => { for (const k of [...has]) if (k.startsWith(`${schema}.${m[1]}.`)) has.delete(k); }]);
    events.sort((a, b) => a[0] - b[0]).forEach(e => e[1]());
  }
  return has;
}

const from = s => { const m = /\bFROM\s+(\w+)/i.exec(s?.query || ''); return m ? m[1] : s?.kind === 'rest' ? `${s.service}/${s.resource} (REST)` : ''; };
const state = s => s?.verified ? 'Source checked' : 'Source not checked';
// The Workday field behind a config field: an alias in the query is turned back into the field it stands for.
function wdField(f, s) {
  const q = s?.query || '';
  const real = n => { const [head, ...rest] = n.split('.'); const m = new RegExp(`([\\w.]+)\\s+AS\\s+${head}\\b`, 'i').exec(q); return m ? [m[1], ...rest].join('.') : n; };
  if (f.src) return real(f.src);
  const named = (f.ops || []).flat().filter(x => typeof x === 'string' && new RegExp(`\\b${x.replace(/[^\w]/g, '')}\\b`).test(q) && /^\w+$/.test(x));
  return named.join(' and ') || '(none)';
}

export function build() {
  const cfg = json('migrate/config/pipeline.json');
  cfg.ledger_map = json('migrate/config/ledger_map.json');
  const dict = json('migrate/config/dictionary.json'), cols = stagingColumns();
  const rows = [], problems = [], seen = new Set();
  const add = (area, s, f, key, target) => {
    seen.add(key);
    const entry = dict.staging[key];
    if (!entry || !entry[1] || !entry[2]) { problems.push(`no dictionary entry (column, meaning, rule) for ${key}`); return; }
    if (!target) { problems.push(`no Business Central target for ${key}`); return; }
    if (entry[0] && !cols.has(entry[0])) problems.push(`blueprint column ${entry[0]} (for ${key}) is not in the blueprint schemas`);
    if ('ops' in f || key in dict.ops_lock) { const now = JSON.stringify(f.ops || []); if (dict.ops_lock[key] !== now) problems.push(`transform steps for ${key} changed: review its rule in config/dictionary.json, then set ops_lock to ${now}`); }
    rows.push([area, from(s), wdField(f, s), entry[0] || '(none yet)', target, entry[2], entry[1], state(s)]);
  };
  const a = cfg.setup.accounts, acct = { number: 'G/L Account: No.', displayName: 'G/L Account: Name', type: 'G/L Account: Account Category, Income/Balance' };
  for (const f of a.fields) add('Chart of accounts', a.source, f, `setup.accounts.${f.dst}`, acct[f.dst]);
  for (const d of cfg.setup.dimensions) { const code = cfg.ledger_map.dimension_map[d.type] || d.code;
    for (const f of d.fields) add(`Dimension: ${d.name}`, d.source, f, `setup.dimension.${d.type || d.code}.${f.dst}`, { code: `Dimension Value: Code (dimension ${code})`, displayName: `Dimension Value: Name (dimension ${code})` }[f.dst]); }
  const h = cfg.history, line = { _line: '(not sent)', account: 'journalLines.accountNumber', postingDate: 'journalLines.postingDate', journalKey: 'journalLines.externalDocumentNumber', documentNumber: 'journalLines.documentNumber', description: 'journalLines.description', amount: 'journalLines.amount' };
  for (const f of h.fields) {
    const dim = f.dst.startsWith('dim:') ? cfg.ledger_map.dimension_map[f.dst.slice(4)] : null;
    const derived = f.dst === 'documentNumber' && h.doc_sequence;
    add('Ledger history', h.source, derived ? { ops: f.ops } : f, `history.${f.dst}`, line[f.dst] || (dim && `journalLines dimensionSetLines (dimension ${dim})`));
  }
  const areas = { employee: 'People', vendor: 'Suppliers', vendor_ledger: 'Suppliers', customer: 'Customers', currency: 'Currencies' };
  for (const e of cfg.entities) for (const f of e.fields) add(areas[e.id] || e.id, e.source, f, `${e.id}.${f.dst}`, `${e.target.resource}.${f.dst}`);
  for (const k of cfg.open_items.kinds) for (const [name, src] of Object.entries(k.fields)) add(k.id === 'payables' ? 'Open supplier invoices' : 'Open customer invoices', k.source, { src }, `open.${name}`, dict.open_targets[name]);
  // Settings the rule text depends on but that are not transform steps.
  const lock = { 'history.grain': h.grain, 'history.doc_sequence': h.doc_sequence };
  for (const e of cfg.entities) { lock[`${e.id}.create_only`] = e.target.create_only || []; lock[`${e.id}.skip_blank`] = e.source.skip_blank || []; }
  for (const k of cfg.open_items.kinds) lock[`open.${k.id}.fields`] = Object.keys(k.fields).sort();
  if (dict.config_lock !== JSON.stringify(lock)) problems.push(`settings the rules depend on changed: review the rules in config/dictionary.json, then set config_lock to ${JSON.stringify(JSON.stringify(lock))}`);
  for (const key of Object.keys(dict.staging)) if (!seen.has(key)) problems.push(`dictionary entry ${key} matches no field in config/pipeline.json`);
  for (const p of dict.planned) { if (!cols.has(p[3])) problems.push(`blueprint column ${p[3]} (planned) is not in the blueprint schemas`); rows.push([p[0], p[1], p[2], p[3], p[4], '(to design)', p[5], 'Planned']); }
  const head = ['Area', 'Workday source', 'Workday field', 'Blueprint column', 'Business Central field', 'Rule', 'Meaning', 'State'];
  const cell = v => String(v).replace(/\|/g, '\\|');
  const md = ['# Data dictionary: Workday to Business Central', '',
    'Generated by `node migrate/tools/dictionary.mjs` from `config/pipeline.json`, `config/ledger_map.json` and `config/dictionary.json`. Do not edit by hand; CI fails when it is out of date.', '',
    '- **Workday source / field:** the WQL data source and field the pipeline reads. "(none)" means the value is made by the pipeline.',
    '- **Blueprint column:** where the same value lives in the shared staging tables (folder.table.column). The pipeline does not write staging yet (INT-029); "(none yet)" means the blueprint has no column for it. Workday ids are held as external references (core.external_ref; using it for journals and lines is an assumption of this design).',
    '- **Business Central field:** an API v2.0 resource and property, or a table and field loaded by configuration package.',
    '- **Rule:** what the code does to the value on the way.',
    `- **Ledger history** is sent at ${h.grain} grain: one Business Central line per journal, date, account and dimension set, not one per Workday line.`,
    '- **State:** Source checked = the Workday query has run against the tenant. Source not checked = configured, never run. Planned = designed, not built; Workday fields still to confirm. Which loads have been reconciled in Business Central is recorded in the run reports, not here.', '',
    `| ${head.join(' | ')} |`, `| ${head.map(() => '---').join(' | ')} |`, ...rows.map(r => `| ${r.map(cell).join(' | ')} |`), ''].join('\n');
  return { md, rows, problems };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const { md, problems } = build();
  if (problems.length) { console.error(problems.join('\n')); process.exit(1); }
  const out = new URL('migrate/DATA_DICTIONARY.md', root);
  if (process.argv.includes('--check')) { if (readFileSync(out, 'utf8') !== md) { console.error('migrate/DATA_DICTIONARY.md is out of date: run node migrate/tools/dictionary.mjs'); process.exit(1); } }
  else writeFileSync(out, md);
}
