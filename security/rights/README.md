# Rights to publish (SEC-019)

The repository is public and the map is served to any AI client, so every file in it is published. This register
records, for each source and each group of files, where it came from, how it was obtained, the terms relied on, and
the decision to publish, rewrite or withdraw it, with its status for commercial use.

| File | What it holds |
|---|---|
| `register.csv` | One row per source (`kind=source`, `patterns` is a regular expression over the source names and link hosts that kb/, blueprint/ and data/ use) and per file group (`kind=files`, `patterns` are `;`-separated globs over repository paths, or `@file.txt` for one glob per line). When several file rows match, any row wins over the catch-all `F-OURS` |
| `data_files.txt` | F-DATA's list of published data products, one glob per line, so threads adding a product touch one line each |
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
- `private`: kept in the private project store and never in the repository (SEC-039). Unlike a withdrawn file, its
  name and hash may be recorded (pipeline/source/SOURCES.json, data/manifest.json) so a build can prove what it read.
  The raw Workday catalog and operations exports are in this group since SEC-035.

`commercial_use` is `cleared` only for rows whose `terms` are an open source licence: our own work (Apache License
2.0, owner decision 2026-12-02) and third-party open source (MIT). Everything copied or derived from Workday material
stays `not-cleared` or `unknown` until `signoff.json` is filled in; the README and NOTICE say so, and the check fails
if either stops saying it. NOTICE lists the folders the Apache licence does not cover.

`owner` is a role (the repository owner) and `review_by` is the date the row is looked at again. A past date is a
warning, not a failure, so CI does not go red on a calendar day.

## What the check fails on

- a tracked file no `files` row covers (the catch-all `F-OURS` covers our own files);
- a LICENSE that is not the Apache License 2.0;
- a file the public site serves (pipeline/publish.json), mcp/data/map.json.gz or anything under pipeline/source/ that
  only the catch-all row `F-OURS` covers: a new data product or source export needs its own row and decision;
- a SOURCES.json entry, a source value (CSV and parquet source columns, JSON `source`/`sources`) or a link host in
  kb/, blueprint/ or the published data/ with no `source` row (a knowledge base that cites a course manual needs
  `S-EDU`; the free-text citations in data/health_checks.parquet map to `S-CITATIONS` as a whole);
- a file (tracked, or new and not ignored) that matches a `withdraw` row, or a published file that holds the name of
  a withdrawn tenant export. Cell-level scanning of the published output for tenant data is SEC-003's
  `pipeline/scan_public.py`;
- a file (tracked, or new and not ignored) that matches a `private` row, has a private export's file name in any
  folder or case, or has the size and sha256 SOURCES.json records for a raw export (the raw source exports belong in
  the private project store). Every SOURCES.json entry must be covered by a `private` row;
- a CSV or JSON file anywhere whose source column names a Workday source but that only `F-OURS` covers (add it to
  `F-WORKDAY-DERIVED`, `F-WORKDAY-SCHEMAS` or a row of its own);
- a row whose patterns do not compile, or a missing duckdb (needed to scan the published parquet files);
- an open row (pending, unknown, or terms not confirmed) without an owner and a review date;
- a row cleared for commercial use, or a README or NOTICE that drops "not cleared for commercial use", before the
  sign-off.

## Adding something

- A new data product built by pipeline/run.sh: add `data/<name>.*` to `data_files.txt`.
- A new source name or linked host: add it to the `patterns` of the source row it comes from, or add a row.
- A new raw export: its own `files` row, `private` (it lives in the private project store and is named with its hash
  in pipeline/source/SOURCES.json).

## Open items for the owner

- The raw Workday exports `workday_core_catalog.xlsx` and `workday_api_operations.csv` left the repository in SEC-035
  and are `private` (SEC-039). Older commits still hold them until the history purge (SEC-036).
- Catalog descriptions (MAP-032): the published data carries our own column summaries built from names and keys
  (`pipeline/summaries.py`); `pipeline/catalog_text.py` and `tests/test_catalog_text.py` fail CI if a catalog sentence
  reaches a published file (checked against `pipeline/catalog_text_hashes.txt`, digests only). Workday's text stays in
  the private store. The KB snapshots in the repository (`F-KB-SNAPSHOT`) still copy those descriptions (MAP-033).
- Pending rights decisions: catalog descriptions in the KB snapshots (`F-KB-SNAPSHOT`), Workday schema slices
  (`F-WORKDAY-SCHEMAS`), demo tenant data and its derived files (`S-TENANT`, `F-TENANT-DERIVED`, `F-TENANT-SAMPLES`;
  the 2026-12-02 public decision settled privacy, not redistribution), and the third-party schema repositories
  (`S-GH-3P`).
- The sign-off itself.
