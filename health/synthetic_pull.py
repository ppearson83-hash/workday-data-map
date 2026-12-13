#!/usr/bin/env python3
"""A synthetic connector pull for the health catalogue (TH-004). Stdlib only, no tenant data.

Writes what `assessment/connector` leaves after a pull (one JSONL file per WQL read, named as the connector names
them) and the read list, for three sources: active employees, terminated employees and Workday accounts. Every row
is clean except the planted findings in PLANTED, so a check reports exactly the planted number of failing rows and
every other check on these sources reports none. `tests/test_health_extract.py` scores it through health/extract.py.

  python3 health/synthetic_pull.py <out dir>      # <out>/extract/*.jsonl and <out>/reads.json
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from extract import extract_name  # noqa: E402

AS_OF = "2026-12-01"

# check id -> failing rows planted (every other check on these three sources must find none)
PLANTED = {
    "HC-D-014": 1,   # a US employee with no Form I-9
    "HC-D-030": 1,   # an employee with no pay group
    "HC-D-023": 2,   # expired certifications
    "HC-D-019": 1,   # a hire date in the future
    "HC-D-038": 1,   # still on leave two weeks after the estimated return
    "HC-C-001": 1,   # a terminated worker who still has an account
    "HC-D-017": 1,   # a terminated record past the retention period
    "HC-C-002": 1,   # an enabled implementer account
    "HC-I-006": 1,   # an integration system user allowed to sign on to the UI
    "HC-C-024": 1,   # a disabled account that still owns custom reports
    "HC-D-022": 1,   # still active more than 30 days after the contract end date (TH-019)
}
# TH-019: planted for the HR compliance slice (health/people_compliance.py), which reads the tenant's own field and
# source names from tenant settings; these are the invented names the test sets.
SLICE_SETTINGS = {"rtw_expiry_field": "rightToWorkExpirationDate", "dsr_source": "dataSubjectRequests",
                  "dsr_country_field": "requestCountry", "dsr_due_field": "dueDate", "dsr_open_field": "isOpen"}
SLICE_PLANTED = {"HC-D-014": {"United States of America": 1}, "HC-D-015": {"United Kingdom": 1, "France": 1},
                 "HC-D-016": {"Germany": 1}, "HC-D-017": {"United Kingdom": 1}, "HC-D-022": {"United Kingdom": 1}}
# TH-023: items due within 30 days of AS_OF, per (invented) manager. None of them is a finding yet.
DUE_SETTINGS = {"manager_field": "managerRef", "cert_source": "workerCertifications", "cert_expiry_field": "expiresOn",
                "cert_manager_field": "managerRef", "bp_step_source": "openBusinessProcessSteps", "bp_step_due_field": "ageingFrom",
                "bp_step_manager_field": "assigneeManagerRef", "delegation_source": "openDelegations",
                "delegation_start_field": "beginDate", "delegation_end_field": "endDate", "delegation_manager_field": "delegatorRef"}
DUE_PLANTED = {"HC-D-022": {"mgr-a": 1, "mgr-b": 1}, "HC-D-023": {"mgr-a": 2}, "HC-D-021": {"mgr-b": 1}, "HC-C-009": {"mgr-c": 1}}


def employee(i, **kw):
    r = {"workdayID": f"emp-{i:03d}", "workAddress_Country": "United Kingdom", "hasFormI_9": False,
         "hireDate": "2024-01-15", "originalHireDate": "2024-01-15", "continuousServiceDate": "2024-01-15",
         "gender": [{"id": "g1"}], "compensationGrade": [{"id": "gr1"}], "costCenter": [{"id": "cc1"}],
         "location": [{"id": "loc1"}], "jobProfile": [{"id": "jp1"}], "supervisoryOrganization": [{"id": "org1"}],
         "payRangePenetration": 0.5, "payGroup": [{"id": "pg1"}], "onLeave": False, "workerUsesTimeTracking": False,
         "workScheduleCalendars": [{"id": "ws1"}], "holidayCalendars": [{"id": "hc1"}],
         "allEligibleTimeOffPlansForWorker": [{"id": "to1"}], "lastPaymentDate": "2026-11-25",
         "compensationPlansEffective": [{"id": "cp1"}], "hasPaymentElectionsWithMoreThanOneBalanceOption": False,
         "age": 35, "expiredCertifications": [], "primaryHomeAddress": [{"id": "ad1"}], "FTE": 1,
         "scheduledWeeklyHours": 40, "timeType": [{"id": "tt1"}], "payRateType": [{"id": "pr1"}],
         "citizenshipStatusLocaleSensitive": [{"id": "cs1"}], "emergencyContacts": [{"id": "ec1"}],
         "backgroundCheck": [{"id": "bc1"}], "rightToWorkExpirationDate": "2028-06-30", "contractEndDate": None,
         "endEmploymentDate": None, "managerRef": [{"id": "mgr-a"}]}
    r.update(kw)
    return r


def us(i, **kw):
    """A US employee with the US-only fields filled in."""
    return employee(i, workAddress_Country="United States of America", hasFormI_9=True,
                    federalWithholdingCompany=[{"id": "co1"}], exempt=True, workerFederalWithholdingElection=[{"id": "w4"}],
                    workersCompensationCode=[{"id": "wc1"}], raceEthnicity=[{"id": "re1"}], **kw)


def active():
    rows = [employee(i) for i in range(1, 31)] + [us(i) for i in range(31, 41)]
    rows[30]["hasFormI_9"] = False                                        # HC-D-014
    rows[1]["payGroup"] = None                                            # HC-D-030
    rows[2]["expiredCertifications"] = [{"id": "cert1"}]                  # HC-D-023
    rows[3]["expiredCertifications"] = [{"id": "cert2"}]
    rows[4].update(hireDate="2027-01-04", originalHireDate="2027-01-04", continuousServiceDate="2027-01-04")  # HC-D-019
    rows[5].update(onLeave=True, firstDayOfLeave="2026-09-01", estimatedLastDayOfLeave="2026-10-01")  # HC-D-038
    rows[6]["rightToWorkExpirationDate"] = "2026-11-15"                   # HC-D-015 (slice)
    rows[7].update(workAddress_Country="France", rightToWorkExpirationDate="2026-10-01")  # HC-D-015 (slice)
    rows[8]["rightToWorkExpirationDate"] = "2027-02-01"                   # expiring, not expired: not counted
    rows[9]["contractEndDate"] = "2026-09-30"                             # HC-D-022
    rows[10]["contractEndDate"] = "2026-11-20"                            # passed by 11 days: not counted
    rows[11]["contractEndDate"] = "2026-12-20"                            # TH-023: due in 19 days, manager a
    rows[12].update(endEmploymentDate="2026-12-31", managerRef=[{"id": "mgr-b"}])  # TH-023: due in 30 days, manager b
    rows[13]["contractEndDate"] = "2027-01-15"                            # due in 45 days: not yet
    return rows


def terminated():
    rows = [{"workdayID": f"term-{i:03d}", "hasWorkdayAccount": False, "terminationDate1": "2025-06-30",
             "terminatedWhileOnLeave": False, "workAddress_Country": "United Kingdom"} for i in range(1, 11)]
    rows[0]["hasWorkdayAccount"] = True                                   # HC-C-001
    rows[1]["terminationDate1"] = "2015-03-31"                            # HC-D-017
    return rows


def accounts():
    def acct(i, **kw):
        r = {"workdayID": f"acct-{i:03d}", "isIntegrationUser": False, "isImplementer": False, "isAgentSystemUser": False,
             "accountDisabledOrExpired": False, "sessionTimeoutMinutes": 15, "doNotAllowUISessions": False,
             "requireNewPasswordAtNextSignIn": False, "exemptFromPasswordExpiration": False, "customReports": [],
             "worker": [{"id": f"emp-{i:03d}"}], "accountExpirationDate": None, "createdOn": "2024-01-15T09:00:00Z",
             "agentDefinition": None, "user_BasedSecurityGroups": []}
        r.update(kw)
        return r
    rows = [acct(i) for i in range(1, 21)]
    rows += [acct(i, isIntegrationUser=True, worker=None, doNotAllowUISessions=True, exemptFromPasswordExpiration=True)
             for i in range(21, 24)]
    rows[20]["doNotAllowUISessions"] = False                              # HC-I-006
    rows.append(acct(24, isImplementer=True, worker=None, accountExpirationDate="2027-01-31"))  # HC-C-002
    rows.append(acct(25, accountDisabledOrExpired=True, customReports=[{"id": "rpt1"}]))      # HC-C-024
    return rows


def requests():
    """Data subject requests (an invented source name, filled from tenant settings by the slice)."""
    rows = [{"workdayID": f"dsr-{i:03d}", "requestCountry": "Germany", "dueDate": "2026-11-20", "isOpen": True} for i in range(1, 4)]
    rows[0]["dueDate"] = "2026-08-01"                                     # HC-D-016: open, 122 days past due
    rows.append({"workdayID": "dsr-004", "requestCountry": "Germany", "dueDate": "2026-05-01", "isOpen": False})  # closed
    return rows


def certifications():
    rows = [{"workdayID": f"cert-{i:03d}", "expiresOn": "2027-06-30", "managerRef": [{"id": "mgr-a"}]} for i in range(1, 6)]
    rows[0]["expiresOn"] = "2026-12-10"                                   # due in 9 days
    rows[1]["expiresOn"] = "2026-12-30"                                   # due in 29 days
    rows[2]["expiresOn"] = "2026-11-01"                                   # already expired: a finding, not a warning
    return rows


def bp_steps():
    rows = [{"workdayID": f"step-{i:03d}", "ageingFrom": "2027-02-01", "assigneeManagerRef": [{"id": "mgr-b"}]} for i in range(1, 4)]
    rows[0]["ageingFrom"] = "2026-12-05"                                  # reaches the ageing limit in 4 days
    return rows


def delegations():
    rows = [{"workdayID": f"dlg-{i:03d}", "beginDate": "2026-11-20", "endDate": "2026-12-15", "delegatorRef": [{"id": "mgr-c"}]} for i in range(1, 3)]
    rows.append({"workdayID": "dlg-003", "beginDate": "2026-11-20", "endDate": None, "delegatorRef": [{"id": "mgr-c"}]})  # open-ended: 30 days on 20 Dec
    rows.append({"workdayID": "dlg-004", "beginDate": "2026-06-01", "endDate": None, "delegatorRef": [{"id": "mgr-c"}]})  # open-ended past 30 days: a finding
    return rows


SOURCES = {"wql:allActiveEmployees": active, "wql:allTerminatedEmployees": terminated, "wql:allWorkdayAccounts": accounts,
           "wql:dataSubjectRequests": requests, "wql:workerCertifications": certifications, "wql:openBusinessProcessSteps": bp_steps,
           "wql:openDelegations": delegations}


def write(out):
    ext = os.path.join(out, "extract")
    os.makedirs(ext, exist_ok=True)
    reads = []
    for source, make in SOURCES.items():
        rows = make()
        fields = sorted({k for r in rows for k in r})
        fields.remove("workdayID")
        fields = ["workdayID"] + fields
        reads.append({"source": source, "covers": [], "fields": fields,
                      "query": f"SELECT {', '.join(fields)} FROM {source.split(':', 1)[1]}"})
        with open(os.path.join(ext, extract_name(source)), "w") as f:
            for r in rows:
                f.write(json.dumps({k: r.get(k) for k in fields}, sort_keys=True) + "\n")
    reads.append({"source": "report:Integration_Messages", "covers": [], "owner": None, "report": None})
    reads.append({"source": "op:Human_Resources.get_workers", "covers": [], "skip": "not needed for this test"})
    doc = {"run_id": "synthetic", "reads": reads}
    with open(os.path.join(out, "reads.json"), "w") as f:
        json.dump(doc, f, indent=1)
    return doc


if __name__ == "__main__":
    write(sys.argv[1])
