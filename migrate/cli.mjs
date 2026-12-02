#!/usr/bin/env node
// Workday -> Business Central pipeline CLI. Same library as the Vercel function; no time limit here.
//   node migrate/cli.mjs check
//   node migrate/cli.mjs discover --search journal,ledger [--fields <dataSourceId>,<dataSourceId>]
//   node migrate/cli.mjs setup [--apply]      (chart of accounts, dimensions, accounting periods)
//   node migrate/cli.mjs sync [--apply]       (the whole repeatable run: setup, masters, recent closed months, open invoices)
//   node migrate/cli.mjs masters [--entities a,b] [--apply]
//   node migrate/cli.mjs history --from 2020-01 --to 2020-01 [--apply] [--detail]
//   node migrate/cli.mjs reconcile --from 2020-01 --to 2020-12 [--detail]
//   node migrate/cli.mjs request migrate/requests/0001.json     (a committed request file)
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { setup } from './src/setup.js';
import { loadConfig as readConfig, clients, check, inspect, discover, masters, history, reconcile, sync } from './src/run.js';
import { openItems } from './src/openitems.js';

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
  if (env.MIGRATE_SETTINGS) env = { ...JSON.parse(env.MIGRATE_SETTINGS), ...env };
  const write = args.apply === true || args.apply === 'true';
  // Tenant-specific run parameters (company id, status ids) stay out of the repo: MIGRATE_PARAMS is a JSON object.
  const runParams = typeof env.MIGRATE_PARAMS === 'string' ? JSON.parse(env.MIGRATE_PARAMS) : env.MIGRATE_PARAMS || {};
  const loadConfig = () => { const cfg = readConfig(); cfg.params = { ...(cfg.params || {}), ...runParams }; return cfg; };
  const c = clients(env, { write });
  switch (command) {
    case 'check': return check(c);
    case 'inspect': return inspect(c, { samples: !!args.samples });
    case 'discover': return discover(c, { search: args.search, fields: args.fields });
    case 'setup': return setup(c, loadConfig(), { apply: write });
    case 'sync': return sync(c, loadConfig(), { apply: write });
    case 'open-items': return openItems(c, loadConfig(), { apply: write });
    case 'masters': return masters(c, loadConfig(), { entities: args.entities ? String(args.entities).split(',') : undefined, apply: write });
    case 'history': return history(c, loadConfig(), { from: args.from, to: args.to, apply: write, detail: !!args.detail });
    case 'reconcile': return reconcile(c, loadConfig(), { from: args.from, to: args.to, detail: !!args.detail });
    default: throw new Error(`unknown command "${command}"`);
  }
}

// Reports of counts, statuses and codes are safe to print. inspect, discover and anything run with detail or
// samples carry tenant records (names, field lists, amounts): when MIGRATE_SEAL_DIR is set (it is in GitHub
// Actions, whose logs are public) they go to a file there for sealing, and only the status is printed.
export function emit(command, args, r, env = process.env) {
  const tenantData = ['inspect', 'discover'].includes(command) || args.detail || args.samples;
  if (!tenantData || !env.MIGRATE_SEAL_DIR) return r;
  mkdirSync(env.MIGRATE_SEAL_DIR, { recursive: true });
  writeFileSync(`${env.MIGRATE_SEAL_DIR}/result.json`, JSON.stringify(r, null, 2));
  return { status: r.status, sealed: true };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  let { command, args } = parse(process.argv.slice(2));
  if (command === 'request') { const req = JSON.parse(readFileSync(args._, 'utf8')); command = req.command; args = req.args || {}; }
  run(command, args).then(r => { console.log(JSON.stringify(emit(command, args, r), null, 2)); if (r.status && !['ok', 'pass', 'posted', 'already_posted', 'would_post', 'empty'].includes(r.status)) process.exitCode = 2; })
    .catch(e => { console.error(`failed: ${e.message}`); process.exitCode = 1; });
}
