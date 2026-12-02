# Pay transparency readiness (ASM-018)

Checks whether a customer's own export can produce the EU pay transparency figures for reporting year 2026
(Directive 2023/970), and freezes the dataset so the 2026 numbers can be rebuilt in 2027.

- `capture_list.json` names, for each check PE-01 to PE-05 (and JA-01), the fields and pay components it needs,
  the Workday source of each, and the directive article. Categories of equal value use grade x job family as a
  proxy until a job evaluation defines them.
- `readiness.py workers.csv OUT [--profiles profiles.csv] [--requisitions reqs.csv] [--run-date YYYY-MM-DD]`
  runs PE-03 and JA-01 first and says plainly when categories cannot be formed, then reports each check as
  computable, blocked or no data given, with counts of blocking workers per missing field.
- `pt_report.py OUT/readiness.json md|html|fragment` renders the report: insights first, a path chart, field
  coverage bars, and a card per check with why it matters and what to do.

Outputs in OUT:

| File | Contains | Share? |
|---|---|---|
| readiness.json | counts only | yes, with an adviser |
| frozen_workers.csv | capture-list fields, sorted by id, no names | stays with the customer |
| manifest.json | content SHA-256, run date, reporting year, rule version, result SHA-256 | yes |
| hr_only_blockers.csv | worker id, name and missing fields | HR only, never leaves the customer |

Rerunning `readiness.py` on `frozen_workers.csv` gives the same content hash and the same result.

Run it on the customer's machine. Real exports and results never go in this repository or on the public site.
`sample/` is rendered from the synthetic export in `tests/test_paytransparency.py`.
