# Operation to table map (MAP-005)

`pipeline/op_table_map.py` (run by `pipeline/run.sh` right after `pipeline/apis.py`) links each of the 3,362
catalog API operations to the tables it reads or writes, and lists the rest as a worklist.

| File | One row per | Columns |
|---|---|---|
| `data/op_table_map.parquet` | operation, table, access and origin | `name` (key of `data/apis.parquet`), `kb_op_id`, `segment`, `area`, `table_name`, `access` (read, write), `kb` (psa, finance, hr, catalog), `match_method`, `score`, `source`, `confidence` |
| `data/op_unmapped.parquet` | operation with no link | `name`, `segment`, `area`, `verb`, `object`, `read_only`, `reason`, `candidate_table`, `candidate_score` |

Every operation is in exactly one of the two files. `data/apis.parquet` keeps its columns, but `tables`,
`table_match`, `source` and `confidence` now come from this map, so the explorer, the MCP bundle and the
coverage scorecard all read the same links.

## Where a link comes from

An operation that a knowledge base links keeps only its knowledge base links. The name match is the fallback
for operations no knowledge base covers.

| match_method | Origin | source, confidence | access |
|---|---|---|---|
| `kb_psa` | `psa-kb/apis/op_table_map.csv` | the operation's row in `psa-kb/apis/operations.csv` (public_api_directory) | as the KB states it |
| `kb_finance` | `finance-kb/apis/op_table_map.csv` | public_api_directory, medium (its text is `public_api_directory+inferred`) | as the KB states it |
| `kb_hr_bp` | `hr-kb/data/bp_op_links.csv` rows with status `exact_*`, joined to the process's tables in the hr-kb crosswalk (facet `data`) | workday_docs, medium | the process's own read or write of that table, capped at read for a read-only operation; write wins when two processes disagree |
| `name_exact` | the whole object in the operation name is a table name | inferred, medium | read for read-only operations, else write |
| `name_partial` | part of the object names a table, and only noise words were dropped | inferred, low | as above |

The HR knowledge base has no direct operation to table map, so an HR operation inherits the tables of the
process whose documentation names it.

`score` is 1.0 for a knowledge base link and a whole-object name match. For a partial match it is the share of
the object's words the table name keeps.

A partial name match is kept only when the words it drops do not change the object:

- leading words may be dropped when the table name keeps two or more words (`staffing supervisory organization`
  to `supervisory_organization`), or when they are verbs or noise (`basic gift` to `gift`);
- trailing words may be dropped only when they are noise such as `event`, `entry`, `additional data` or
  `without dependencies` (`edit notice periods event` to `notice_period`).

Anything else (`journey categories` to `journey`, `veteran status` to `status`) is a child object the old match
got wrong, so it goes to the worklist as `weak_name_match` with its candidate table for a person to confirm.

## Measured precision

`pipeline/review/op_table_inferred_sample.csv` is a sample of 50 inferred links (seed 2026), each checked by hand
against the operation's name and the table's business object, with a `correct` column and a note on each miss.

- Overall: 45 of 50 correct, **90%** precision.
- `name_exact`: 22 of 22 correct.
- `name_partial`: 23 of 28 correct (82%). The misses are a qualified object mapped to its generic parent
  (Withholding Tax Code to `tax_code`, Purchase Item Request Type to `request_type`).

A first pass that kept every partial match (the old `pipeline/apis.py` rule) scored 30 of 50 on a sample drawn
the same way, which is why weak matches now go to the worklist instead.

## Before and after

| | Before (name match only) | After |
|---|---|---|
| Operations with a table link | 1,905 (57%), all inferred | 1,072 (32%): 700 from a knowledge base, 446 by name |
| Operations on the worklist | not listed | 2,290 (1,372 with no table name, 918 weak candidates) |
| Links with a documented source | 0 | 1,320 of 1,766 |

The explorer's Coverage tab lists the worklist by segment, with counts that add up to the total.
