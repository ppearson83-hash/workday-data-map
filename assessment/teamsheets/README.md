# Team sheets (ASM-020)

One page per manager, from the same extract and rules as the leadership output.

```
python3 assessment/synthetic.py > extract.tsv
python3 assessment/teamsheets/sheets.py extract.tsv out --as-of 2026-12-01 --issue-on 2026-12-03
```

Writes:

- `out/leadership.json`: every manager's numbers in one table
- `out/sheets/<manager>.{md,html,json}`: one sheet per manager, cut from that table, so every number matches the leadership output
- `out/issued.json`: the date each sheet was issued

Each sheet has three lines:

| Line | What it shows |
|---|---|
| ORG-01 narrow spans | Managers below this manager who have 1 or 2 direct reports. The bands come from ASM-ORG-01. |
| ORG-05 vacancy load | Marked not assessable until a positions extract (staffing status, vacated date) is added. |
| DQ-02 missing data | People missing gender, location, job profile or grade. The bands come from ASM-DQ-01. Cost centre is not in the extract. |

A sheet covers only the manager's own organisation (everyone below them). It shows counts only: no pay, and no names or ids of reports. Every line says what was found, why it matters, what to do, and who can fix it. Until ASM-021 works out who that is, each line says "owner not yet determined" and never falls back to the manager.

`board_pack_allowed(out, today)` blocks the board pack (ASM-010) until every manager's sheet has been issued, so managers see their own numbers before the board does.

The `sample/` folder has one sheet from the synthetic tenant.
