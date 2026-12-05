# Production gate (SEC-014)

No real personal data goes into a database until it has backups, a restore that has been tested, separate
environments and a named owner. The database enforces this: `environment_gate.tier` cannot be set to `production`
while any check fails (core migration `0061_production_gate.sql`).

## The checks

| Check | Passes when | Recorded by |
|---|---|---|
| `owner` | a named owner and their role are set | the owner, in `environment_gate` |
| `region` | the data region is named | the owner |
| `dpa` | the data processing agreement with the host has a signed date | the owner |
| `admin_mfa` | every admin of the hosting account was checked for MFA in the last 90 days | the owner |
| `separate_environments` | it was confirmed in the last 90 days that development and test hold no production data | the owner |
| `backup` | a backup that was kept (a provider backup id, or a dump file with its sha256, row counts and chain head) was taken in the last 26 hours | `gate.py --record-backup pitr`, or `restore_drill.py --out` |
| `restore_drill` | a drill of a recorded dump passed in the last 30 days (a provider backup cannot be drilled here, so take a dump monthly too) | `restore_drill.py` |
| `secret_key` | the latest scan, in the last 7 days, found no secret key in the front end or agent configs | `gate.py` |
| `read_log` | every read policy on pay, bank, ID and special-category data calls the SEC-008 read logger, and those tables have row security on | the database itself |
| `evidence_intact` | every evidence row matches the `gate.evidence` event that put it in the audit chain | the database itself |

The owner, region, DPA, MFA and environment checks are dated attestations: the gate records who said so and when,
not proof. The restore drill is the proof that backups work. The database stamps each evidence row with the login and
the time (a backup keeps the time it was taken, never in the future) and writes it to the audit chain.

## Running it

```
# as the database owner; <db> is a name, a URI or key=value pairs (the password goes through the environment)
python3 security/gate/restore_drill.py --db <db> --out /backups/acme   # take a backup and keep it, then drill it
python3 security/gate/restore_drill.py --db <db> --dump /backups/acme/acme-20261204T020000Z.dump   # drill a kept backup
python3 security/gate/gate.py --db <db> --record-backup pitr --artifact <provider backup id> --taken-at 2026-12-04T02:00:00Z
python3 security/gate/gate.py --db <db>                                # scan, then print every check; exit 1 on a fail
```

The drill restores into a new scratch database on the same server and passes only if every table has the row count
recorded with that backup and the restored audit chain (SEC-007) verifies end to end and ends at the head recorded
with it. Keep `--out` somewhere that outlives the run: that file is the backup the check counts. It records counts
and hashes, never rows, and drops the scratch database. On Supabase, run `blueprint/core/supabase/setup.sql` after
the migrations so `service_role` cannot write the gate.

Then the owner sets the attestations and the tier in one statement. The database refuses it, naming each failing
check, until all pass:

```sql
update environment_gate set name = 'acme-prod', owner_name = '...', owner_role = 'Head of IT',
  data_region = 'eu-west-2', dpa_signed_on = date '2026-11-20', admin_mfa_reviewed_on = current_date,
  lower_envs_synthetic_on = current_date, tier = 'production';
```

A production database whose evidence goes stale stays production (demoting it would not move any data), but
`gate.py` fails, so run it on a schedule and send the failure to the owner. That scheduled run is set up with the
first production database, in a protected environment that holds its connection secret. While production, an
update that would break a passing attestation is refused.

The owner is the trust root: an owner who disables the triggers, adds a trigger of their own or writes the evidence
rows by hand (a backup can be dated in the past) can bypass the gate. The `evidence_intact` check
and the published audit chain head are what show it afterwards.

## The paid floor

Free plans are for pilots with synthetic data only (`blueprint/finance/cost_model/inputs.json`,
`unsuitable_for_production`): Supabase Free has no automatic backups and pauses idle projects.

The minimum for production, at the prices read on 2026-12-01 (check before buying):

| Item | Plan | Monthly |
|---|---|---|
| Database | Supabase Pro (`supabase_pro_base`; daily backups) | 25.00 USD |
| Hosting | Cloudflare Workers Paid (`cf_workers_paid_base`) | 5.00 USD |
| **Floor** | | **30.00 USD** |

Point-in-time recovery is an extra add-on and is not required: the gate accepts a nightly backup plus a monthly
restore drill. Usage beyond the included amounts (compute, disk, egress, requests) is in the cost model.
