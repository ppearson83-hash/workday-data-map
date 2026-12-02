# Sensitivity register (SEC-004)

Every column of the shared target schema carries exactly one of nine classes, so row-level security views, masking, embeddings, logging and integration exports (SEC-023) all read one list instead of memory.

| Class | Meaning |
|---|---|
| `public` | Safe to publish (reference codes, currencies). |
| `internal` | Business data with no personal detail beyond work identity. |
| `contact` | Personal contact details, dependents and emergency contacts. |
| `employment` | The employment record: jobs, assignments, time, absence, hiring, event payloads about a person. |
| `compensation` | Pay, grades on a person, benefits and their cost. |
| `bank` | Bank account details of a person, supplier, customer or the company. |
| `statutory` | Date of birth and legal sex: needed every month by payroll, pensions and statutory reporting, so held apart from special category (SEC-031). |
| `special_category` | Health, ethnicity, disability, gender, religion, leave reasons (GDPR Art. 9 and similar). |
| `gov_id` | Government and tax identifiers. |

## Files

| File | What it holds |
|---|---|
| `register.csv` | One row per column (916 today): area, table, column, class, why, source file. Areas: `core` (blueprint/core/migrations), `hr`, `finance`, `psa` (their schema.sql). |
| `domain_classes.csv` | Workday security domain to class: all 438 HR domains, the 90 PSA-relevant domains, all 1,008 Finance domains. `source` is `inferred` for every row: classes come from the knowledge bases' domain names and sensitivity labels, **not read from a tenant**. |
| `columns.py` | Reads columns from the SQL (CREATE TABLE and ALTER TABLE ... ADD COLUMN), no database needed. |
| `check_register.py` | Fails, naming the column, when a schema column has no class or more than one, a class is unknown, or the register lists a column that is gone. Also checks the domain crosswalk, including that the HR knowledge base's nine medical/special-category domains are `special_category`. |

CI runs both checks through `pytest` (`security/tests/test_sensitivity_register.py`), so a migration that adds a column without a register row fails the build with the column's name.

## Still to do (SEC-004)

- **`person_sensitive` is split (SEC-031, migration 0019).** Date of birth and legal sex are in `person_statutory` (class `statutory`, which payroll reads), and ethnicity, disability and gender identity are in `person_special_category` (class `special_category`, one row per category). Legal sex and gender identity are separate fields in separate tables. Each value records who declared it (from the session), when, its source or purpose, and a "prefer not to say" state, and every version is kept in an append-only history table. The register parser now drops a table's columns on `drop table`.
- **Show the class in the explorer and MCP** for a Workday domain (hand-off to data-map MAP-012): they can read `domain_classes.csv`.
