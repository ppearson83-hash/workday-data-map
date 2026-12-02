#!/usr/bin/env node
// AI-004: regenerate mcp/act/registry/generated/ from the registry, after linting it.
//   node mcp/act/registry/build.mjs           lint, then write generated/
//   node mcp/act/registry/build.mjs --check   lint, then fail if generated/ differs from a fresh build (CI)
import fs from 'node:fs';
import path from 'node:path';
import { HERE, loadRegistry, lint, build } from './registry.mjs';
import { buildApi } from './api.mjs';

const check = process.argv.includes('--check');
const OUT = path.join(HERE, 'generated');
const entries = loadRegistry();
const problems = lint(entries);
if (problems.length) {
  console.error(`The command registry has ${problems.length} problem(s):\n${problems.map((p) => `  ${p}`).join('\n')}`);
  process.exit(1);
}
const files = { ...build(entries), ...(await buildApi(entries)) };
const existing = (dir) => (fs.existsSync(dir) ? fs.readdirSync(dir, { recursive: true }).filter((f) => fs.statSync(path.join(dir, f)).isFile()) : []);
if (check) {
  const drift = [];
  for (const [f, body] of Object.entries(files)) {
    const p = path.join(OUT, f);
    if (!fs.existsSync(p) || fs.readFileSync(p, 'utf8') !== body) drift.push(f);
  }
  for (const f of existing(OUT)) if (!(f.split(path.sep).join('/') in files)) drift.push(`${f} (not generated)`);
  if (drift.length) {
    console.error(`generated/ is out of date: ${drift.join(', ')}. Run node mcp/act/registry/build.mjs and commit.`);
    process.exit(1);
  }
  console.log(`Registry: ${entries.length} commands, lint clean, generated/ up to date.`);
} else {
  for (const f of existing(OUT)) if (!(f.split(path.sep).join('/') in files)) fs.rmSync(path.join(OUT, f));
  for (const [f, body] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(OUT, f)), { recursive: true });
    fs.writeFileSync(path.join(OUT, f), body);
  }
  console.log(`Registry: ${entries.length} commands, wrote ${Object.keys(files).length} files to generated/.`);
}
