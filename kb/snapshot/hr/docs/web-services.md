# Workday HR web services (API) map

Source: the Workday MCP connector catalog, read on 2026-12-01 using only metadata calls (`list_segments`, `search_tools`, `get_tool`). No operation was run. Data files:

- `data/web_services_hr.csv`: all 1,670 operations in the 35 HR segments (one row per tool).
- `data/web_services_key_ops.json`: 24 core operations with their request sections, required fields and reference id types.

## 1. How the HR APIs are organised

The connector exposes 4,571 Workday operations in 88 segments. Of these, 35 segments with 1,670 operations (1,619 unique titles) are HR/HCM. A segment roughly matches a Workday web-service area such as Human_Resources, Staffing or Recruiting, or a REST API family.

There are two API styles:

| Style | Count | How to recognise it | Character |
|---|---|---|---|
| SOAP (WWS) | 1,276 | `segment_prefix_operation` e.g. `staffing_hire_employee` | Large, document-style requests. One operation often bundles many sub-processes. |
| REST | 394 | camelCase or unprefixed e.g. `get_absenceManagement_workers`, `find_business_process_event` | Resource-oriented, small payloads keyed by WID. Newer areas (Contact Information, Performance Enablement, Time Off and Leave, Core Payroll, Journeys) |

Some SOAP operations appear in more than one segment, for example Get_Workers in Human Resources and Staffing, and Create_Position / Get_Positions in Staffing and Recruiting. The CSV column `same_title_in_other_segments` flags these.

### Operations per segment (top 15)

| Segment | Ops | | Segment | Ops |
|---|---|---|---|---|
| Human Resources | 319 | | Contact Information | 98 |
| Staffing | 239 | | Compensation | 68 |
| Recruiting | 134 | | Payroll GBR | 59 |
| Talent | 120 | | Performance Management | 45 |
| Learning | 103 | | Scheduling | 44 |
| Payroll | 102 | | Benefits Administration | 44 |
| Performance Enablement | 35 | | Time Tracking | 31 |
| Payroll Interface | 26 | | Moments | 26 |

The remaining 20 segments have 1 to 21 operations each.

### Operations by type

| operation_type | Count | Meaning |
|---|---|---|
| read | 781 (47%) | Get_/Find_/List_/View_ |
| create_update | 636 (38%) | Put_/Create_/Update_/Edit_/Manage_ that run without a workflow (mostly configuration and master data) |
| business_process | 129 (8%) | Starts a Workday business process (BP) event: Hire, Change Job, Request Time Off ... |
| import_bulk | 80 (5%) | Import_/Bulk_Import_/Load_: high-volume, asynchronous versions |
| delete | 35 | Mostly REST deletes of staged child records |
| cancel_correct_rescind | 9 | Correct_Hire_Employee, Correct_Change_Job, Cancel/Rescind BP event |

A total of 142 operations launch or act on one of 119 distinct BP types. That count is a lower bound, because BP launch was inferred from descriptions. For example, Create_Job_Requisition is a BP even though its description never says so.

The 15 most common primary objects are Payroll (196), Worker (176), Person/Personal Data (131), Talent Profile/Skills (116), configuration/reference data (106), Contact Information (104), Learning (100), Organization (83), Candidate (67), Performance (66), Work Schedule (59), Compensation (51+35), Benefits (36) and Job Profile (33).

## 2. Naming patterns

- **`Get_<Objects>`**: bulk read. The request has four sections:
  - `Request_References`: specific ids.
  - `Request_Criteria`: filters plus `Transaction_Log_Criteria`, which is Workday's change-data-capture: `updated_from/through`, `effective_from/through` and a BP type.
  - `Response_Filter`: `_page`, `_count` (999 or fewer), as-of dates.
  - `Response_Group`: `include_*` flags that choose which data blocks come back. Get_Workers has about 60 of them.
- **`Put_<Object>`**: upsert of master or configuration data with no approvals. Examples: Put_Location, Put_Applicant, Put_Candidate. A Put op usually has a matching Get.
- **Business-process verbs**: `Hire_Employee`, `Change_Job`, `Terminate_Employee`, `Request_Compensation_Change`, `Enter_Time_Off`, `Request_Leave_of_Absence`, `Change_Benefits`, `Change_Personal_Information`, `Assign_Roles`, `Create_Position`. Each carries a common `Business_Process_Parameters` block (`auto_complete`, `run_now`, `discard_on_exit_validation_error`, `comment`, attachments) and an `*_Event_Data` section with a mandatory **reason** reference.
- **Sub-processes**: large BP ops embed optional nested BPs.
  - Hire_Employee has 35, including Propose_Compensation, Assign_Pay_Group, Create_Workday_Account, Edit_Government_IDs, Create_Benefit_Life_Event, Onboarding_Setup and Emergency_Contacts.
  - Change_Job has 27 and Terminate_Employee has 18.
  - That is why Hire_Employee's input schema is about 860 KB.
- **`Correct_` / `Cancel_` / `Rescind`**: these act on an existing event and do not create new data.
- **`Import_`**: high-volume, queued versions of a BP op, e.g. Import_Change_Job and Import_Change_Home_Contact_Information.
- **REST staged-change pattern**: for contact changes, you create a change event, then add or edit staged child records (addresses, phones), then `submit`. The data only reaches the person when the BP completes.
- **Generic BP REST**: one family of operations works for any business process:
  - `find_business_process_event`
  - `..._in_progress_steps` and `..._remaining_steps`
  - `list_business_process_event_comments` and `..._attachments`
  - `cancel_business_process_event` and `remove_business_process_event`

## 3. The reference-id system

Every `*_reference` field takes either a **WID** (Workday's opaque 32-hex GUID) or `{type, value}`, where `type` names an **id type**. The field's schema lists the id types it accepts.

| Object | Id types |
|---|---|
| Worker | `Employee_ID`, `Contingent_Worker_ID` |
| Pre-hire | `Applicant_ID` (Workday renamed Applicant to Pre-Hire in the UI only) |
| Candidate | `Candidate_ID`, plus `Job_Application_ID` |
| Former worker | `Former_Worker_ID` |
| Position | `Position_ID`, or `Headcount_Restrictions_ID` for headcount |
| Job requisition | `Job_Requisition_ID` |
| Job profile | `Job_Profile_ID`, `Job_Family_ID`, `Management_Level_ID`, `Job_Level_ID` |
| Organization | `Organization_Reference_ID` (supervisory, pay group), `Company_Reference_ID`, `Cost_Center_Reference_ID`, `Region_Reference_ID`, `Custom_Organization_Reference_ID` |
| Location / country | `Location_ID`; `ISO_3166-1_Alpha-2/3_Code`, `ISO_3166-2_Code` |
| Reasons | `General_Event_Subcategory_ID`, `Change_Job_Subcategory_ID`, `Termination_Subcategory_ID`, `Leave_of_Absence_Type_ID`, `Benefit_Event_Type_ID` |
| Events | `Event_ID` and about 65 event-specific id types |
| Roles / security | `Organization_Role_ID`, `Tenant_Security_Group_ID`, `WorkdayUserName`, `System_User_ID` |

A **Person** reference accepts 44 role id types, because one human can be an employee, pre-hire, candidate, dependent, student and so on. Workday separates *person* from *role*.

## 4. What this means for a replacement, AI-native HR system

1. **One event endpoint instead of 129 BP operations.** Use `POST /events {type, subject, effective_date, reason, payload}` plus a workflow engine that holds the approval steps, sub-process chaining and correct/rescind rules. Workday's sub-processes become event handlers. For example, `worker.hired` triggers create-account, assign-pay-group and benefit-event.
2. **Effective-dated, append-only records** for job, compensation, organization and personal data. Corrections and rescinds become new versions, not edits.
3. **Generic CRUD for configuration.** 441 of the 636 create_update operations are `Put_` upserts, and many of them maintain lookup or configuration tables (genders, degrees, school types, frequencies, onboarding content). Store these as typed reference tables behind one generic API.
4. **Stable public ids plus internal UUIDs** take the place of WID plus id types. Keep Person and its roles (Worker, Candidate, Pre-hire, Dependent) as separate tables.
5. **A change feed** (`updated_since`) replaces Transaction_Log_Criteria. AI agents can then subscribe instead of polling.
6. **Expose the API as typed tools with small schemas.** Workday's 860 KB Hire schema is unusable for an LLM without outlining. Keep each tool's input under about 30 fields and use separate tools for each sub-step.

### Minimum viable API surface (about 20 operations)

| Domain | Workday ops to mirror |
|---|---|
| People | Get_Workers, Put_Applicant (pre-hire), Change_Personal_Information, Change_Home/Work_Contact_Information, Change_Legal_Name |
| Lifecycle | Hire_Employee, Change_Job, Terminate_Employee, Contract_Contingent_Worker / End_Contingent_Worker_Contract |
| Organization | Get_Organizations, Add_Update_Organization, Assign_Roles, Get_Locations |
| Jobs & positions | Get_Job_Profiles, Submit_Job_Profile, Create_Position, Get_Positions |
| Compensation | Request_Compensation_Change, Get_Compensation_Plans |
| Absence | Enter_Time_Off, Request_Leave_of_Absence, Get_Time_Off_Plan_Balances |
| Workflow (generic) | find/cancel/rescind business process event, list remaining steps |

Phase 2 would add recruiting (Create_Job_Requisition, Put_Candidate, Get_Job_Requisitions), benefits (Change_Benefits) and a payroll-export interface (Get_Payroll_Results or a Payroll Interface-style feed) instead of building a payroll engine.
