# Exit runbook (SEC-015)

The customer can leave with everything, in open formats, and run it on plain PostgreSQL without us and without the
hosting platform. This page is the procedure. A weekly job (`.github/workflows/exit-drill.yml`) runs it end to end on
a stock PostgreSQL server, so the procedure is tested, not promised.

## What you are entitled to take

- **Your data is yours.** Every row the system holds for you is in the export below. Nothing is held back and no fee
  or notice period is attached to taking it.
- **The code is open.** The code and documents written in this project are under the Apache License, Version 2.0
  (`LICENSE`): you may run, change and host them yourself, for any purpose, for good. That covers everything the
  restored system needs: the migrations (`blueprint/`), the apps (`apps/`), the tools (`mcp/`), and this export.
- **What the licence does not cover.** `NOTICE` lists material derived from Workday's own material (the catalogue
  exports and data built from them, knowledge base snapshots, field lists). It stays under Workday's terms and is not
  cleared for commercial use. None of it is needed to restore or run your data: the exported schemas and rows are
  this project's own design and your own records.
- **No lock-in by format.** The export is a plain SQL dump, Parquet files and JSON. All three are read by free tools.

## 1. Export: one command

Run as the database owner, from a checkout of this repository, with the PostgreSQL 16 client tools and the Python
packages in `requirements.lock`:

```
python3 security/exit/export.py --db "<connection to the hosted database>" --out /exports
```

It writes a new folder `/exports/<database>-<UTC time>/`:

| File | What it is |
|---|---|
| `dump.sql` | A plain `pg_dump` of every application schema: tables, rows, functions, row security, grants. No owners. |
| `roles.sql` | The group roles those grants name (`core_app`, `core_auditor` and so on), with no login and no password. |
| `parquet/<schema>.<table>.parquet` | Every table, one file each, for analysis tools. Every column is text exactly as PostgreSQL prints it; an empty value and a missing value stay distinct. |
| `manifest.json` | Every table with its group (event log, audit, policy, documents, projection), row count and a SHA-256 of its content and of its Parquet file; the checksums of `dump.sql` and `roles.sql`; the audit chain head; the extensions installed. |

Everything is read in one snapshot, so the manifest describes exactly what the dump holds. The table list comes from
the database catalogue, not from a list we maintain: a new table is exported the day it exists.

What is covered: the event log (`event_log`), every projection (person, employment, position, pay, leave and the
rest), documents, the policy tables (rules, autonomy policy, role grants, sensitivity catalogue), and the audit logs
(`sod_audit`, `read_log`, the erasure register), in every application schema present (core, and finance or PSA where
installed).

What is not in it, and why:

- **Sign-in accounts.** They live with the identity provider, not in these schemas. See step 4.
- **The hosting platform's own schemas** (`auth`, `storage`, `realtime` and similar). Nothing in the application
  reads them.
- **Secrets held outside the database.** Database passwords and API keys are never exported. Three secrets are
  stored in tables, are application data and are exported with them: `audit_salt` (the per-row salts of the audit
  chain), `aggregate_noise_key.key` (the key that seeds the noise on suppressed report figures) and
  `bank_change_request.code_hash` (hashes of one-time confirmation codes). Treat the export with the same care as
  the database.

The export folder and every file in it are created readable by the user who ran the export only (folders `0700`,
files `0600`), whatever that user's umask. Keep it that way when you copy it.

Treat an export like a backup: store it encrypted, and keep it no longer than a backup.

## 2. Restore on a clean machine

You need PostgreSQL 16 from the standard packages (Debian, Ubuntu, the official Docker image, any managed PostgreSQL).
No extension beyond those that ship with PostgreSQL is needed.

```
psql -d postgres -f /exports/<folder>/roles.sql
createdb -T template0 -E UTF8 hr
psql -d hr -c 'create extension if not exists btree_gist'     # and any other extension manifest.json lists
psql -d hr -v ON_ERROR_STOP=1 -f /exports/<folder>/dump.sql
psql -d hr -c 'revoke temporary on database hr from public'
```

`manifest.json` lists the extensions under `extensions`. Each one the core uses ships with PostgreSQL (contrib). If
your installation added another (for example `vector` for a search index), install that package on the new server
first; the check below tells you which.

## 3. Check the restore

The same check the weekly job runs. It does steps 2 and 3 itself in a new database, so you can run it before the
real restore to prove the export is good:

```
python3 security/exit/restore_check.py --export /exports/<folder> --server "<connection to the new server>" --leak-suite
```

It passes only if:

1. every file matches the checksum in the manifest;
2. the dump loads with stock extensions only, with no error;
3. the restored database has exactly the tables in the manifest, each with the same row count and the same content
   checksum;
4. the audit chain verifies end to end and ends at the head the manifest recorded (`security/audit/verify_chain.py`);
5. smoke tests pass: a signed-in person reads their own record through the application role and nobody else's pay;
6. with `--leak-suite`, the access leak suite (`blueprint/core/tests/test_access.py`, SEC-005) passes on the restored
   copy: row security came across intact.

It refuses to run against a server that carries the hosting platform's roles, since passing there proves nothing.
Add `--keep` to keep the restored database.

To rehearse the whole thing from this repository with seeded, invented data:
`PGHOST=... PGUSER=... security/exit/drill.sh`.

## 4. Bring it into service

1. **Logins.** `roles.sql` creates group roles only. Create one login per service and grant it the group it needs,
   and nothing else. For a web app: `create role hr_web login password '...'; grant core_app to hr_web;`. Never run
   an app as the database owner: the owner bypasses nothing by default (row security is forced), but it can change
   the rules.
2. **Sign-in.** The database knows who is asking from the claim the server sets for each transaction
   (`request.jwt.claims`, whose `sub` is matched to `person.auth_user_id`; `core_person_id()` reads it). Point your
   identity provider (any OpenID Connect provider) at the app, and for each person store the provider's subject id
   in `person.auth_user_id` through the owner. The hosting platform's account table does not need migrating; people
   sign in again once. The leave app's own sign-in is a demo by work email and is not for production.
3. **Apps.** Each app is a Node server that needs only a PostgreSQL URL, for example
   `LEAVE_DATABASE_URL=postgres://hr_web:...@host:5432/hr node apps/leave/server.mjs` (`apps/leave/README.md`).
4. **Scheduled jobs.** The jobs in `blueprint/core/jobs/` are shell scripts that take a database URL for a service
   login. Run them from cron or any scheduler (`blueprint/core/jobs/README.md`).
5. **Backups and the production gate.** Set up backups on the new host and record the evidence
   (`docs/PRODUCTION_GATE.md`) before real people use it.
6. **Upgrades.** `blueprint/core/migrate.sh` applies later migrations to the restored database as it would to the
   hosted one; the applied-migration table comes across in the dump.

## 5. Erasure and old exports

The export reads the live tables. A person erased before the export (SEC-011,
`docs/decisions/SEC-011-erasure-and-retention.md`) is as absent from every file as from the database: the values are
gone and only the audit chain's digests remain. `security/tests/test_exit_export.py` plants a person, erases them,
exports, and searches every file for their name.

An export taken **before** an erasure still holds that person. Do not restore an old export into service without
re-applying the erasure register (`erasure_register`) from the newest copy, and delete exports on the same schedule
as backups (`security/privacy/retention.csv`).

## What is tested, and what is not

Tested weekly and on every change to the export, the leak suite, the chain verifier or a core migration: export of
a seeded core database; restore on the runner's stock PostgreSQL 16; table set, row counts and content checksums;
chain head; smoke tests; the leak suite on the restored copy; that an altered or incomplete export fails; that an
erased person is in no file.

Not tested here:

- the finance and PSA schemas in the drill (the export takes every schema present; the drill builds the core only);
- moving the web apps and the public site off their current hosts (step 4 is written from how they run locally);
- re-linking a real identity provider;
- an export of a database at production size (the Parquet step reads one table at a time, but has not been timed
  beyond the seed).
