# Private snapshot store (ASM-005)

Tenant extracts and findings never go in this repository or on the public site (SEC-003). `store.py` keeps
them in a folder you choose, outside both:

```
export WDMAP_SNAPSHOT_DIR=~/wdmap-private          # refused if inside this repo, any git work tree or a public/ folder
python assessment/snapshots/store.py put "pay transparency 2026" OUT/frozen_workers.csv OUT/manifest.json OUT/readiness.json --freeze --days 800
python assessment/snapshots/store.py list
python assessment/snapshots/store.py verify 2026-12-31-pay-transparency-2026
python assessment/snapshots/store.py read 2026-12-31-pay-transparency-2026 frozen_workers.csv > rerun.csv
python assessment/snapshots/store.py delete ID [--force]
python assessment/snapshots/store.py purge [--dry-run]   # deletes everything past its retention date
```

| Acceptance | How |
|---|---|
| Stored outside the repository and the public deployment | `root()` refuses a folder that overlaps the repo, sits in a git work tree or under `public/`. Folders are 0700, files 0600 (0400 once frozen). |
| An unauthenticated request returns no data | The store has no network surface: nothing serves it. The Worker serves only `public/` plus its named routes, and the public scan below keeps snapshots out of `public/`. |
| The public build fails if a snapshot is in its output | Every `snapshot.json` carries a marker that `pipeline/scan_public.py` rejects (`snapshot_marker`); file names with "snapshot" are rejected (`tenant_file`); and when `WDMAP_SNAPSHOT_DIR` is set, any published file with the same bytes as a stored file fails (`snapshot_file`), whatever it is called. |
| Retention and a delete command | Each snapshot has an `expires` date (`--days`, default 400). A put is built aside and renamed into place, so an interrupted one never looks complete. `purge` deletes expired ones and leftovers of interrupted puts; `delete` removes one, and needs `--force` for a frozen snapshot before its date. |
| Frozen snapshots are verified | `freeze` records each file's SHA-256 and a manifest hash (id, date, file hashes), and prints it: keep it with the filing, because `snapshot.json` sits beside the files. `verify ID --expect HASH` and `read ID FILE --expect HASH` check against that kept copy. `verify` and every `read` of a frozen snapshot re-hash it and refuse changed, missing or added files, so a filed figure is only rebuilt from the frozen bytes. |

Pay transparency (ASM-018) writes `frozen_workers.csv` and `manifest.json`; put both in the store with `--freeze`
so the 2026 report can be rebuilt in 2027.
