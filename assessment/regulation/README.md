# Regulation packs with effective dates (ASM-009)

Pay reporting rules keyed to a regulation and a country, with the date each rule takes effect and the report it
requires. Two packs so far, in `packs.json`:

| Pack | Countries | In force | Who reports | What |
|---|---|---|---|---|
| EU Pay Transparency Directive (2023/970) | the 27 member states | 7 June 2026 (Art. 34(1)) | 250+ workers every year from 2026 (due 7 June 2027, Art. 9(2)); 150-249 every three years from 2026 (Art. 9(3)); 100-149 every three years from 2030 (Art. 9(4)) | Art. 9(1)(a)-(g): mean and median gaps on total pay and on complementary or variable pay, the share receiving variable pay, quartile bands, gaps by category on basic and variable pay; the Art. 10 joint assessment trigger (5% in a category); the Art. 7 averages by gender per category for any worker who asks (every employer) |
| UK gender pay gap (SI 2017/172) | GB (England, Scotland, Wales) | 6 April 2017 | 250+ employees, snapshot 5 April, published within 12 months | Regs. 8-13: mean and median hourly pay gap, mean and median bonus gap, proportion paid a bonus, quartile bands |

National law can add duties or move dates (for example Ireland's own gender pay gap act): confirm against the law of
each country. A country with no pack says so.

## Run

```
# 1. Freeze the dataset (ASM-018): it also runs the category and job profile checks
python3 assessment/paytransparency/readiness.py workers.csv OUT
# 2. The rules for one country and reporting year
python3 assessment/regulation/regpack.py OUT/frozen_workers.csv OUT/de --country DE --year 2026 --workers 320
python3 assessment/regulation/reg_report.py OUT/de/regulation_report.json html > de.html
```

- **The country picks the pack** and, when the dataset has a `country` column, the rows. `--workers` is the
  employer's head count in that country when the dataset is a subset; it picks the size band.
- **The date picks the rules.** `--as-of` (default today) is the date the rules are read at: a rule not yet in force
  says so, and so does a year the employer's size band does not report on.
- **Gates first.** No gap figure is produced until PE-03 (categories can be formed) and JA-01 (job profiles complete)
  pass in `readiness.py`; every rule is then withheld with the reason, and the report leads with it.
- **Variable pay counts.** The EU pack compares total pay per FTE (base, bonus, allowances, benefits in kind) and
  reports the variable components separately, among the workers who received them (the Directive does not fix that
  basis: confirm it with the national guidance). The UK pack uses base plus
  allowances per FTE as the hourly proxy (benefits in kind are not ordinary pay) and the bonus actually paid (not scaled to full time).
- **Privacy (ASM-003).** Every figure needs at least the pack's `min_cohort` (5, never lower) women and men; a
  quartile band needs that many people; a category short of either is hidden, with secondary suppression so the hidden
  categories together never isolate a woman or a man. In the Art. 7 file a category's variable pay averages are left
  blank unless that many women and men received variable pay, and a share receiving variable pay notes when fewer did.
  Workers recorded with another gender, or none, are counted apart and shown as "fewer than 5" when few. Every
  suppression goes to `suppression_log` and the `assessment.privacy` logger, with counts and reasons only. A rerun
  removes the earlier Art. 7 file first, so a failed gate never leaves old figures behind.

## Outputs

| File | Contains | Share? |
|---|---|---|
| `regulation_report.json` | the rules, why each applies or not, the gaps, shares and counts; the dataset hash and rule version | yes, with an adviser |
| `art7_category_averages.csv` | EU only: per category, the head counts and the average base and variable pay of women and of men | stays with the customer: the HR system serves it to a worker who asks (Art. 7); serving it is hr's |

`sample/` is rendered from a synthetic workforce by `build_sample.py`. Real exports and results never go in this
repository or on the public site.

## Limits

- Categories use grade x job family until a job evaluation defines work of equal value (Art. 4(4)).
- Pay per FTE stands in for the hourly pay level; Workday's scheduled hours would make it exact.
- The rule set covers the two packs above; other national regimes (Ireland, France's index, Germany's
  Entgelttransparenzgesetz) are not modelled yet.
- Reruns inside one reporting cycle should go through the ASM-003 differencing guard (ASM-012).
