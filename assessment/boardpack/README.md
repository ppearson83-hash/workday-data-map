# Board pack and maturity score (ASM-010)

Generates a short board pack from the people-side findings, with a maturity score from 0 (Absent) to 4 (Optimised)
for each pack. Nothing in it is written by hand: each line names the finding ids it rests on.

```sh
python3 assessment/teamsheets/sheets.py extract.tsv sheets --as-of 2026-12-01 --issue-on 2026-12-03
python3 assessment/boardpack/pack.py results.json extract.tsv sheets --today 2026-12-03 > pack.md
python3 assessment/boardpack/pack.py results.json extract.tsv sheets --today 2026-12-03 --format html > pack.html
```

## Rules

- **Managers first.** The pack is refused until every manager's team sheet (ASM-020) has been issued for the same
  snapshot and the issue date has passed.
- **Score.** Green 2, amber 1, red 0 per assessable check; score = floor(4 x points / most possible). Any red caps the
  pack at 2. A pack with fewer than half its checks assessable is not scored. Each score lists its findings.
- **Money.** Taken from the pricing (ASM-022): ranges with their basis, staying and fixing shown apart for every finding and never added together, and heuristic or
  ill-fitting figures listed but left out of the headline. No figure is a count of posts or people to remove.
- **Partly supported.** Findings whose check the map only partly supports, or has no catalogue row for, are marked, in the findings, the maturity table and the signals.
- **Real date.** The command line refuses a `--today` later than the real date, and the sheets must cover every manager in this extract.
- **Who can fix.** Every finding says why it matters, what to do and who can fix it (ASM-024). The owner is the
  accountable function from `owners.json` (a role, never a person) and, where the map names them, the Workday groups that
  may start the process that changes the data (`../attribution/roles.json`), marked inferred until confirmed in the tenant.
  The tests fail if a people check has no owner.
- **Privacy.** Metrics and counts only: no names, worker ids or organisation names. A count of 1 to 4 is shown as "fewer than 5".
- **Repeatable.** Rerunning on the same snapshot gives the same pack.

The `sample/` folder holds a pack built from the synthetic organisation (`assessment/synthetic.py`), not real data.
