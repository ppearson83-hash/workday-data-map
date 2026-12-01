# Blueprint schema check (HR-020)

Applies the shared core (`blueprint/core/migrations`, HR-001) and then `blueprint/hr`, `blueprint/finance` and `blueprint/psa` `schema.sql` to an empty Postgres, each area on the core and all together, and lists every name that clashes. The core counts as a fourth area, so an area that redefines a core table is a collision (`table:org_unit@core,psa`).

```
blueprint/check/run.sh
```

With Docker, this starts `pgvector/pgvector:0.8.0-pg16` (plain Postgres 16 plus pgvector, the image CI uses), runs the check and stops the container. To use a Postgres you already have, set `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD` first; the user needs to create databases, and the server needs the extensions the files ask for (btree_gist, pgcrypto, vector). It needs the `psql` client and Python 3, nothing else.

| File | What it is |
|---|---|
| `check_schemas.py` | The check. Three runs: the core alone and the core plus each file, the core and all three in one database as written, and the core and each file in its own Postgres schema (areas see the core through their search_path) so the catalogs can be compared. |
| `collisions.md`, `collisions.json` | The generated report: pass or first failing statement per file, the first failure of the combined run, every clashing table, view, index, sequence, type and function name with each side's columns and the foreign keys pointing at each clashing table, and the synonym groups. Foreign key names are not compared: Postgres keeps them unique per table, not per schema, so they cannot clash. Committed; CI fails if it is out of date. |
| `collision_baseline.txt` | Known collisions, one `kind:name@areas` per line (for example `table:company@finance,psa`); a third area joining a clash counts as new. CI fails on a collision not listed here and on a listed one that no longer collides, so it shrinks as clashes are fixed; adding a line is a visible, reviewable change. Empty since HR-001 moved the five original clashes into the core. |
| `synonyms.csv` | The same concept under different names (person, party, worker; bp_task, approval_task; ...), with a `core` column. Each name must exist in its area, or the check fails. |

CI: `.github/workflows/blueprint-schemas.yml` runs on every change under `blueprint/`. It also proves the guard works by adding a duplicate table to HR and PSA (must fail) and a fake baseline entry (must fail).

To accept a new collision on purpose, add it to `collision_baseline.txt` with a reason in a comment. To resolve one, change the schemas and delete its line.

Notes:
- Indexes and sequences on a clashing table are not listed separately while that table clashes. If a clash is resolved by renaming one table, its explicitly named indexes can then show up as new collisions.
- The check also fails if a file creates objects outside its own schema (for example `public.x`), or if the together run fails on a name the comparison did not report.
- Line numbers come from psql and point at the line where the failing statement ends.
- The sandbox used to build this had no pgvector, so it was tested with HR's `vector(1536)` swapped for `real[]` (`--schema-dir`). The committed report matches CI today because no clashing table has a vector column; if one ever does, regenerate the report with the real image.
- `data/manifest.json` hashes `blueprint/` for the Blueprint tab but leaves out `blueprint/check/`, so changing the report or baseline does not need a pipeline rebuild.
