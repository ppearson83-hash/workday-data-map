# Tamper-evident audit log (SEC-007)

The core's `event_log` (every business event) and `sod_audit` (every change to roles and duties) are append-only for
everyone, the database owner included. That stops the application and its jobs from rewriting history. It does not
stop the owner, or a Postgres superuser, who can switch a trigger off. This folder is the part that catches them.

## How it works

1. **A hash chain in the database** (`blueprint/core/migrations/0046_tamper_evident_log.sql`). Every row of both
   logs gets one link in `audit_chain`, written at commit: `row_hash = sha256(prev_hash || canonical text of the row)`.
   The first `prev_hash` is 32 zero bytes. Changing any row, or any link, breaks every hash after it.
2. **A verifier**, `verify_chain.py`. It walks the chain, rebuilds each row's canonical text from the row's raw
   columns, and names the first broken link: a changed row, a changed or missing link, a deleted row, or a row with no
   link. It builds the text itself with `pg_catalog` built-ins under a pinned `search_path`, never with the core's
   `core_audit_text_*` functions, because the owner could replace those to return a row's old text. It also checks
   that the two logs and the chain are plain tables with no rewrite rules.
   - Live: `python3 security/audit/verify_chain.py --db <name or URL>`, as a login granted `core_auditor` and
     `core_audit_verifier` (core 0067, SEC-011: the verifier reads the salts that bind each version 2 link's personal
     digest to the row's values; nothing else reads them).
   - Offline: `python3 security/audit/verify_chain.py --export <folder>` on an unsealed export. No database is needed.
   - `--anchor <hash>` also requires a published head hash to be in the chain.
   It exits 0 when the chain is intact, 1 when it is broken and 2 when it cannot run. It prints counts and hashes,
   never row contents.
3. **An export**, `export_log.py`. It writes gzipped JSONL segments (one link per line, with the row's canonical
   text) and a `manifest.json` (range, start hash, head hash, the sha256 of each segment). With `--mark` it records
   the export in `audit_export_mark`, so the next export starts where this one stopped. `--full` starts at the
   first link.
4. **An anchor outside the database**, `.github/workflows/audit-anchor.yml`. Once a day, on main only, it:
   - verifies the chain, with `--anchor` set to the head the last run published (read from its `anchor.json`
     artifact), so a rewrite since yesterday fails today's run. If no earlier anchor is found in the last 30 runs,
     the run fails. For the very first run, or after every anchor has expired (90 days without a run), dispatch it by
     hand with `accept_no_anchor`, which the run summary records;
   - exports the new links;
   - seals the segments with `timeline/seal.sh` into an artifact;
   - publishes the head hash in the run summary and in a small `anchor.json` artifact.

   If the owner rewrites rows and rebuilds every link after them, the chain agrees with itself again. But the heads
   published before the rewrite are no longer in it, and `verify_chain.py --anchor <old head>` says so.

The auditor reads the history of the internal and contact classes only, and `person_history` through
`v_person_history_audit`, which leaves out `auth_user_id` (the identity provider link). Contact and relationship
history is personal data, emergency contacts included, who are third parties. The auditor reads it because a changed
email or phone is the usual first step of an account takeover before a payment change (Security decision
2026-12-03). The role is break-glass, held by a named login only for an investigation, and SEC-008 will log its reads. The history of bank accounts, IDs,
statutory and special-category details is HR-only (SEC-031): an auditor sees from the event that such a change
happened, who made it and why, not the value.

The history tables (`person_history` and every other `*_history`) are tied in through `event_id`. Each version names
the event that wrote it, and that event is in the chain. The values in a version are protected by the history
tables' own append-only rules, not by the hash, because an event records what changed but never the value.

## The store, and why the app cannot write to it

The anchor store is GitHub itself: the run summary and the artifacts of `audit-anchor` runs on main.

- **No app credential can reach it.** The app's credentials are the Cloudflare worker's secrets and the database
  logins granted `core_app`, `core_service` or `core_loader`. None of them is a GitHub token. A run's summary and
  artifacts are written only by that run, and the run comes only from main's copy of the workflow, in the `audit`
  environment, whose branch rule allows only main.
- **The export login is read-only for the data.** `AUDIT_DB_URL` (stored in the `audit` environment) is a login
  granted `core_audit_export`. That role reads what an export carries (the two logs, the chain and the marks) and
  writes exactly one thing: an export mark, through `core_audit_export_mark`. The function checks that the mark's head is
  the chain's own hash. `core_app` and `core_service` can neither write `audit_export_mark` nor call that function
  (`blueprint/core/tests/test_tamper_evident_log.py`), and cannot gain either role (`test_access.py`).
- **Only the head leaves unsealed.** The repository is public. The segments hold tenant data, so they are sealed to
  `timeline/recipient.pem` before upload, padded to a size band (SEC-045), and the plain folder is deleted. The
  summary and `anchor.json` carry the head hash, the time and the run, and nothing else: no seq, no row count.

### Retention

GitHub keeps the artifacts for **90 days**, the most a free public repository allows. Run summaries are kept
with the run's logs, by default also 90 days. For a long-term store, copy each day's `anchor.json`, and the sealed
export if you want the rows too, into a **private repository with branch protection** (no force-push, no deletion,
required reviews). A protected commit history is itself append-only, and it costs nothing. The private store used
for sealed tenant results (`timeline/README.md`) is the natural place.

## Setting it up

1. On the hosted core, as the owner:
   ```sql
   create role audit_anchor login password '<set by Phill>';
   grant core_audit_export to audit_anchor;
   ```
2. Store its connection URL as the secret `AUDIT_DB_URL` in the GitHub environment `audit`, with a branch rule
   allowing only main. Phill pastes the secret; it is never committed.
3. Until then the workflow says the secret is not set, and stops with exit 0.

To read a sealed export: download the artifact, run `python3 timeline/tl.py unseal`, then
`python3 security/audit/verify_chain.py --export <folder> --anchor <a head from a run summary>`.

## The live write ledger (SEC-025)

The live MCP's write ledger (the `WRITE_LEDGER` Durable Object, `mcp/ledger.js`) has its own hash chain: each record
stores `prev_hash` and `hash`, and `verify()` walks it. It lives in Cloudflare, where someone with the account could
drop its triggers and rewrite it. So the same daily run anchors its head too:

- The Worker serves `GET /api/ledger-head`, which returns `{"ok": true, "head": "<latest hash>"}` and nothing else (no
  seq, count, time, tenant or field). Before any records the head is `genesis`.
- Only the `audit-anchor` workflow on main may read it. The caller sends that run's GitHub Actions OIDC token
  (audience `tenant-atlas-audit-anchor`), and the Worker checks its signature against GitHub's keys and its claims:
  this repository by id, this workflow file, main. This is the check the evals proxy already uses (AI-039). No secret
  is added, and nothing the app holds can mint that token.
- The run records both heads, the core chain's (`db_head`) and the ledger's (`ledger_head`), in the summary and in
  `anchor.json`. If the Worker has no tenant or ledger configured, the summary says `unavailable (HTTP 501)`.

To check the ledger later, compare a published `ledger_head` with the hashes in the ledger: the `write_ledger` tool
lists records with their hashes, and a rewrite since that day no longer contains it.

The head moves only when a live write is recorded, so a published head shows whether any write happened that day,
but never what or how many.
