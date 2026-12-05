# What we share with Free-to-run blueprint schema

**Why:** Extract Workday data into the blueprint table employment for a customer leaving Workday. The extract is written as a staging run that the target adapters read.

**How often:** once per migration run.

**How long they keep it:** still being agreed with them; ask HR.

## What we send about you

- **Name and basic details:** Workday internal ID (WID), Person id, Employment status (active or terminated)
- **Job and employment details:** Employee ID or payroll number, Worker type (employee or contingent), Hire date (most recent), Original hire date, Termination or leaving date, Job title or business title

## What we do not send

They have a place for these, but we leave them empty:

- Nothing: every field they accept is needed.

## If something is wrong

The details come from your HR record. Check and correct them in the HR self-service app under your personal information. If you cannot change something yourself, ask HR; the next file sends the corrected value.
