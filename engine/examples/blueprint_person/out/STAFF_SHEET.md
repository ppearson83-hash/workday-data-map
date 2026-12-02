# What we share with Free-to-run blueprint schema

**Why:** Extract Workday data into the blueprint table person for a customer leaving Workday. The extract is written as a staging run that the target adapters read.

**How often:** once per migration run.

**How long they keep it:** still being agreed with them; ask HR.

## What we send about you

- **Name and basic details:** Workday internal ID (WID), Preferred full name or display name, Legal name given, Legal name family, Preferred given name, Preferred family name
- **Job and employment details:** Public id
- **Contact details:** User name or login

## What we do not send

They have a place for these, but we leave them empty:

- Auth user id
- Event id

## If something is wrong

The details come from your HR record. Check and correct them in the HR self-service app under your personal information. If you cannot change something yourself, ask HR; the next file sends the corrected value.
