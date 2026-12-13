#!/usr/bin/env node
// Workday -> Business Central pipeline CLI. Same library as the Vercel function; no time limit here.
//   node migrate/cli.mjs check
//   node migrate/cli.mjs discover --search journal,ledger [--fields <dataSourceId>,<dataSourceId>]
//   node migrate/cli.mjs setup [--apply]      (chart of accounts, dimensions, accounting periods)
//   node migrate/cli.mjs stage --entity account --run-id <id>   (INT-023: extract once into the private staging store)
//   node migrate/cli.mjs setup --from-run <staging run> [--apply]   (the chart of accounts from that staged copy)
//   node migrate/cli.mjs sync [--apply]       (the whole repeatable run: setup, masters, recent closed months, open invoices)
//   node migrate/cli.mjs masters [--entities a,b] [--apply]
//   node migrate/cli.mjs history --from 2020-01 --to 2020-01 [--apply] [--detail]
//   node migrate/cli.mjs reconcile --from 2020-01 --to 2020-12 [--detail]
//   node migrate/cli.mjs verify [--entities employee] [--person <name hash>]   (read only: field by field, source against target)
//   node migrate/cli.mjs name-hash --name "Given Family"                     (local only; prints the hash a verify request takes)
//   node migrate/cli.mjs approvals [--via direct] [--target business_central]   (plan only: approval workflows and a cannot-map report)
//   node migrate/cli.mjs inspect --target salesforce            (read only: counts and the custom fields the org still needs)
//   node migrate/cli.mjs masters --target salesforce [--entities employee,customer] [--apply]   (INT-038, through staging)
//   node migrate/cli.mjs inspect --target scim                  (read only: user counts and whether the app takes PATCH)
//   node migrate/cli.mjs masters --target scim [--apply]        (INT-041: workers to SCIM 2.0 Users, through staging)
//   node migrate/cli.mjs inspect --target servicenow            (read only: user counts on the instance)
//   node migrate/cli.mjs masters --target servicenow [--apply]  (INT-040: workers to ServiceNow users, through staging)
//   node migrate/cli.mjs inspect --target hubspot               (read only: counts and the properties still to set up)
//   node migrate/cli.mjs masters --target hubspot [--apply]     (INT-039: customers to Companies, workers to Contacts)
//   node migrate/cli.mjs request migrate/requests/0001.json     (a committed request file)
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { setup } from './src/setup.js';
import { loadConfig as readConfig, clients, check, inspect, discover, masters, history, reconcile, sync, buildRun, stageEntity, readRun, SHARED_ENTITIES } from './src/run.js';
import { STAGED_TABLES, READERS } from './src/stage.js';
import { openItems } from './src/openitems.js';
import { verify, nameHash } from './src/verify.js';
import { approvals } from './src/approvals.js';
import { inflightExtract } from './src/inflight.js';
import { runner } from './src/tbsignoff.js';
import { COMPANY_COMMANDS, resolveCompany, companyRunId } from './src/company.js';
import { WorkdayClient, workdayConfig } from './src/workday.js';
import { SalesforceClient, sfConfig, salesforce, salesforceConfig, loadSalesforcePack } from './src/targets/salesforce.js';
import { ScimClient, scimConfig, scim, scimRunConfig, loadScimPack } from './src/targets/scim.js';
import { ServiceNowClient, snConfig, servicenow, servicenowRunConfig, loadServiceNowPack } from './src/targets/servicenow.js';
import { HubSpotClient, hubspotConfig, hubspot, hubspotRunConfig, loadHubSpotPack } from './src/targets/hubspot.js';

function parse(argv) {
  const [command, ...rest] = argv; const args = {};
  for (let i = 0; i < rest.length; i++) {
    if (!rest[i].startsWith('--')) { args._ = rest[i]; continue; }
    const k = rest[i].slice(2); const next = rest[i + 1];
    if (next === undefined || next.startsWith('--')) args[k] = true; else { args[k] = next; i++; }
  }
  return { command, args };
}

export async function run(command, args, env = process.env) {
  // MIGRATE_SETTINGS is optional JSON of the tenant settings (a secret in GitHub Actions); explicit environment variables win.
  // An unset GitHub secret arrives as '', which must not hide a value kept in MIGRATE_SETTINGS.
  if (env.MIGRATE_SETTINGS) env = { ...JSON.parse(env.MIGRATE_SETTINGS), ...Object.fromEntries(Object.entries(env).filter(([, v]) => v !== '')) };
  // MIGRATION RULE MIG-02 (migrate/PLAYBOOK.md)
  const write = args.apply === true || args.apply === 'true';
  // Tenant-specific run parameters (company id, status ids) stay out of the repo: MIGRATE_PARAMS is a JSON object.
  const runParams = typeof env.MIGRATE_PARAMS === 'string' ? JSON.parse(env.MIGRATE_PARAMS) : env.MIGRATE_PARAMS || {};
  if (args.target === 'salesforce' && !['inspect', 'masters', 'approvals'].includes(command)) { const err = new Error(`${command} has no Salesforce target`); err.code = 'target_command_unsupported'; throw err; }
  // INT-032: a run that reads or writes a company's records names exactly one source and one target company, with
  // that company's ledger map, and its staging run ids carry the company key.
  const co = COMPANY_COMMANDS.has(command) ? resolveCompany(env, args, { target: args.target === 'salesforce' ? 'salesforce' : 'business_central' }) : null;
  if (co && co.targetCompany !== 'n/a') env = { ...env, BC_COMPANY_NAME: co.targetCompany };
  const runId = co ? companyRunId(co.key, env) : (env.GITHUB_RUN_ID ? `gh-${env.GITHUB_RUN_ID}` : undefined);
  const loadConfig = () => {
    const cfg = readConfig(undefined, { ledgerMapFile: co?.ledgerMapFile });
    cfg.params = { ...(cfg.params || {}), ...runParams, ...(co?.params || {}) };
    if (co) cfg.company = co.key;
    return cfg;
  };
  // name-hash is for a person's own machine: a request file is public, so a name must never arrive that way.
  if (command === 'name-hash') {
    if (env.GITHUB_ACTIONS || env.MIGRATE_SEAL_DIR || typeof args.name !== 'string' || !args.name.trim()) { const err = new Error('name-hash runs locally with --name "Given Family"'); err.code = 'name_hash_is_local_only'; throw err; }
    return { status: 'ok', keyed: !!env.MIGRATE_NAME_KEY, person: nameHash(args.name, env.MIGRATE_NAME_KEY) };
  }
  // Approvals only plans: creating workflows in a target is a separate step that needs a named go-ahead.
  if (command === 'approvals' && write) { const err = new Error('approvals writes a plan only'); err.code = 'approvals_plan_only'; throw err; }
  // INT-038: a prebuilt connector. It needs no Business Central settings, and runs through staging only.
  if (args.target === 'salesforce' && command !== 'approvals') {
    const pack = loadSalesforcePack();
    const target = salesforce(new SalesforceClient(sfConfig(env, pack), { readOnly: !write }), pack);
    if (command === 'inspect') { await target.open(); return target.inspect(); }
    const { cfg, entities } = salesforceConfig(loadConfig(), pack, args.entities ? String(args.entities).split(',') : undefined);
    return masters({ bc: null, wd: new WorkdayClient(workdayConfig(env)) }, cfg, { entities, apply: write, via: 'staging', target, runId });
  }
  // INT-041: the generic SCIM 2.0 connector, the same way.
  if (args.target === 'scim' && command !== 'approvals') {
    if (!['inspect', 'masters'].includes(command)) { const err = new Error(`${command} has no SCIM target`); err.code = 'target_command_unsupported'; throw err; }
    const pack = loadScimPack();
    const target = scim(new ScimClient(scimConfig(env, pack), { readOnly: !write }), pack);
    if (command === 'inspect') { await target.open(); return target.inspect(); }
    const { cfg, entities } = scimRunConfig(loadConfig(), pack, args.entities ? String(args.entities).split(',') : undefined);
    return masters({ bc: null, wd: new WorkdayClient(workdayConfig(env)) }, cfg, { entities, apply: write, via: 'staging', target, runId: env.GITHUB_RUN_ID ? `gh-${env.GITHUB_RUN_ID}` : undefined });
  }
  // INT-040: the ServiceNow connector, the same way.
  if (args.target === 'servicenow' && command !== 'approvals') {
    if (!['inspect', 'masters'].includes(command)) { const err = new Error(`${command} has no ServiceNow target`); err.code = 'target_command_unsupported'; throw err; }
    const pack = loadServiceNowPack();
    const target = servicenow(new ServiceNowClient(snConfig(env, pack), { readOnly: !write }), pack);
    if (command === 'inspect') { await target.open(); return target.inspect(); }
    const { cfg, entities } = servicenowRunConfig(loadConfig(), pack, args.entities ? String(args.entities).split(',') : undefined);
    return masters({ bc: null, wd: new WorkdayClient(workdayConfig(env)) }, cfg, { entities, apply: write, via: 'staging', target, runId: env.GITHUB_RUN_ID ? `gh-${env.GITHUB_RUN_ID}` : undefined });
  }
  // INT-039: the HubSpot connector, the same way.
  if (args.target === 'hubspot' && command !== 'approvals') {
    if (!['inspect', 'masters'].includes(command)) { const err = new Error(`${command} has no HubSpot target`); err.code = 'target_command_unsupported'; throw err; }
    const pack = loadHubSpotPack();
    const target = hubspot(new HubSpotClient(hubspotConfig(env, pack), { readOnly: !write }), pack);
    if (command === 'inspect') { await target.open(); return target.inspect(); }
    const { cfg, entities } = hubspotRunConfig(loadConfig(), pack, args.entities ? String(args.entities).split(',') : undefined);
    return masters({ bc: null, wd: new WorkdayClient(workdayConfig(env)) }, cfg, { entities, apply: write, via: 'staging', target, runId: env.GITHUB_RUN_ID ? `gh-${env.GITHUB_RUN_ID}` : undefined });
  }
  // INT-024: who runs the load. Recorded with the reconciliation; their own trial balance sign-offs do not count.
  // A real ledger load needs a runner Actions vouches for (tbsignoff.js runner): a typed name is not enough.
  const runBy = runner(env);
  if (write && ['history', 'sync'].includes(command) && !runBy.verified) { const err = new Error('a real ledger load runs only in Actions, where the runner is known'); err.code = 'run_by_unknown'; throw err; }
  const c = clients(env, { write: write && command !== 'verify' && command !== 'approvals' });
  switch (command) {
    case 'check': return check(c);
    case 'inspect': return inspect(c, { samples: !!args.samples });
    case 'discover': return discover(c, { search: args.search, fields: args.fields });
    case 'setup': return setup(c, loadConfig(), { apply: write, staged: args['from-run'] ? stagedAccounts(String(args['from-run']), readRun, co.key) : undefined });
    case 'stage': {
      if (args['run-id'] === true) { const err = new Error('--run-id needs a value'); err.code = 'run_id_required'; throw err; }
      return stageEntity(c, loadConfig(), { entity: String(args.entity || ''), runId: args['run-id'] ? `${co.key}-${args['run-id']}` : '' });
    }
    case 'cutover-extract': return inflightExtract(c, loadConfig(), { runId: String(args['run-id'] || '') });
    case 'sync': return sync(c, loadConfig(), { apply: write, runBy });
    case 'open-items': return openItems(c, loadConfig(), { apply: write, via: args.via, runId });
    case 'masters': return masters(c, loadConfig(), { entities: args.entities ? String(args.entities).split(',') : undefined, apply: write, via: args.via, runId });
    case 'history': return history(c, loadConfig(), { from: args.from, to: args.to, apply: write, detail: !!args.detail, via: args.via, runId, runBy });
    case 'verify': return verify(c, loadConfig(), { entities: args.entities ? String(args.entities).split(',') : undefined, person: args.person, via: args.via, nameKey: env.MIGRATE_NAME_KEY });
    case 'approvals': return approvals(c, loadConfig(), { via: args.via, target: args.target, apply: write, runId, stage: (staged, opt) => buildRun(staged, opt) });
    case 'reconcile': return reconcile(c, loadConfig(), { from: args.from, to: args.to, detail: !!args.detail, runBy });
    default: throw new Error(`unknown command "${command}"`);
  }
}

// INT-023: the chart of accounts as the Business Central setup reads it from a staged copy.
// INT-032: only a run staged for the same company (its run id starts with the company key).
export function stagedAccounts(dir, read = readRun, companyKey) {
  const run = read(dir, STAGED_TABLES.account), table = SHARED_ENTITIES.account.table;
  if (companyKey !== undefined && !String(run.run_id || '').startsWith(`${companyKey}-`)) {
    const err = new Error('the staged run belongs to another company'); err.code = 'one_company_per_run'; throw err;
  }
  return { rows: READERS.account(run.tables), runId: run.run_id, table, manifestEntry: run.manifest[table] };
}

// GitHub Actions logs are public, so when MIGRATE_SEAL_DIR is set (it is there) the full result goes to a file in
// that folder for sealing and only a scrubbed copy is printed: statuses, codes, dates, flags and the size band of
// each count (SEC-048: an exact row count gives away things like headcount, so 66 prints as "10-99" and only zero
// prints as itself). Names, ids, amounts, field lists and error text never reach the log. The exact counts are in
// the sealed result (tools/fetch_run.sh). Run locally, the result prints in full.
const HIDDEN_KEY = /debit|credit|total|amount|balance|error|fields|name|detail|sample|descriptor|alias|prompts|^id$/i;
const SAFE_TEXT = /^([a-z][a-z0-9_]{0,40}|\d{4}-\d{2}(-\d{2})?)$/;
export function band(n) {
  if (n === 0) return 0;
  const digits = Math.min(String(Math.abs(n)).length, 7), low = 10 ** (digits - 1);
  return digits === 7 ? '1000000+' : `${low}-${low * 10 - 1}`;
}
// A list that is printed item by item would give its length away, so only its distinct values print, in a fixed order.
const distinct = list => [...new Set(list.map(x => JSON.stringify(x)))].sort().map(x => JSON.parse(x));
export function publicCopy(v, top = true) {
  if (Array.isArray(v)) return v.every(x => x && typeof x === 'object') ? { rows: band(v.length) } : distinct(v.map(x => publicCopy(x, false)).filter(x => x !== undefined));
  if (v && typeof v === 'object') {
    const out = {};
    for (const [k, x] of Object.entries(v)) { if (HIDDEN_KEY.test(k)) continue; const y = publicCopy(x, false); if (y !== undefined) out[SAFE_TEXT.test(k) || /^[A-Za-z_]{1,40}$/.test(k) ? k : `key_${Object.keys(out).length + 1}`] = y; }
    return out;
  }
  if (Number.isInteger(v)) return band(v);
  if (typeof v === 'boolean' || v === null) return v;
  if (typeof v === 'string' && SAFE_TEXT.test(v)) return v;
  return top ? {} : undefined;
}
export function emit(r, env = process.env) {
  if (!env.MIGRATE_SEAL_DIR) return r;
  mkdirSync(env.MIGRATE_SEAL_DIR, { recursive: true });
  writeFileSync(`${env.MIGRATE_SEAL_DIR}/result.json`, JSON.stringify(r, null, 2));
  // INT-024: the run's reconciliation as a file of its own, sealed with the result.
  if (r?.reconciliation) writeFileSync(`${env.MIGRATE_SEAL_DIR}/reconciliation.json`, JSON.stringify(r.reconciliation, null, 2));
  // MIGRATION RULE MIG-13 (migrate/PLAYBOOK.md)
  return { ...publicCopy(r), sealed: true };
}
// A failure prints the HTTP status and code only; the message can quote tenant names, hosts or record values.
export function emitError(e, env = process.env) {
  if (!env.MIGRATE_SEAL_DIR) return `failed: ${e.message}`;
  try { mkdirSync(env.MIGRATE_SEAL_DIR, { recursive: true }); writeFileSync(`${env.MIGRATE_SEAL_DIR}/result.json`, JSON.stringify({ status: 'failed', error: String(e.message) }, null, 2)); } catch { /* the public line below still prints */ }
  const safe = x => (typeof x === 'number' || (typeof x === 'string' && /^[A-Za-z0-9_]{1,60}$/.test(x)) ? x : '');
  return `failed: http_status=${safe(e.status)} code=${safe(e.bcCode || e.code)} (message sealed)`;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  let { command, args } = parse(process.argv.slice(2));
  if (command === 'request') { const req = JSON.parse(readFileSync(args._, 'utf8')); command = req.command; args = req.args || {}; }
  run(command, args).then(r => { console.log(JSON.stringify(emit(r), null, 2)); if (r.status && !['ok', 'pass', 'posted', 'already_posted', 'would_post', 'empty'].includes(r.status)) process.exitCode = 2; })
    .catch(e => { console.error(emitError(e)); process.exitCode = 1; });
}
