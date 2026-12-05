// INT-032: a run moves one company. Each run names exactly one source company (a Workday company id, the run
// parameter `company`) and one target company (Business Central's BC_COMPANY_NAME), with its own ledger map and its
// own staging run ids, so companies are migrated, checked and signed off separately and never mixed.
//
// Settings (MIGRATE_SETTINGS, a secret) may hold several companies under MIGRATE_COMPANIES:
//   { "MIGRATE_COMPANIES": { "usa": { "company": "<Workday company id>", "BC_COMPANY_NAME": "<target company>",
//                                     "ledger_map_file": "ledger_map.usa.json", "params": { ... } } } }
// and every run that touches company data then names one with --company usa. Without MIGRATE_COMPANIES the single
// company in MIGRATE_PARAMS.company and BC_COMPANY_NAME is the one, under the key given by --company (default
// "default"). Either way a run refuses to start unless it resolves to exactly one of each.
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const KEY = /^[a-z0-9][a-z0-9_]{0,30}$/;   // no "-": the run id is "<key>-...", so one key never prefixes another
const ONE_ID = /^[A-Za-z0-9_.:-]{1,80}$/;     // one Workday id: no list, no spaces, nothing WQL could read as two
const MAP_FILE = /^ledger_map(\.[a-z0-9_-]{1,30})?\.json$/;
// Commands that read or write a company's records. check, inspect, discover, name-hash and approvals (tenant-wide
// process definitions) do not.
export const COMPANY_COMMANDS = new Set(['setup', 'stage', 'sync', 'open-items', 'masters', 'history', 'verify', 'reconcile']);

const refuse = (message) => Object.assign(new Error(message), { code: 'one_company_per_run' });
const parse = v => (typeof v === 'string' ? JSON.parse(v) : v || {});

export function resolveCompany(env, args = {}, { target = 'business_central', configDir = fileURLToPath(new URL('../config/', import.meta.url)) } = {}) {
  const many = parse(env.MIGRATE_COMPANIES);
  if (args.company === true) throw refuse('--company needs a company key');   // a bare flag, or one eaten by the next flag
  const asked = args.company === undefined ? undefined : String(args.company);
  let key, entry;
  if (Object.keys(many).length) {
    // The keys are not listed: a public log must not show which companies the settings hold.
    if (!asked) throw refuse('name one company with --company <key from MIGRATE_COMPANIES>');
    if (!Object.hasOwn(many, asked)) throw refuse(`no company "${asked.slice(0, 31)}" in the settings`);
    key = asked; entry = many[asked] || {};
  } else {
    key = asked || 'default';
    entry = { company: parse(env.MIGRATE_PARAMS).company, BC_COMPANY_NAME: env.BC_COMPANY_NAME };
  }
  if (!KEY.test(key)) throw refuse('a company key is lower-case letters, digits and _');
  const source = entry.company ?? entry.params?.company;
  if (typeof source !== 'string' || !ONE_ID.test(source)) throw refuse('the run needs exactly one source company: one Workday company id');
  const targetCompany = target === 'business_central' ? entry.BC_COMPANY_NAME : 'n/a';
  if (typeof targetCompany !== 'string' || !targetCompany.trim()) throw refuse('the run needs exactly one target company (BC_COMPANY_NAME)');
  let ledgerMapFile;
  if (entry.ledger_map_file !== undefined) {
    if (!MAP_FILE.test(String(entry.ledger_map_file))) throw refuse('ledger_map_file is a file in migrate/config named ledger_map.<name>.json');
    if (!existsSync(`${configDir}/${entry.ledger_map_file}`)) throw refuse(`ledger map ${entry.ledger_map_file} is not in migrate/config`);
    ledgerMapFile = entry.ledger_map_file;
  }
  return { key, params: { ...(entry.params || {}), company: source }, targetCompany, ledgerMapFile };
}

// Staging run ids carry the company key, so two companies' runs land in separate folders with separate manifests.
export function companyRunId(key, env = process.env, today = new Date()) {
  return `${key}-${env.GITHUB_RUN_ID ? `gh-${env.GITHUB_RUN_ID}` : `run-${today.toISOString().slice(0, 10)}`}`;
}
