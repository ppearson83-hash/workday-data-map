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
| ORG-01 narrow spans | Managers in this organisation, the manager included, who have 1 or 2 direct reports. It runs ASM-ORG-01's own SQL. |
| ORG-05 vacancy load | Marked not assessable until a positions extract (staffing status, vacated date) is added. |
| DQ-02 missing data | People missing a mandatory field. It runs ASM-DQ-01's own SQL: gender, grade, grade profile, rating, compa-ratio. Cost centre is not in the extract. |

A sheet covers only the manager's own organisation: the manager and everyone below them. Spans are taken from the whole extract. For the top manager, the organisation is the whole extract, so their numbers equal the leadership pack run. A test checks this.

Sheets show counts only: no pay, and no names or ids of reports. A per-field count of 1 or 2 shows as "fewer than 3". An organisation under 5 people gets no band and no missing-data split, because either could point at one person.

Managers named in the extract but missing from it get no sheet. `leadership.json` counts them. Every line says what was found, why it matters, what to do, and who can fix it. Who can fix it comes from the map (ASM-021, `assessment/attribution/roles.json`): the groups that may change the organisation structure for ORG-01, and for DQ-02 the role that may edit each missing field, marked inferred where the map is. It never falls back to the manager. When the extract carries `project_span`, ORG-01 also shows the manager's project span and combined span. Pass `--annotations annotations.json` to show a team's annotation on its own sheet.

`board_pack_allowed(out, today)` returns false until every manager's sheet is issued and the issue date has passed. It also returns false if the issue record comes from a different run. The board pack (ASM-010) does not exist yet. It must call this and stop when it returns false. A rerun keeps the earlier issue dates in `issued.json` history.

ORG-05 stays not assessable until a positions extract is added.

The `sample/` folder has one sheet from the synthetic tenant.
