# Front-end supply chain (SEC-013)

The explorer at https://workday-data-map.wdmap.workers.dev runs entirely from our own origin, with two narrow exceptions
listed below. Every response carries the security headers defined in `pipeline/publish.json` (`headers["/*"]`), which
`pipeline/publish.mjs` writes to `public/_headers` for Cloudflare Workers static assets.

## Third-party origins the page may contact

| Origin | What | Why it is trusted, and how it is checked |
|---|---|---|
| `https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.29.0/dist/duckdb-eh.wasm` | DuckDB's WebAssembly binary (35 MB) | Too big for Workers static assets (25 MiB per file), so it stays on jsDelivr, which serves npm package files unchanged. The CSP allows only this one URL. `app.js` hashes the bytes and refuses to start unless the sha256 matches `vendor/duckdb/manifest.json`, recorded from the npm tarball. The e2e test `a DuckDB wasm with one changed byte is refused` proves it. |
| `https://fonts.googleapis.com`, `https://fonts.gstatic.com` | Inter and JetBrains Mono web fonts (stylesheet and font files) | Styles and fonts only: the CSP allows no script from either host, so a changed file there can change how text looks but cannot run code. |

Nothing else: `script-src 'self' 'wasm-unsafe-eval'`, `worker-src 'self'`, `connect-src` as above plus `'self'` and
`blob:`, and `frame-ancestors 'none'`.

## Self-hosted copies

| File | Source | Check |
|---|---|---|
| `vendor/duckdb/duckdb-browser.mjs` | `@duckdb/duckdb-wasm@1.29.0` `dist/duckdb-browser.mjs` bundled with `apache-arrow@17.0.0` by esbuild | sha256 in `vendor/duckdb/manifest.json` |
| `vendor/duckdb/duckdb-browser-eh.worker.js` | the same package, copied unchanged | sha256 in `vendor/duckdb/manifest.json` |

Rebuild: `cd vendor/duckdb-build && npm ci && node build.mjs`. The build is deterministic, so a rebuild with the same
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
