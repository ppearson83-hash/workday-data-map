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
| `backup` | a successful backup was taken in the last 26 hours | `gate.py --record-backup`, or the restore drill |
| `restore_drill` | a restore drill passed in the last 30 days | `restore_drill.py` |
| `secret_key` | a scan in the last 7 days found no service-role key in the front end or agent configs | `gate.py` |
| `read_log` | every read policy on pay, bank, ID and special-category data calls the SEC-008 read logger | the database itself |

The owner, region, DPA, MFA and environment checks are dated attestations: the gate records who said so and when,
not proof. The restore drill is the proof that backups work.

## Running it

```
# as the database owner
python3 security/gate/restore_drill.py --db <db>                    # dump, restore to a scratch database, compare
python3 security/gate/restore_drill.py --db <db> --dump nightly.dump # restore the backup job's own dump instead
python3 security/gate/gate.py --db <db> --record-backup pitr --taken-at 2026-12-04T02:00:00Z
python3 security/gate/gate.py --db <db>                              # scan, then print every check; exit 1 on a fail
```

The drill restores into a new scratch database and passes only if every table has the same number of rows and the
restored audit chain (SEC-007) verifies end to end and still holds the source's head hash. It records counts and
hashes, never rows, and drops the scratch database.

Then the owner sets the attestations and the tier in one statement. The database refuses it, naming each failing
check, until all pass:

```sql
update environment_gate set name = 'acme-prod', owner_name = '...', owner_role = 'Head of IT',
  data_region = 'eu-west-2', dpa_signed_on = date '2026-11-20', admin_mfa_reviewed_on = current_date,
  lower_envs_synthetic_on = current_date, tier = 'production';
```

A production database whose evidence goes stale stays production (demoting it would not move any data), but
`gate.py` fails, so run it on a schedule and send the failure to the owner.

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
