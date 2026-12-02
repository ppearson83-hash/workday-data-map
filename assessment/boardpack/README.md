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
- **Money.** Taken from the pricing (ASM-022): ranges with their basis, staying and fixing kept apart, and heuristic or
  ill-fitting figures listed but left out of the headline. No figure is a count of posts or people to remove.
- **Partly supported.** Findings whose check the map only partly supports, or has no catalogue row for, are marked.
- **Privacy.** Metrics and counts only: no names, worker ids or organisation names. Groups under 5 are never shown.
- **Repeatable.** Rerunning on the same snapshot gives the same pack.

The `sample/` folder holds a pack built from the synthetic organisation (`assessment/synthetic.py`), not real data.
