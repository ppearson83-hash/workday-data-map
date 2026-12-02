# Pay equity as a sealed job (SEC-021)

Pay equity needs each person's gender, rating and pay, so the rule that walls special-category data off from the
tooling (SEC-010) cannot apply to it. This is the one written exception and the conditions it runs under.
`sealed_run.py` holds them in code, and `security/tests/test_sealed_run.py` tests each one on the synthetic tenant
(ASM-001).

## Exception to SEC-010

| | |
|---|---|
| **Fields** | `worker.gender`, `position.total_base_pay_annualized_amount`, `position.fte`, `position.compensation_grade`, `position.compensation_grade_profile`, `position.management_level`, `position.location`, `worker.rating_most_recent` and `position.compa_ratio` (each sent as a presence flag, 1 or blank, never the value), and a person hash in place of the worker id. These are the only columns a sealed extract may hold (`SEALED_COLUMNS`); a test checks this list against the code. |
| **Checks** | PE-01 the unadjusted gap (ASM-PE-01), PE-02 gaps by worker category and the gap after grade, level and location (ASM-PE-02, ASM-PE-03), DQ-02 the fields those checks need that are missing (ASM-DQ-01) |
| **Purpose** | The gender pay gap figures employers must publish (UK gender pay gap reporting; EU Directive 2023/970 Art. 9), the 5% category trigger for a joint pay assessment (Art. 10), and the data gaps that stop them being reported |
| **Not covered** | Names, e-mail, date of birth, employee id or any other direct identifier; the manager, hire date and every other column; bank, government id and health data; checks that name people (outliers to remediate, PE-05) |

## Two halves

**The customer** seals the extract with a person key they make and keep:
`WDMAP_PERSON_KEY=... python3 security/sealed_run/sealed_run.py seal-extract raw.tsv sealed.tsv hr_missing_gender.tsv`.
Only the allow-listed columns are kept, and the worker id becomes an HMAC-SHA256 under that key. The named list of
workers missing gender (DQ-02) goes to the customer's HR role in `hr_missing_gender.tsv` and never leaves them. The
seal step also writes `sealed.tsv.tenant`, a fingerprint of the key (an HMAC of a fixed label), which names the
customer without naming the key. The customer drops both files into the store's inbox (`<store>/_inbox/`).

**We** run `python3 security/sealed_run/sealed_run.py run <store>/_inbox/sealed.tsv 2026-12-01 --store <store>`,
which refuses to start while `WDMAP_PERSON_KEY` is set and never takes a key:

1. **Pseudonymous rows in.** The header must be exactly the allow-list. An extract with an id that is not a person
   hash, the same person twice, or a rating or compa-ratio value instead of a flag is refused, and the refusal never
   quotes the file (its first line could be a data row). A symlinked inbox or extract is refused. A test fails when a direct identifier is added to the `data_needed` of PE-01 or DQ-02. The test
   matches names in any case or spacing, and expands every whole table the plan reads into its columns.
2. **The extract is destroyed.** The rows are kept in memory. The extract is overwritten, synced and deleted whether
   the run is released, refused or fails. The run record then holds the check that it is gone and its time
   (`extract.destroyed`, `present_after: false`, `checked_at`). Overwriting does not reach old blocks on
   copy-on-write disks or SSDs, so the store belongs on an encrypted volume.
3. **Aggregates only.** The four reviewed checks run, pinned by hash to `assessment/packs/people.json`. No
   per-person evidence is kept, and any group under the cohort minimum (5) stops the run. Pay quartile shares appear
   only when each quartile holds at least 5 people. `results.json` and `run_record.json` are filed in the store.
4. **Differencing blocked.** One store per customer: the run needs the extract's tenant fingerprint, and a
   registry (`WDMAP_SEALED_REGISTRY`, default `~/.wdmap/sealed_stores.json`) binds each fingerprint to its first
   store, so a fresh store with an empty ledger is refused, as is a ledger of another customer. The store's ledger is
   written atomically under a lock before anything is filed. For each released run it holds:
   - each check's definition hash;
   - for the whole population and each check's population, and for each category cell large enough to release
     (5 or more women and men), the counts of people, women and men. Smaller cells are never written, and the set
     of category labels is kept as one hash;
   - definitions hash only what changes a figure (SQL, params, builtin code), so rewording a check does not lock
     the store;
   - a 16-bit digest of who is in each population and cell. It is too short to identify anyone, and long enough
     to tell when the people changed.

   A released snapshot missing from the ledger (a deleted or reset ledger) refuses the run. On a rerun:
   - a new or changed check is refused;
   - a population whose counts differ by 1 to 4, or whose people changed at equal counts, has its checks withheld
     (only the id, title and a note are kept);
   - a cell that changed the same way is merged into the suppressed count, and the check's figure is recomputed
     from the cells left;
   - relabelled categories (a different label set) withhold the category check;
   - when the whole population moved, its head count is shown as "not shown".
5. **Nothing row-level left behind.** After a seeded run, `scan_row_values` looks for worker ids, person hashes,
   pay and pay per FTE in the store, the ledger, the logs and the rendered findings (what a model is shown).

**Limits.**
- The 16-bit digest misses a change of people 1 time in 65,536. A change that keeps the counts and the digest is
  released.
- The ledger tracks who is in each group, not their pay. A rerun where only one person's pay changed is released,
  and the change in the gap hints at that person's change. Reruns inside one reporting cycle should be rare.
- An unkeyed 20-hex string looks the same as a person hash, so the check cannot prove the customer used their key.
  The seal step is theirs to run as documented.
- The registry lives on the machine that runs the job. A run on another machine starts with an empty registry, so
  run sealed jobs from one place.
- The pull plan (SEC-020) does not yet list grade profile, management level or compa-ratio; ASM-004 adds them. Keep reruns of the sealed pack to the reporting cycle (ASM-012).
