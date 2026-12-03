# Front-end supply chain (SEC-013)

The explorer at https://workday-data-map.wdmap.workers.dev runs entirely from our own origin (MAP-010). Every response
carries the security headers defined in `pipeline/publish.json` (`headers["/*"]`), which `pipeline/publish.mjs` writes
to `public/_headers` for Cloudflare Workers static assets.

## Third-party origins the page may contact

None. The CSP is `default-src 'self'`, `script-src 'self' 'wasm-unsafe-eval'`, `worker-src 'self'`,
`connect-src 'self' blob:`, `style-src 'self' 'unsafe-inline'`, `font-src 'self'`, `frame-ancestors 'none'`.
`.github/scripts/check_supply_chain.sh` fails if the CSP names any `http(s):` origin or a page links a stylesheet or
script from another host, and every e2e test aborts and fails on a request to another host (`e2e/fixtures.js`).
The test `the explorer loads with every other host blocked, shows its runtime chip and answers the default query`
loads the page that way and runs the default SQL.

Until MAP-010 (2026-12-03) the .wasm came from jsDelivr and the fonts from Google Fonts.

## Self-hosted copies

| File | Source | Check |
|---|---|---|
| `vendor/duckdb/duckdb-browser.mjs` | `@duckdb/duckdb-wasm@1.29.0` `dist/duckdb-browser.mjs` bundled with `apache-arrow@17.0.0` by esbuild | sha256 in `vendor/duckdb/manifest.json` |
| `vendor/duckdb/duckdb-browser-eh.worker.js` | the same package, copied unchanged | sha256 in `vendor/duckdb/manifest.json` |
| `vendor/duckdb/duckdb-eh.wasm.gz` | the same package's `dist/duckdb-eh.wasm` (35 MB), gzipped to about 7 MB to fit the 25 MiB Workers static asset limit | sha256 of the .gz in `files`, and `app.js` refuses to start unless the decompressed bytes match `wasm.sha256` (e2e: `a DuckDB wasm with one changed byte is refused`) |
| `vendor/fonts/*` | `@fontsource/inter@5.3.0` and `@fontsource/jetbrains-mono@5.3.0`, latin woff2 for the weights the design uses, with `fonts.css` and the OFL licences | sha256 in `vendor/fonts/manifest.json` |

Rebuild: `cd vendor/duckdb-build && npm ci && node build.mjs`. The DuckDB-WASM version is pinned there once, and `pipeline/manifest.py` records it in `data/manifest.json` (`runtime.duckdb_wasm`). The build is deterministic, so a rebuild with the same
lock file gives the same hashes. `.github/scripts/check_supply_chain.sh` (CI job `pipeline / supply-chain`) fails when a
vendored file no longer matches its recorded hash, when `index.html` gains a `<script src>` from another origin, or when
`app.js` imports a module by URL.

## What changed for DuckDB

- The explorer no longer loads Parquet. Parquet support is a DuckDB extension downloaded at run time from
  `extensions.duckdb.org`, a second code origin. It now loads the Arrow IPC files (`data/*.arrow`) that the pipeline
  already publishes, and sets `autoinstall_known_extensions = false`.
- The DuckDB worker is started from our own origin instead of a `blob:` URL that called `importScripts` on jsDelivr.

## Secrets

`pipeline / secret-scan` runs gitleaks (release tarball checked against its sha256) over the history of the commit being checked (`--log-opts=HEAD`, so another branch cannot fail it) on every
pull request and every push to `main`. Because it runs inside the deploy gate, a found secret also blocks the deploy.
A secret that was ever committed must be rotated, not just deleted (LESSONS.md).
