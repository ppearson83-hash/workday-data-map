// SEC-013: DuckDB-WASM's module and worker are self-hosted (vendor/duckdb, built by vendor/duckdb-build). The .wasm is too
// big for Workers static assets, so it comes from jsDelivr at a pinned version and is checked against its sha256 first.
// MAP-013: this file only loads the data; each tab is a view in explorer/ (see docs/EXPLORER.md).
import * as duckdb from './vendor/duckdb/duckdb-browser.mjs';
import { q, status, setConn, initViews, route, startRouting } from './explorer/core.js';
import './explorer/views.js';

startRouting();

// The .wasm download from the CDN can stall now and then (seen in production smoke runs: the page stayed on
// "Loading DuckDB…"). Give up on a download that receives nothing for STALL_MS, and try once more. A slow but moving
// download is never cut off.
const STALL_MS = 15_000;
async function fetchBytes(url, tries = 2) {
  for (let i = 1; ; i++) {
    const ctl = new AbortController();
    let timer;
    const arm = () => { clearTimeout(timer); timer = setTimeout(() => ctl.abort(), STALL_MS); };
    try {
      arm();
      const r = await fetch(url, { signal: ctl.signal });
      if (!r.ok) throw new Error(`${url} answered ${r.status}`);
      const reader = r.body.getReader(), parts = [];
      let n = 0;
      for (;;) { arm(); const { done, value } = await reader.read(); if (done) break; parts.push(value); n += value.length; }
      const out = new Uint8Array(n); let o = 0;
      for (const x of parts) { out.set(x, o); o += x.length; }
      return out.buffer;
    } catch (e) {
      if (i >= tries) throw new Error(`could not download DuckDB (${ctl.signal.aborted ? 'no data for ' + STALL_MS / 1000 + ' s' : e.message}); reload to try again`);
      status(`Loading DuckDB… (retrying the download)`);
    } finally { clearTimeout(timer); }
  }
}

async function init() {
  const t0 = performance.now();
  const man = await (await fetch('vendor/duckdb/manifest.json')).json();
  const wasm = await fetchBytes(man.wasm.url);
  const got = [...new Uint8Array(await crypto.subtle.digest('SHA-256', wasm))].map(b => b.toString(16).padStart(2, '0')).join('');
  if (got !== man.wasm.sha256) throw new Error(`DuckDB wasm failed its integrity check (sha256 ${got}, expected ${man.wasm.sha256})`);
  const wasmUrl = URL.createObjectURL(new Blob([wasm], {type: 'application/wasm'}));
  const db = new duckdb.AsyncDuckDB(new duckdb.ConsoleLogger(duckdb.LogLevel.WARNING),
                                    new Worker(new URL('vendor/duckdb/duckdb-browser-eh.worker.js', location.href)));
  await db.instantiate(wasmUrl);
  URL.revokeObjectURL(wasmUrl);
  const conn = await db.connect();
  setConn(conn);
  const files = {tbl:'tables', col:'columns', rel:'relationships', dom:'domains', api:'apis', proc:'processes', proc_tbl:'process_tables', proc_api:'process_apis', proc_step:'process_steps', sgroup:'security_groups', hc:'health_checks', chain:'chain'};
  // SEC-013: load Arrow IPC, which DuckDB reads natively. Parquet needs an extension downloaded at run time from
  // extensions.duckdb.org, which the Content-Security-Policy no longer allows.
  const mode = 'Arrow';
  await conn.query(`set autoinstall_known_extensions = false`).catch(() => {});
  for (const [t, f] of Object.entries(files)) {
    const buf = new Uint8Array(await (await fetch(`data/${f}.arrow`)).arrayBuffer());
    await conn.insertArrowFromIPCStream(buf, {name: t});
  }
  window.HAS_API = true;
  // Demo-tenant example rows live in kb/samples/ only on a local copy (gitignored, SEC-044). The public site never serves kb/,
  // so this fetch 404s there and the Examples tab stays hidden; `npm run local` serves it.
  try { const r = await fetch('kb/samples/index.json'); window.SAMPLES = r.ok ? await r.json() : null; } catch { window.SAMPLES = null; }
  const [{n}] = await q(`select count(*) n from col`);
  status(`${n.toLocaleString()} columns loaded in ${Math.round(performance.now()-t0)} ms · DuckDB in your browser (${mode})`);
  // MAP-003 coverage scorecard and MAP-018 assessment checks (chk): loaded on their own so an older data/ without it still renders everything else
  try {
    for (const [t, f] of [['cov', 'coverage'], ['cov_area', 'coverage_areas'], ['chk', 'assessment_checks']]) {
      const r = await fetch(`data/${f}.arrow`); if (!r.ok) throw new Error(f);
      await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: t});
    }
    window.HAS_COV = true;
  } catch { window.HAS_COV = false; }
  // SEC-009 segregation-of-duties conflict matrix (table sod in the SQL box): optional too
  try {
    const r = await fetch('data/sod_matrix.arrow'); if (!r.ok) throw new Error('sod_matrix');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'sod'});
    window.HAS_SOD = true;
  } catch { window.HAS_SOD = false; }
  // ASM-006 setup layer: optional too
  try {
    const r = await fetch('data/setup_objects.arrow'); if (!r.ok) throw new Error('setup_objects');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'setup'});
    window.HAS_SETUP = true;
  } catch { window.HAS_SETUP = false; }
  // MAP-019 API field layer: optional too
  try {
    const r = await fetch('data/api_fields.arrow'); if (!r.ok) throw new Error('api_fields');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'fld'});
    window.HAS_FIELDS = true;
  } catch { window.HAS_FIELDS = false; }
  // MAP-009 migration field coverage: optional too
  try {
    const r = await fetch('data/migration_coverage.arrow'); if (!r.ok) throw new Error('migration_coverage');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'mig'});
    window.HAS_MIG = true;
  } catch { window.HAS_MIG = false; }
  // MAP-008: Workday table -> blueprint table crosswalk for the Processes tab; optional like the setup layer
  try {
    const r = await fetch('data/target_map.arrow'); if (!r.ok) throw new Error('target_map');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'target_map'});
    window.HAS_TARGETS = true;
  } catch { window.HAS_TARGETS = false; }
  // MAP-005 worklist: operations with no table link (table op_unmapped): optional too
  try {
    const r = await fetch('data/op_unmapped.arrow'); if (!r.ok) throw new Error('op_unmapped');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'op_unmapped'});
    window.HAS_UNMAPPED = true;
  } catch { window.HAS_UNMAPPED = false; }
  // MAP-012 security crosswalk: optional too
  try {
    const r = await fetch('data/security_crosswalk.arrow'); if (!r.ok) throw new Error('security_crosswalk');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'xwalk'});
    window.HAS_XWALK = true;
  } catch { window.HAS_XWALK = false; }
  await initViews();
  route();
}

init().catch(e => { status('Failed to load: ' + e.message); console.error(e); });
