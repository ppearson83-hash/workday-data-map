// SEC-013 / MAP-010: bundle DuckDB-WASM's browser module (with apache-arrow) into one self-hosted ES module, copy its
// exception-handling worker, and gzip the .wasm (35 MB raw is over the 25 MiB Workers static asset limit; about 7 MB
// gzipped), so the explorer loads nothing from another host. app.js decompresses it and checks the raw sha256 first.
// MAP-010 also self-hosts the two web fonts (Inter, JetBrains Mono, latin subset) into vendor/fonts/.
import { build } from 'esbuild';
import { createHash } from 'node:crypto';
import { copyFileSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';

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
  wasm: { file: 'duckdb-eh.wasm.gz', sha256: sha(dist + 'duckdb-eh.wasm') },
};
// gzipSync writes mtime 0 and no file name, so the same input gives the same bytes.
writeFileSync(out + 'duckdb-eh.wasm.gz', gzipSync(readFileSync(dist + 'duckdb-eh.wasm'), { level: 9 }));
manifest.files['duckdb-eh.wasm.gz'] = sha(out + 'duckdb-eh.wasm.gz');
writeFileSync(out + 'manifest.json', JSON.stringify(manifest, null, 1) + '\n');
console.log(manifest);

// Fonts: latin subset only, the weights design/src uses. Each package carries its OFL-1.1 licence, copied alongside.
const fonts = new URL('../fonts/', import.meta.url).pathname;
mkdirSync(fonts, { recursive: true });
const FACES = [['inter', 'Inter', [400, 500, 600, 700]], ['jetbrains-mono', 'JetBrains Mono', [400, 500]]];
let css = '/* MAP-010: self-hosted web fonts (SIL Open Font License 1.1, see LICENSE-*.txt). Built by vendor/duckdb-build/build.mjs. */\n';
for (const [pkg, family, weights] of FACES) {
  const src = new URL(`./node_modules/@fontsource/${pkg}/`, import.meta.url).pathname;
  copyFileSync(src + 'LICENSE', fonts + `LICENSE-${pkg}.txt`);
  for (const w of weights) {
    const f = `${pkg}-latin-${w}-normal.woff2`;
    copyFileSync(src + 'files/' + f, fonts + f);
    css += `@font-face{font-family:'${family}';font-style:normal;font-display:swap;font-weight:${w};src:url(${f}) format('woff2');` +
           'unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}\n';
  }
}
writeFileSync(fonts + 'fonts.css', css);
// The same hash record as vendor/duckdb, checked by .github/scripts/check_supply_chain.sh.
const fontFiles = {};
for (const f of readdirSync(fonts).sort()) if (f !== 'manifest.json') fontFiles[f] = sha(fonts + f);
writeFileSync(fonts + 'manifest.json', JSON.stringify({ packages: Object.fromEntries(FACES.map(([p]) => [`@fontsource/${p}`,
  JSON.parse(readFileSync(new URL(`./node_modules/@fontsource/${p}/package.json`, import.meta.url), 'utf8')).version])), files: fontFiles }, null, 1) + '\n');
