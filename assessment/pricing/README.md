# Finding costs and verdicts (ASM-022)

```
python3 assessment/pricing/price.py results.json extract.tsv > pricing.md                 # or --format html / json
```

Each red or amber people-side finding gets:

- **A verdict.** Fix in Workday by configuration, fix only with partner or specialist work, or cannot be fixed without leaving Workday. A *leave* verdict needs `verdict_evidence` in `library.json` (what Workday cannot do, and where that is shown). Without it, the verdict falls back to fix by configuration and says so. Each finding also names the free-system module that would fix it, because the assessment is the front door (owner decision assessment#2).
- **A yearly money range** with its rule, formula and inputs, or *not priced* with the reason. Inputs are only group sums and counts over at least 5 people, so no figure is one person's pay. No estimate is expressed as posts or people to remove.
- **Whether it counts in the total.** An estimate is shown but left out of the roll-up when its pricing rule is a heuristic, when the finding's threshold is a heuristic, or when the finding's benchmark does not fit the organisation's size. The roll-up says how much was left out.

Each figure is split into *staying* (money spent every year while nothing changes, such as pay above the range) and *fixing* (the yearly cost of the fix, such as pay lifts). The roll-up totals the two apart, so a fix is never read as a saving. It also shows how much of the staying cost only leaving would stop. A finding that prices the same money as another (`overlaps`) is shown but left out of the total, and so is a context-only figure such as manager share of pay. When managers of one and narrow spans are both shown, they price disjoint groups, so their published sums never overlap.

**Pay.** The extract carries base pay only. The owner's pay transparency decision (hr#3) defines pay as base plus variable pay and benefits in kind, so every pay figure here is a lower bound. The high end of each range adds employer on-costs of 25%. That is an allowance: UK employer NI is 15% and the employer pension minimum is 3%, and other countries differ.

**Rules.** Rules and parameters are in `library.json`, which is versioned. Rerunning on the same extract, results and library version gives the same figures. Pay above the band is priced once, on ASM-RW-02, and not again on ASM-RW-01. The pay range is solved per worker from compa-ratio and range penetration, so no range table is needed.

`sample/` has the output for the synthetic tenant.
