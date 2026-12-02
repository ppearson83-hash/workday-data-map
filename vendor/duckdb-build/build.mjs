// SEC-013: bundle DuckDB-WASM's browser module (with apache-arrow) into one self-hosted ES module, copy its
// exception-handling worker, and record sha256 of both plus the .wasm that stays on jsDelivr (too big for
// Workers static assets: 35 MB against a 25 MiB file limit). app.js checks the .wasm hash before using it.
import { build } from 'esbuild';
import { createHash } from 'node:crypto';
import { copyFileSync, readFileSync, writeFileSync } from 'node:fs';

const out = new URL('../duckdb/', import.meta.url).pathname;
const dist = new URL('./node_modules/@duckdb/duckdb-wasm/dist/', import.meta.url).pathname;
await build({ entryPoints: [dist + 'duckdb-browser.mjs'], bundle: true, format: 'esm', minify: true,
              platform: 'browser', target: 'es2020', legalComments: 'none', outfile: out + 'duckdb-browser.mjs' });
copyFileSync(dist + 'duckdb-browser-eh.worker.js', out + 'duckdb-browser-eh.worker.js');
const sha = (p) => createHash('sha256').update(readFileSync(p)).digest('hex');
const version = JSON.parse(readFileSync(dist + '../package.json', 'utf8')).version;
const manifest = {
  version,
  files: { 'duckdb-browser.mjs': sha(out + 'duckdb-browser.mjs'), 'duckdb-browser-eh.worker.js': sha(out + 'duckdb-browser-eh.worker.js') },
  wasm: { url: `https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@${version}/dist/duckdb-eh.wasm`, sha256: sha(dist + 'duckdb-eh.wasm') },
};
writeFileSync(out + 'manifest.json', JSON.stringify(manifest, null, 1) + '\n');
console.log(manifest);
