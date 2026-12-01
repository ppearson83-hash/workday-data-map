# Workday security model for HR, and how to rebuild it

Part of the HR knowledge base (Workday data -> business process -> API -> security). Data files:
`data/security_domains_hr.csv` (438 HR-relevant domains), `data/security_groups_hr.csv` (38 group patterns),
`data/security_tenant_snapshot.json` (tenant access attempt and read-only operations available).

**Where the facts come from.** Domain names and counts come from the catalog (`source/catalog_columns.csv`). Group types and how policies work come from Workday Education course pages on doc.workday.com (cited below, paraphrased). The mapping of groups to domains, the sensitivity tags and the functional-area labels are **my inferences from general knowledge**. They are not read from a tenant. The live tenant asked for a one-time sign-in (`WORKDAY_CONSENT_REQUIRED`), so no policies were read from it.

## 1. How Workday security works

Workday checks every action against two kinds of security policy.

- **Domain security policies.** A *domain* is a delivered, fixed bundle of secured items: tasks, report data sources and fields, and web service operations. Examples are `Worker Data: Current Staffing Information` and `Person Data: Home Address`. A domain policy lists the security groups that hold **View** or **Modify** access (for the UI and reports) and **Get** or **Put** access (for integrations). Modify includes View, and Put includes Get. Domains can have parent/child relationships, and a child either inherits the parent's policy or overrides it.
- **Business process (BP) security policies.** For each BP type, such as Hire, Termination, Request Compensation Change or Request Time Off, the policy says which groups may **initiate**, **approve**, **rescind**, **cancel** or **correct**, and which may **view** the completed event. BP *definitions* then send each step to a role, for example "approval by Manager, then HR Partner".
- **Functional areas** group domains and BP types, for example Staffing, Benefits and Compensation. You switch an area on or off with *Maintain Functional Areas*. Policy edits only take effect after **Activate Pending Security Policy Changes**, so every change is versioned and can be audited.

Sources: [configurable security framework](https://doc.workday.com/workday-education/en-us/course-manuals/security-for-administrators/configurable-security-framework.html), [policy configuration and activation](https://doc.workday.com/workday-education/en-us/course-manuals/security-for-administrators/security-policy-configuration-and-activation.html).

**Field-level security is the norm.** In the catalog, 18,869 of 19,331 columns sit in a different domain from their table. The `worker` table alone spreads its columns across dozens of domains: `Public Reporting Items` (60 columns), `Worker Data: Current Staffing Information`, `Person Data: Home Address`, `Person Data: Ethnicity Visual Survey`, `Worker Data: Compensation by Organization`, `Worker Data: Benefit Elections` and more. In Workday, then, **security is attached to fields, not rows or tables**. A user who can open a worker may still see only some of that worker's fields.

## 2. Domain naming patterns in the catalog

The catalog holds 1,072 distinct domains, across 1,250 tables and 19,331 columns. The prefix before the colon tells you what kind of domain it is.

| Prefix | Count (all / HR subset) | Meaning |
|---|---|---|
| `Worker Data: ...` | 95 / 92 | Data about a worker: staffing, compensation, time off, talent and so on. Usually constrained by the worker's org. |
| `Person Data: ...` | 52 / 52 | Personal data that applies to any person: home address, ethnicity, IDs, gender. Most sensitive PII. |
| `Self-Service: ...` | 84 / 53 | "My own" access, almost always granted to *Employee As Self*. |
| `Set Up: ...` | 165 / 44 | Configuration tasks, such as plans, rules and catalogs. Admin only. |
| `Manage: ...` | 142 / 22 | Maintaining reference objects, such as orgs, locations and learning content. |
| `Process: ...` | 162 / 11 | Mostly Financials. Process-level access. |
| `Reports: ...` / `View: ...` | 131 / 24, 33 / 9 | Read-only reporting and lookup. |
| `Candidate Data:`, `Pre-Hire Data:`, `Pre-Hire Personal Data:` | 25 + 3 + 6 | Recruiting and onboarding. These are separate from Worker Data because candidates are not yet workers. |
| No prefix | 78 / 60 | Cross-cutting items such as `Public Reporting Items` (198 tables, 14,343 columns), `Job Requisition Data`, `Security Configuration` and `Access Healthcare Information`. |

The HR subset contains 438 domains. By functional area: Recruiting 56, Talent and Performance 56, Personal Data 43, Staffing 39, Payroll 38, Compensation 28, Organizations and Roles 28, Security/System 28, Onboarding/Pre-Hire 20, Jobs and Positions 19, Contact 16, Learning 15, HR Service Delivery 14, Time Tracking 14, Benefits 13, Time Off and Leave 11. Student, finance and procurement domains were left out of the subset. The functional-area labels come from keyword rules, so treat them as a best inference.

Sensitivity tags, also inferred: internal-HR 130, confidential-HR 115, PII-sensitive 91, compensation/financial 63, system 23, medical/special-category 9 (for example `Access Healthcare Information`, `Worker Data: Leave of Absence`, `Worker Data: Self-Identification of Disability - USA`), general/public 5, PII-contact 2.

## 3. Security group types

Group types confirmed by operation names in the tenant API catalog (`Get_*_Security_Groups`), with descriptions from doc.workday.com ([choosing the right type](https://doc.workday.com/workday-education/en-us/course-manuals/security-for-administrators/choosing-the-right-security-group-type.html), [role-based](https://doc.workday.com/workday-education/en-us/course-manuals/security-for-administrators/role-based-security.html), [intersection](https://doc.workday.com/workday-education/en-us/course-manuals/security-for-administrators/intersection-security.html), [constraints](https://doc.workday.com/workday-education/en-us/course-manuals/security-for-administrators/security-group-configuration-and-constraints.html)):

- **User-based.** Accounts are assigned by hand. Unconstrained, so the group sees every target. Used for admins (HR Administrator, Security Administrator).
- **Role-based, constrained.** A role (Manager, HR Partner, Payroll Partner) is assigned to a *position* on an *organization*. Access covers only targets in that org. The scope options are *current org only*, *current org plus unassigned subordinates*, *current org plus all subordinates*, or *subordinates down to N levels*. Because the role sits on the position (the "chair"), the next person in that position inherits it. This is the backbone of HR security.
- **Role-based, unconstrained.** Membership comes from a role, but the group sees all targets.
- **Job-based** (constrained or unconstrained). Membership comes from job profile, job family, management level or exempt status, for example "VPs and above".
- **Organization membership / location-based.** Membership comes from the orgs or locations the member belongs to.
- **Intersection.** A member must belong to *all* the included groups, and every included group's constraint applies, for example HR Partner (Sales) ∩ HR Partner by Location (Canada). Groups can also be excluded.
- **Aggregation.** The union of other groups, used to keep policies short.
- **Segment-based.** Secures a *subset of values* inside a domain, for example executive compensation plans.
- **Rule-based / conditional role-based, manager level-based, compensation level-based.** Narrower variants.
- **Integration system (ISSG).** For integration accounts. Grants Get or Put on web service domains.
- **Service center.** For third parties, such as an outsourced payroll provider.
- **Delivered self groups:** *Employee As Self*, *Contingent Worker As Self*, *Pre-Hire As Self*, *Candidate As Self*.

**Constrained vs unconstrained.** A constrained group sees only targets linked to the member: themselves, their orgs, or their segment. An unconstrained group sees every target. When a user is in several groups, the access is the **union**. So a person who is a Manager and also an Employee As Self sees their team plus themselves.

## 4. Typical HR groups and what they reach

The full list is in `security_groups_hr.csv`. In short:

- **Employee As Self:** own personal and contact data, payslips, benefit elections, time off. Initiates self-service BPs.
- **Manager:** team staffing, compensation and time off views. Initiates Hire, Job Change and Termination. Approves time off.
- **HR Partner:** staffing and personal data for the org subtree. Approves the HR BPs.
- **HR Administrator:** everything in HR, with no constraint. Can rescind and correct.
- **Partners and Administrators for Compensation, Benefits, Absence and Payroll:** the Partner is constrained by org or pay group. The Administrator is unconstrained and also has the `Set Up:` domains.
- **Recruiting:** Recruiter, Hiring Manager and Recruiting Administrator, working on `Candidate Data:` and `Job Requisition Data`.
- **System:** Security Administrator, Business Process Administrator and Integration System User.

## 5. How a free, AI-native replacement could model this

Workday's model works well but is heavy: more than 1,000 fixed domains, many group types, and an activation step. A free system on Postgres (for example Supabase) can reproduce what it does with **RBAC + ABAC + field tags**.

1. **Roles** in a `role_assignment(person_id, role, org_unit_id, scope)` table. `scope` is one of `self`, `org`, `org_subtree`, `all`, or `segment:<tag>`. Following Workday, assign the role to the **position**, not the person.
2. **Org tree** stored as an `ltree` path or closure table, so "is the target inside my scope?" is a single indexed check (`target.org_path <@ my.org_path`).
3. **Field sensitivity tags in place of 1,000 domains.** Tag every column with one of about eight classes: `public`, `internal`, `contact`, `employment`, `compensation`, `bank`, `special_category` (health, ethnicity, religion, sexual orientation, disability), and `gov_id`. Grants become `(role, sensitivity_class, action ∈ {read, write})`. Postgres row-level security covers the rows. Field-class projection is done in views, or in an API layer that removes ungranted fields, mirroring Workday's field-level domains.
4. **BP permissions as data.** A table `bp_policy(bp_type, step ∈ {initiate, approve, rescind, correct, view}, role)` plus workflow definitions that route steps to roles found by walking the org tree.
5. **Policy as code.** Keep policies in version-controlled YAML or SQL, and apply them through migrations. This is the counterpart of "Activate Pending Security Policy Changes", with a diff and an audit trail.
6. **AI-native extras.**
   - Every LLM or agent call runs *as the requesting user*. The agent never holds a superuser key.
   - Retrieval for RAG filters on the same tags, so `special_category` fields are never embedded or sent to a model unless the user holds that grant.
   - Every read of sensitive data is logged, including what was used to build an answer.
   - "Why can I see this?" explanations are generated from the role → scope → tag chain.
   - Agents get their own integration-style service roles (the ISSG pattern) with narrow Get or Put grants.

### Recommended minimal role set

| Role | Scope | Read | Write and BP actions |
|---|---|---|---|
| `employee_self` | self | public, internal, contact, employment, compensation, bank, special_category (own) | own contact, bank, personal data. Initiate time off, benefits, resignation |
| `all_staff` | all | public (directory, org chart) | none |
| `manager` | org_subtree (supervisory) | public, internal, contact (work), employment, compensation | initiate hire, job change, termination, comp change. Approve time off |
| `hr_partner` | org_subtree | everything except bank and special_category | approve HR BPs, edit employment and personal data |
| `hr_admin` | all | everything, with special_category read audited | all BPs including rescind and correct. Set up |
| `comp_partner` / `payroll_admin` | org_subtree / pay group | compensation, bank | comp and payroll processes |
| `recruiter` | assigned requisitions | candidate data | move candidates, create offers |
| `security_admin` | all (config only) | role and policy tables, no HR data by default | assign roles, change policy |
| `integration_agent` | per grant | per grant (Get) | per grant (Put), never special_category by default |

Benefits, absence and talent specialists can be added later as copies of `hr_partner` with a different set of tags. These nine roles plus the sensitivity tags cover most of what Workday's 438 HR domains and 38 group patterns express.
