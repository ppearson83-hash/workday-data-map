# Rights to publish (SEC-019)

The repository is public and the map is served to any AI client, so every file in it is published. This register
records, for each source and each group of files, where it came from, how it was obtained, the terms relied on, and
the decision to publish, rewrite or withdraw it, with its status for commercial use.

| File | What it holds |
|---|---|
| `register.csv` | One row per source (`kind=source`, `patterns` is a regular expression over the source names and link hosts the knowledge bases use) and per file group (`kind=files`, `patterns` are `;`-separated globs over repository paths) |
| `signoff.json` | The legal sign-off: the name, role and date of a person with legal authority, recorded in a reviewed pull request. Empty today |
| `check_rights.py` | The check (`python3 security/rights/check_rights.py`), also run by `security/tests/test_rights.py` in CI |

## Decisions

- `publish`: kept as it is. Facts and names (tables, fields, operations, which business processes exist) and links.
- `rewrite`: facts only, in our own words, with a link; no passage copied. Workday documentation and course
  manuals are in this group.
- `withdraw`: must not be in the repository or the published output. The raw tenant security and setup exports
  (domain permissions, business process policies, security groups) are in this group and live only in the private
  project store.
- `pending`: no decision yet. The row names an owner and a review date.

`commercial_use` is `not-cleared` or `unknown` everywhere except third-party open source until `signoff.json` is
filled in; the README and NOTICE say so, and the check fails if either stops saying it. The project's own work is
under the Apache License 2.0 (LICENSE, owner decision 2026-12-02); NOTICE says which parts that does not cover.

## What the check fails on

- a tracked file no `files` row covers (the catch-all `F-OURS` covers our own files);
- a LICENSE that is not the Apache License 2.0;
- a file the public site serves (pipeline/publish.json), mcp/data/map.json.gz or anything under pipeline/source/ that
  only the catch-all row `F-OURS` covers: a new data product or source export needs its own row and decision;
- a SOURCES.json entry, a KB `source` value or a KB link host with no `source` row (a knowledge base that cites a
  course manual needs `S-EDU`);
- a tracked file that matches a `withdraw` row;
- an open row (pending, unknown, or terms not confirmed) without an owner and a review date;
- a row cleared for commercial use, or a README or NOTICE that drops "not cleared for commercial use", before the
  sign-off.

## Open items for the owner

- The raw Workday exports `pipeline/source/workday_core_catalog.xlsx` and `workday_api_operations.csv` are in the
  public repository, and the right to redistribute them is not confirmed (`S-CATALOG`, `S-MCP-TOOLS`). Legal review
  decides publish or withdraw; withdrawing also needs the files removed from git history.
- The sign-off itself.
