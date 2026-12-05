# Demo tenant capture (TH-018)

The demo tenant expires on 2026-12-08. This folder copies what it can still give, read-only, into a private store
(`/mnt/project-files/tenant-captures/<date>/`, never the repo or the public site; SEC-003) and proves the health
score runs from that copy alone.

| Piece | What it does |
|---|---|
| `health/capture.py` | Record/replay store for live MCP calls: `put`, `plan` (calls still missing), `replay --no-network`, `score` (the scored snapshot, TH-003), `verify` (read-only proof), `index`. A plain `SELECT fields FROM source [WHERE]` pack query with no recorded call is answered from a bulk read of the same source. |
| `health/snapshot.py` | What `score` runs: packs from calls and bulk reads, delivered audits from `native_audits/` through the TH-002 importer, a reason for every check that did not run, then the SCORE.md score over all 87 checks. |
| `capture/bulk.py` + `.github/workflows/capture-request.yml` → `capture.yml` | Bulk WQL and RaaS reads in GitHub Actions (token + GET only). Push a new `capture/requests/NNNN-*.json` to run it: `capture-request` (no secrets) hands the request to `capture`, which runs main's `bulk.py` with the credentials (SEC-034), so a new `bulk.py` runs live only after it merges. Output is a 7-day private artifact on the `capture` run. A request that starts `{"connection": "c_…", "pin": "tp_…", …}` (both from the connection's card on /connections) runs in the `capture-broker` job instead: environment `tenant-read`, no secret, every read through the read broker (CONN-002, connections/README.md); its reports must use `{{tenant:report_owner}}`. It never falls back to the secrets job. |
| `capture/fetch_artifact.sh <run_id> <store>` | Downloads the artifact into `<store>/bulk/<run_id>/`, checks every part against the manifest, then deletes the artifact. |
| `capture/capture_list.py <store>` | Writes capture_list.json/.md: every catalogue check marked captured, cannot be captured, or needs consent, plus what the migration pipeline and live demo need and whether it exists. |
| `capture/reasons.json` | Why each check has no capture, and which raw sources each consumer needs. |

Store layout: `calls/<key>.json` (one live MCP call each), `bulk/<run>/` (Actions output and manifest.json),
`native_audits/` (delivered exception audits read from the tenant UI), `replay_<as_of>.json`, `verify_read_only.json`,
`call_index.json`, `capture_list.json`, `capture_list.md`, `snapshots/<run id>.json` and `.md` (scored snapshots),
`native_audit_salt` (the store's key for the audit findings' hashes).

Replay: `python3 health/capture.py replay <store> --as-of 2026-12-01 --no-network --out replay.json`.

Scored snapshot: `python3 health/capture.py score <store> --as-of 2026-12-01 --no-network --run-id 0001`. It writes
only under `<store>/snapshots` (or `--out-dir`, which may not be inside this or any other repository) and prints the two file
names, not the numbers. Same store, same files.
