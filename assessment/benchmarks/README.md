# Benchmark library (ASM-007)

`library.json` is the versioned source of every threshold the assessment checks use. Each entry has:

- `type`: benchmark, regulation, framework, practice or heuristic (the catalogue's `threshold_basis`, normalised in `catalogue_basis.csv`)
- `citation`: where the number comes from
- `thresholds`: the exact values a check uses (`green_max`, `amber_max` and any numeric param)
- `population`: the organisations it was drawn from (`org_size_min`, `org_size_max`, `sector`, `region`, `year`)

Each check in `assessment/packs/*.json` points at its entry with `basis_ref`.

```
python3 assessment/benchmarks/library.py validate   # exit 1 if any threshold is uncited or differs from the library
python3 assessment/benchmarks/library.py report     # how many built and catalogue checks rest on each basis type
```

Both engines stamp each run with `library_version`. They also give every finding its entry, citation and population, plus a `size_fit` flag: `fits`, `outside` or `unknown` (the controls capture has no headcount). When an organisation falls outside the population a threshold was drawn from, the report says to read that finding as indicative.

To change a threshold, edit the entry and the check together, then bump `version`. `validate` fails if the two disagree.
