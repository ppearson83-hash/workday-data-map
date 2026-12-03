#!/usr/bin/env node
// SEC-003: build the public site folder from the allow-list in pipeline/publish.json.
// Vercel runs this as its buildCommand and serves only the output folder (vercel.json outputDirectory).
// Usage: node pipeline/publish.mjs [--root <repo dir>]
// Prints every file that will be served, then exits non-zero if:
//   - vercel.json does not serve exactly the output folder through this script,
//   - a published directory (e.g. data/) holds a file the allow-list does not name,
//   - api/ holds a function, or vercel.json configures one, that the allow-list does not name.
// No dependencies: runs on Vercel's build image and in CI.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const args = process.argv.slice(2);
const rootArg = args.includes('--root') ? args[args.indexOf('--root') + 1] : null;
if (args.includes('--root') && !rootArg) { console.error('usage: node pipeline/publish.mjs [--root <repo dir>]'); process.exit(2); }
const root = path.resolve(rootArg || path.join(path.dirname(fileURLToPath(import.meta.url)), '..'));
const cfg = JSON.parse(fs.readFileSync(path.join(root, 'pipeline/publish.json'), 'utf8'));
const vercel = JSON.parse(fs.readFileSync(path.join(root, 'vercel.json'), 'utf8'));
const errors = [];
const glob = (p) => new RegExp('^' + p.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '[^/]*').replace(/\?/g, '[^/]') + '$');

if (vercel.outputDirectory !== cfg.output) errors.push(`vercel.json outputDirectory is ${JSON.stringify(vercel.outputDirectory)}, expected "${cfg.output}"`);
if (!/pipeline\/publish\.mjs/.test(vercel.buildCommand || '')) errors.push('vercel.json buildCommand must run pipeline/publish.mjs');
if (fs.existsSync(path.join(root, '.vercelignore'))) errors.push('.vercelignore exists; the allow-list in pipeline/publish.json is the only publish boundary');

if (!/^[a-z][a-z0-9_-]*$/.test(cfg.output) || ['data', 'api', 'pipeline', 'mcp'].includes(cfg.output)) {
  console.error(`publish.json output must be a plain new folder name, got ${JSON.stringify(cfg.output)}`); process.exit(2);
}
for (const f of fs.readdirSync(root)) if (/^middleware\.(js|ts|mjs)$/.test(f)) errors.push(`${f} would deploy as edge middleware; not in the allow-list`);
const out = path.join(root, cfg.output);
fs.rmSync(out, { recursive: true, force: true });
fs.mkdirSync(out, { recursive: true });
const served = [];
const copy = (rel) => {
  const src = path.join(root, rel);
  if (!fs.lstatSync(src).isFile()) { errors.push(`${rel} is not a regular file (symlinks and folders are not published)`); return; }
  fs.mkdirSync(path.dirname(path.join(out, rel)), { recursive: true });
  fs.copyFileSync(src, path.join(out, rel));
  served.push(rel);
};

for (const f of cfg.files) {
  if (!fs.existsSync(path.join(root, f))) errors.push(`allow-listed file ${f} is missing`); else copy(f);
}
for (const [dir, pats] of Object.entries(cfg.dirs)) {
  const res = pats.map(glob);
  for (const name of fs.readdirSync(path.join(root, dir)).sort()) {
    const rel = `${dir}/${name}`;
    if (rel in cfg.dirs) continue;  // a subfolder with its own allow-list entry (data/blueprint, AI-042)
    if (res.some((r) => r.test(name))) copy(rel);
    else errors.push(`${rel} is in a published folder but not in the allow-list (pipeline/publish.json)`);
  }
}

// Cloudflare Workers (docs/HOSTING.md): wrangler.jsonc must serve exactly the output folder as static assets, and its
// Worker entry must be the allow-listed one (it bundles only what it imports; nothing bundled is served as a file). _headers is generated, not copied from the repo.
const wranglerFile = path.join(root, 'wrangler.jsonc');
// wrangler prefers wrangler.json, then wrangler.jsonc, then wrangler.toml, and deploy can be redirected by
// .wrangler/deploy/config.json: only wrangler.jsonc may exist, so this check sees the config wrangler uses.
for (const f of ['wrangler.json', 'wrangler.toml', '.wrangler/deploy/config.json'])
  if (fs.existsSync(path.join(root, f))) errors.push(`${f} exists; wrangler.jsonc must be the only Cloudflare config`);
if (!fs.existsSync(wranglerFile) && fs.existsSync(path.join(root, 'worker'))) errors.push('worker/ exists but wrangler.jsonc is missing');
if (fs.existsSync(wranglerFile)) {
  let w = null;
  try { w = JSON.parse(fs.readFileSync(wranglerFile, 'utf8').replace(/^\s*\/\/.*$/gm, '')); } catch (e) { errors.push(`wrangler.jsonc does not parse: ${e.message}`); }
  if (w) {
    if (w.assets?.directory !== cfg.output) errors.push(`wrangler.jsonc assets.directory is ${JSON.stringify(w.assets?.directory)}, expected "${cfg.output}"`);
    const wk = cfg.worker || {};
    if (w.main !== wk.main) errors.push(`wrangler.jsonc main is ${JSON.stringify(w.main)}; the allow-list (publish.json worker.main) says ${JSON.stringify(wk.main)}`);
    if (w.find_additional_modules) errors.push('wrangler.jsonc find_additional_modules must stay off: the Worker bundles only what worker/index.js imports');
  }
  for (const f of fs.existsSync(path.join(root, 'worker')) ? fs.readdirSync(path.join(root, 'worker')) : [])
    if (`worker/${f}` !== cfg.worker?.main) errors.push(`worker/${f} is not the allow-listed Worker entry`);
  const hdr = Object.entries(cfg.headers || {}).map(([p, hs]) => `${p}\n${Object.entries(hs).map(([k, v]) => `  ${k}: ${v}`).join('\n')}`).join('\n');
  if (hdr) { fs.writeFileSync(path.join(out, '_headers'), hdr + '\n'); served.push('_headers (Cloudflare header rules, not served)'); }
}

const fnAllowed = Object.keys(cfg.functions);
const fnFiles = fs.existsSync(path.join(root, 'api')) ? fs.readdirSync(path.join(root, 'api')).filter((f) => !f.startsWith('.')).map((f) => `api/${f}`) : [];
for (const f of fnFiles) if (!fnAllowed.includes(f)) errors.push(`${f} would be deployed as a serverless function but is not in the allow-list`);
for (const f of Object.keys(vercel.functions || {})) if (!fnAllowed.includes(f)) errors.push(`vercel.json configures function ${f} that is not in the allow-list`);
for (const [f, c] of Object.entries(vercel.functions || {})) {
  const want = cfg.functions[f]?.includeFiles;
  if (fnAllowed.includes(f) && (c.includeFiles || null) !== (want || null))
    errors.push(`vercel.json bundles ${JSON.stringify(c.includeFiles)} into ${f}; the allow-list says ${JSON.stringify(want)}`);
}

console.log(`Static files served from ${cfg.output}/ (${served.length}):`);
for (const f of served) console.log(`  /${f}`);
console.log('Serverless functions:');
for (const f of fnFiles.filter((f) => fnAllowed.includes(f))) {
  const inc = (vercel.functions || {})[f]?.includeFiles;
  console.log(`  ${f}${inc ? `  (bundles ${inc})` : ''}`);
}
if (errors.length) {
  console.error(`\nPublish boundary check FAILED (${errors.length}):`);
  for (const e of errors) console.error(`  - ${e}`);
  process.exit(1);
}
console.log('\nPublish boundary check passed.');
