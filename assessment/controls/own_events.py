#!/usr/bin/env python3
"""Export this system's own completed approval events as a capture file for the controls pack (PSA-004).

Writes <out_dir>/approval_events.csv, one row per approved or billed time entry, read by check CTL-BP-04d:
how it was approved (a named person, a named and versioned rule, or neither) and whether it is a money event
(billable time). Entries routed by PSA-004 carry their decision in psa.time_approval; older entries fall back to the
timesheet's approver.

usage: own_events.py <out_dir> [psql args...]     e.g. own_events.py /tmp/capture -d mydb
The file holds ids, not names. It describes one database, so keep it with that database's private captures.
"""
import os
import subprocess
import sys

COLUMNS = ["bp_id", "bp_name", "event_ref", "completed_on", "money", "approved_by_kind", "approver_ref", "rule_id",
           "rule_version"]
QUERY = """
select 'psa_time_approval' as bp_id, 'Approve Project Time' as bp_name, e.id as event_ref,
       coalesce(a.decided_at, t.approved_at, e.updated_at)::date as completed_on,
       case when e.is_billable then 'Y' else 'N' end as money,
       case when a.outcome = 'rule_approved' and a.rule_id is not null and a.rule_version is not null then 'rule'
            when a.outcome = 'person_approved' and a.decided_by is not null then 'person'
            when a.time_entry_id is null and t.approved_by_person_id is not null then 'person'
            else 'none' end as approved_by_kind,
       case when a.outcome = 'person_approved' then a.decided_by
            when a.time_entry_id is null then t.approved_by_person_id end as approver_ref,
       case when a.outcome = 'rule_approved' then a.rule_id end as rule_id,
       case when a.outcome = 'rule_approved' then a.rule_version end as rule_version
from psa.time_entry e
left join psa.time_approval a on a.time_entry_id = e.id
left join psa.timesheet t on t.id = e.timesheet_id
where e.status in ('approved', 'billed')
order by completed_on, event_ref
"""


def export(out_dir, psql_args):
    os.makedirs(out_dir, exist_ok=True)
    sql = f"copy ({QUERY}) to stdout with (format csv, header true)"
    out = subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", *psql_args, "-c", sql],
                         capture_output=True, text=True, check=True).stdout
    assert out.splitlines()[0].split(",") == COLUMNS, out.splitlines()[:1]
    path = os.path.join(out_dir, "approval_events.csv")
    with open(path, "w") as fh:
        fh.write(out)
    return path


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    print(export(sys.argv[1], sys.argv[2:]))
