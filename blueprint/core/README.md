# blueprint/core

The shared core schema (HR-001): person, organisation, company, employment, the bitemporal assignment, the event log, processes and the outbox. HR, Finance and PSA load on top of it.

- `design.md`: every shared table with its owner area, the rules, and what each area does next.
- `migrations/`: the canonical definition, applied in order by `migrate.sh`.
- `seed.sh`, `seed/`: a fictional 209-person demo organisation and its expected row counts.
- `tests/`: migrations, seed, constraint and as-of tests (`PGHOST=... python -m pytest blueprint/core/tests -q`).

CI: `.github/workflows/blueprint-schemas.yml` migrates twice, seeds, runs the tests, then runs the collision check with the core as a fourth area.
