# Blueprint schema check (HR-020)

Applies `blueprint/hr`, `blueprint/finance` and `blueprint/psa` `schema.sql` to an empty Postgres, alone and together, and lists every name that clashes.

```
blueprint/check/run.sh
```

With Docker, this starts `pgvector/pgvector:0.8.0-pg16` (plain Postgres 16 plus pgvector, the image CI uses), runs the check and stops the container. To use a Postgres you already have, set `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD` first; the user needs to create databases, and the server needs the extensions the files ask for (btree_gist, pgcrypto, vector). It needs the `psql` client and Python 3, nothing else.

| File | What it is |
|---|---|
| `check_schemas.py` | The check. Three runs: each file alone, all three in one database as written, and each file in its own Postgres schema so the catalogs can be compared. |
| `collisions.md`, `collisions.json` | The generated report: pass or first failing statement per file, the first failure of the combined run, every clashing table, view, index, sequence, type, function and foreign key name with each side's columns, and the synonym groups. Committed; CI fails if it is out of date. |
| `collision_baseline.txt` | Known collisions, one `kind:name` per line. CI fails on a collision not listed here and on a listed one that no longer collides, so it can only shrink. HR-001 resolves them. |
| `synonyms.csv` | The same concept under different names (person, party, worker; bp_task, approval_task; ...). Each name must exist in its area, or the check fails. |

CI: `.github/workflows/blueprint-schemas.yml` runs on every change under `blueprint/`. It also proves the guard works by adding a duplicate table to HR and PSA (must fail) and a fake baseline entry (must fail).

To accept a new collision on purpose, add it to `collision_baseline.txt` with a reason in a comment. To resolve one, change the schemas and delete its line.
