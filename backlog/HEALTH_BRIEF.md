# Tenant health brief (shared by every tenant-health agent)

Read backlog/PERSONA_BRIEF.md for the concept, then this file.

## What we are building
A **Tenant health** module: a catalogue of read-only checks run against a Workday tenant, each extract (snapshot)
scored into one **Tenant Health Score** (credit-score style, 300-850) so the owner can watch health improve extract by extract.
Three pillars, every check belongs to exactly one:
- `data`: the records themselves (missing/duplicate/illogical values, stale balances, unposted items, negative pay).
- `config`: how the tenant is set up (security groups, SoD, BP definitions and approvals, policies, tax setup, worktags, audit settings).
- `integration`: interfaces and access by machines (integration events failing, stale schedules, unused ISUs and API clients, credential/cert expiry, EIB errors).

Domains to cover broadly ("etc." from the owner means be broad): SOX/SOC1/SOC2 controls (SoD, access reviews, privileged access,
change management, audit trail), finance (close, reconciliations, suspense, duplicate suppliers/payments, unposted journals,
aged items), HR compliance (right to work / I-9, GDPR retention and erasure, pay transparency, required fields, data subject requests),
payroll (negative/zero net pay, retro, tax setup, bank detail changes, off-cycle volume, pay vs compensation variances),
security, integration health, exception audits and delivery-assurance style configuration checks.

## Ground every check in something real
- Data model: data/tables.parquet, data/columns.parquet (or the .arrow files; no pyarrow? use
  /mnt/project-files/hr-kb/source/catalog_columns.csv). Name real tables/columns (snake_case catalog names).
- Operations: data/apis.parquet (`name,segment,read_only`, built from the private operations export). Only reference read-only ops
  (Get_/get_ ops or names marked read_only=true). Name them exactly as in that file.
- Knowledge bases: /mnt/project-files/hr-kb/, /mnt/project-files/finance-kb/ (security/, tenant/ has a real
  BP policy and domain capture), /mnt/project-files/psa-kb/. Network mount: read only, trailing slash, never search the whole folder.
- Existing checks: /mnt/project-files/consultant-in-a-box/check_catalogue.csv (ORG/SEC/DQ/FIN/PLT/... ids) and
  backlog/areas/assessment.json (ASM-001..022), backlog/areas/security.json (SEC-0xx). LINK to these, never duplicate:
  if a check already exists, still list it (so the score covers it) but set `existing_ref` and keep it short.
- Query types allowed: `WQL` (data source + fields + WHERE), `RaaS` (a standard/custom report name, called read-only),
  `SOAP` (Get_ op from the operations file), `REST` (GET on a Workday REST resource, e.g. /staffing/v6/workers).
  If unsure the data source exists, say so in `query.confidence` (high/medium/low). Never a write op.

## Output (persona agents)
Write ONE JSON array to backlog/health/checks/<persona>.json, 12 to 20 checks, each:
{
 "id": "<PERSONA>-HC-01", "persona": "<persona>",
 "title": "short noun phrase, e.g. 'Users holding conflicting AP duties'",
 "pillar": "data | config | integration",
 "domain": "sox_controls | finance | hr_compliance | payroll | security | integration | data_quality",
 "risk": "one sentence: what goes wrong if this fails",
 "query": {"type": "WQL|RaaS|SOAP|REST", "source": "data source, report, op or endpoint", "fields": ["..."],
           "logic": "filter / aggregation in one or two lines", "confidence": "high|medium|low"},
 "metric": "what number the check returns, e.g. 'count of users', '% of suppliers'",
 "threshold": {"green": "...", "amber": "...", "red": "..."},
 "severity": 1-5 (5 = audit finding / money or legal exposure),
 "evidence": "what is stored per run as proof (row ids, counts, report name, timestamp), no personal data beyond ids",
 "frequency": "per extract | monthly | quarterly | at each Workday release",
 "frameworks": ["SOX 404", "SOC 2 CC6.1", "GDPR Art 17", "I-9", "EU Pay Transparency Directive", ...],
 "tables": ["catalog table names used"], "existing_ref": "ASM-016 / SEC-01 / none",
 "fix_hint": "who fixes it and how, one line"
}
Validate with python3 -m json.tool. Reply with a 5 line summary only; the file is the deliverable.
Do not edit any other file. Do not contact a tenant.
