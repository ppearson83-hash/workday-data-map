"""Write usage/fixtures/synthetic_capture.json: a made-up tenant with three years of seasonal activity.

Every name and number is invented. Deterministic (fixed seed), so tests can assert on it.
    python -m usage.synthetic
"""
from __future__ import annotations

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "usage/fixtures/synthetic_capture.json"
AREAS = [("Staffing", True), ("Time Tracking", True), ("Expenses", True), ("Learning Core", True), ("Benefits", True),
         ("Talent Pipeline", True), ("Recruiting", True), ("Integration", True), ("Grants Management", False), ("Student Records", False)]
TYPES = {"Hire": ["Staffing"], "Terminate Employee": ["Staffing"], "Enter Time": ["Time Tracking"], "Expense Report Event": ["Expenses"],
         "Enroll in Learning Content": ["Learning Core"], "Change Benefits": ["Benefits"], "Open Enrollment Event": ["Benefits"],
         "Create Prospect": ["Talent Pipeline"], "Job Application": ["Recruiting"], "Integration Process Event": ["Integration"],
         "Award": ["Grants Management"]}
# events per month (base) and which months are busy
VOLUME = {"Hire": 4, "Terminate Employee": 2, "Enter Time": 90, "Expense Report Event": 20, "Enroll in Learning Content": 8,
          "Change Benefits": 3, "Open Enrollment Event": 0, "Create Prospect": 0, "Job Application": 45, "Integration Process Event": 120}
SEASON = {"Open Enrollment Event": {10: 220, 11: 340}, "Integration Process Event": {12: 1.35, 1: 1.25, 4: 1.1},
          "Expense Report Event": {12: 1.3, 6: 1.15}}


def months(start=(2023, 12), end=(2026, 11)):
    y, m = start
    while (y, m) <= end:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def build() -> dict:
    rnd = random.Random(42)
    bp, n = [], 0
    ints = []
    for y, m in months():
        growth = 1 + 0.004 * ((y - 2023) * 12 + m)
        for t, base in VOLUME.items():
            s = SEASON.get(t, {}).get(m, 1)
            k = int(s if s > 5 else base * s * growth * rnd.uniform(0.92, 1.08))
            if t == "Expense Report Event" and (y, m) >= (2026, 9):
                k = int(k * 0.15)  # a falling area
            for i in range(k):
                n += 1
                bp.append({"workdayID": f"bp{n}", "businessProcessType": {"descriptor": t},
                           "dateAndTimeInitiated": f"{y:04d}-{m:02d}-{1 + i % 28:02d}T09:00:00.000Z",
                           "automaticallyInitiated": t == "Integration Process Event" or (t == "Enter Time" and i % 40 == 0),
                           **({"initiatingAgent": {"descriptor": "Sample Expense Agent"}} if t == "Expense Report Event" and (y, m) >= (2026, 6) and i % 5 == 0 else {})})
        if (y, m) >= (2025, 6):
            for name, per, fail in (("Sample Payroll Export", 4, 0.02), ("Sample Benefits Feed", 3, 0.3), ("Sample Badge Sync", 60, 0.0)):
                for i in range(per):
                    n += 1
                    ints.append({"workdayID": f"ie{n}", "integrationSystem": {"descriptor": name}, "actualStartDateAndTime": f"{y:04d}-{m:02d}-{1 + i % 28:02d}T02:00:00.000Z",
                                 "integrationEventStatus": {"descriptor": "Failed" if rnd.random() < fail else "Completed"}, "itemsProcessed": 10})
    signons = []
    for y, m in months((2026, 6)):
        for acct, k in (("ISU_Sample_Payroll", 4), ("api.client / Sample Analytics App", 20)):
            for i in range(k):
                signons.append({"workdayID": f"so{y}{m}{acct}{i}", "sign_OnTime": f"{y:04d}-{m:02d}-{1 + i % 28:02d}T03:00:00.000Z", "systemAccount1": {"descriptor": acct},
                                "authenticationType": {"descriptor": "OAuth 2.0" if "api" in acct else "User Name Password"},
                                "requestOriginator": {"descriptor": "Internal" if "api" in acct else "Web Services"}, "failedSignOn": False})
    api = [{"yearMonth": f"2026-{m:02d}", "totalCount": int(sum(1 for r in ints if r["actualStartDateAndTime"].startswith(f"2026-{m:02d}")) * 380)} for m in range(7, 12)]
    return {"synthetic": True, "captured_at": "2026-12-02T08:00:00Z", "headcount": 4200,
            "allFunctionalAreas": {"rows": [{"functionalAreaName": a, "functionalAreaIsEnabled": on, "statusMessage": "Active" if on else "Suspended",
                                             "functionalAreaDescription": f"Sample description of {a}."} for a, on in AREAS]},
            "allBusinessProcessTypes": {"rows": [{"businessProcessType": {"descriptor": t}, "functionalAreaS": [{"descriptor": a} for a in al]} for t, al in TYPES.items()]},
            "businessProcessTransactions": {"rows": bp},
            "allIntegrationEvents": {"rows": ints},
            "allSystemAccountSignons": {"rows": signons},
            "PCCActivityMonthlyTotalAPICount": {"rows": api},
            "APIActivityReport_Top10APINames": {"rows": [{"rank": 1, "APIName": "Get_Workers", "transport": "SOAP", "requestCount": 51000},
                                                          {"rank": 2, "APIName": "wql/v1/data", "transport": "REST", "requestCount": 23000}]},
            "allAppUsageMetricsForDataSource": {"rows": [{"name": "Uses Time Tracking", "area": "Time Tracking", "reportType": [{"descriptor": "Workday Usage Metrics"}]},
                                                         {"name": "Uses credit card integration", "area": "Expenses", "reportType": [{"descriptor": "Workday Usage Metrics"}]}]},
            "allAdoptionItemsHistorical": {"rows": [{"adoptionItemName": "Sample AI expense receipt capture", "adoptionItemStatus": {"descriptor": "In Backlog"}},
                                                    {"adoptionItemName": "Sample time entry templates", "adoptionItemStatus": {"descriptor": "Completed"}}]},
            "allAgentDefinitions": {"rows": [{"agent": {"descriptor": "Sample Expense Agent"}, "builtBy": {"descriptor": "Workday"}, "skill": [{}, {}]},
                                             {"agent": {"descriptor": "Sample Recruiting Agent"}, "builtBy": {"descriptor": "Workday"}, "skill": [{}]}]},
            "allAgentRegistrations": {"rows": [{"agent": {"descriptor": "Sample Expense Agent"}, "agentActive": True}]},
            "countOfAllAgentSessionsByDay": {"rows": [{"agent": {"descriptor": "Sample Expense Agent"}, "agentSessionStartDate": "2026-11-20", "countOfAgentSessions": 37, "countOfUniqueUsers": 12}]},
            "tenantSetup": {"rows": [{"userSuccessPlatformAIQuickTipsDisabled": False, "userSuccessPlatformMLSuggestionsDisabled": True}]}}


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), separators=(",", ":")))
    print(OUT)
