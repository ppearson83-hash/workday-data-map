# Demo tenant capture (TH-018)

The demo tenant expires on 2026-12-08. This folder copies what it can still give, read-only, into a private store
(`/mnt/project-files/tenant-captures/<date>/`, never the repo or the public site; SEC-003) and proves the health
score runs from that copy alone.

| Piece | What it does |
|---|---|
| `health/capture.py` | Record/replay store for live MCP calls: `put`, `plan` (calls still missing), `replay --no-network`, `verify` (read-only proof), `index`. |
| `capture/bulk.py` + `.github/workflows/capture.yml` | Bulk WQL and RaaS reads in GitHub Actions (token + GET only). Push a new `capture/requests/NNNN-*.json` to run it; output is a 7-day private artifact. |
| `capture/fetch_artifact.sh <run_id> <store>` | Downloads the artifact into `<store>/bulk/<run_id>/`, checks every part against the manifest, then deletes the artifact. |
| `capture/capture_list.py <store>` | Writes capture_list.json/.md: every catalogue check marked captured, cannot be captured, or needs consent, plus what the migration pipeline and live demo need and whether it exists. |
| `capture/reasons.json` | Why each check has no capture, and which raw sources each consumer needs. |

Store layout: `calls/<key>.json` (one live MCP call each), `bulk/<run>/` (Actions output and manifest.json),
`native_audits/` (delivered exception audits read from the tenant UI), `replay_<as_of>.json`, `verify_read_only.json`,
`call_index.json`, `capture_list.json`, `capture_list.md`.

Replay: `python3 health/capture.py replay <store> --as-of 2026-12-01 --no-network --out replay.json`.
