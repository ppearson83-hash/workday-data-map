# Reruns and release diffs (ASM-012)

A one-off review goes stale. `rerun.py` reruns a pack on each new snapshot, compares it with the last run, and says
which findings are new, resolved, worse, better or unchanged. When Workday ships a release (R1 in March, R2 in
September), it says which checks the catalog change touches.

```
# each snapshot (from the private store, ASM-005), guarded against the last run
python3 assessment/rerun/rerun.py run assessment/packs/people.json extract.tsv 2026-12-01 runs/2026-12-01.json --prior runs/2026-06-01.json
python3 assessment/rerun/rerun.py diff runs/2026-06-01.json runs/2026-12-01.json > what-changed.md

# each Workday release: keep a catalog snapshot per release, then diff the two
python3 assessment/rerun/rerun.py catalog-snapshot 2026R2 catalog/2026R2.json
python3 assessment/rerun/rerun.py catalog-diff catalog/2026R1.json catalog/2026R2.json > release-impact.md
```

To run it on a schedule, add the two snapshot lines to the customer's own scheduler (cron, a task runner) where the
extracts live. Nothing here reaches the tenant or the network, so a schedule needs no new access.

| Acceptance | How |
|---|---|
| Two snapshots give new, resolved and unchanged findings | `diff` labels each check new, resolved, worse, better, unchanged, withheld, now assessable, a new check that is clear, or dropped, and gives the metric change where both runs released one. Group rows are compared only where both runs released them; the rest are counted. The markdown leads with insights and says why each new or worse finding matters and what to do. |
| A catalog change between releases is reported against the checks it affects | `catalog-snapshot` keeps the column refs and API operations of the map at a release (operations in one spelling, `human_resources.get_organizations`, so the map's and the catalogue's names match); `catalog-diff` lists what went away and what was added, and for each check in `kb/library/assessment/checks.csv` the columns or operations it reads that are gone (`breaks`) and new columns on the tables it reads (`review`). |
| Diffs pass through the ASM-003 suppression and differencing rule | `diff` refuses two runs unless the new one was run with exactly the last one as `prior` (the engine records a digest of the prior's privacy record, so another run of the same date, or one two releases back, is refused) and both use the same minimum cohort. A figure withheld in the new run, or one whose groups the guard hid, is reported as withheld, never as a change, and its group rows are not compared. Group rows labelled by a special-category field are counted, not named. |

`tests/test_rerun.py` covers each row. Keep each run's JSON beside its snapshot: it is the `prior` of the next run.

To see a diff as charts with insights (new, resolved and withheld findings, and how far each figure moved), pass its JSON to `assessment/scenarios/page.py --diff` ([ASM-028](../scenarios/README.md#charts-asm-028)).
