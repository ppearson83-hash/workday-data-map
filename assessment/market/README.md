# Market pay import (ASM-013)

This imports the customer's own salary survey, maps it to their job profiles, and compares each pay range midpoint to the market median.

```
python3 assessment/market/market.py survey.csv profiles.csv ranges.csv OUT [--mapping mapping.csv]
```

- **Matching.** A mapping file (job_profile to survey_job_code) wins. Without one, a profile matches a survey job by its normalised title ("Sr" counts as "Senior"). Unmatched profiles are listed with the reason, and so are unmatched survey rows.
- **Comparison.** For each matched profile, the range midpoint for its grade is divided by the survey P50:
  - **Competitive:** within the tolerance.
  - **Below market** or **above market:** outside it.
  - **Not compared:** no range for the grade, a currency mismatch, or a missing median.
- **Tolerance.** It comes from benchmark library entry `BM-MKT-01` (10%, practice). The output cites the entry and the library version.
- **Licensing.** Survey data is licensed to the customer. Keep real surveys and their outputs in the private snapshot store (`assessment/snapshots/`), never in this repository.

`sample/` holds a synthetic survey, profiles, mapping and ranges, and `sample/out/market.md` is the report built from them.
