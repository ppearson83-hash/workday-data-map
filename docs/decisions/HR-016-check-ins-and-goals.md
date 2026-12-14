# HR-016: light check-ins and goals instead of a talent suite

Status: decided, 13 December 2026, under the owner's standing approval of recommended options. Owner: HR.
This is a research item. It changes no schema; the build is one later backlog row (below).

## The question

Pay decisions (HR-012's merit worksheet) need some record of how the year went, but the talent and learning area of
the source system is the largest in the catalogue (111 tables in `blueprint/hr/data-model.md`), and the roadmap
leaves it until last. What is the smallest model that gives a manager and HR a written record to point at, without
building a performance-management product?

## Decision

**Build, in the core, four tables. Integrate nothing for now.**

| Table | Holds | Replaces in the source system |
|---|---|---|
| `checkin` | One conversation between a worker and their line manager: date, the employment, who wrote it, and a short shared note both can see | Check-ins, one-to-one meeting notes, anytime feedback given by the manager |
| `checkin_private_note` | A note only its author can read (a manager's own reminder, or the worker's) | Private manager notes; "notes to self" on a review |
| `goal` | A goal for one employment: title, description, due date, status (open, done, dropped), who set it and when it changed | Individual goals, development goals, goal progress updates (as versions) |
| `review_step` | Once a year, per employment: the manager's short summary and an optional rating on a 3-point scale, then the worker's acknowledgement. Runs as one inbox step (bp type `annual_review`) | Performance review documents, review templates and their sections, calibration ratings |

Organisation goals, competencies, nine-box grids, talent pools, succession plans, learning content and enrolments,
360-degree feedback, and review templates with configurable sections are **out**. Each was considered and dropped
because no pay, staffing or legal duty in the backlog depends on it.

## Who can read what

- **A check-in note and a goal:** the worker, their line manager on the day it was written (and the current line
  manager), and HR partners in scope. Nobody else: not skip-level managers, not colleagues, not resource managers.
  This is a new sensitivity class, `performance`, below `special_category` and above `employment`.
- **A private note:** its author only. Not HR, not the worker. A privacy officer's subject export (SEC-011) includes
  it, because it is about the worker; the author is told this when they write one.
- **A review summary and rating:** the worker, the line manager, HR partners in scope, and the HR-012 merit worksheet
  (which shows the rating beside the proposed pay, never the text).
- **Agents:** an agent acting for the worker or manager may read and draft check-ins and goals for them. An agent
  never writes a rating or acknowledges a review; both are human_only.
- **Staffing and models.** Check-in notes, private notes, goals and ratings are **excluded from PSA-010 staffing
  ranking and from any embedding or model training**, the same wall SEC-010 puts round special-category data. A
  skill a worker records in a check-in reaches staffing only when the worker adds it to their PSA-010 skills profile
  themselves. Changing this needs the security PM's written agreement (SEC-010's register gains a row).
- **Retention:** class `performance` keeps for 2 years from the end of the review year, then shreds, with private
  notes going at 6 months after the next review. `security/privacy/retention.csv` gains the row when the build lands.

## Build or integrate

**Build.** The four tables reuse what the core already has: the employment and manager resolution (0011), the inbox
(0020) for the review step, events (every change is an event with the class of the data), row security by position
and scope (0009), read logging (0053) for the HR partner's reads, and erasure (0067). A separate product would add
a second copy of the org and manager tree to keep in step, and a second place for pay-adjacent data to leak from.

**Named alternative:** an open-source check-in tool (for example, a self-hosted instance of a 1:1-notes app) linked
by person id. Rejected because it would need its own sign-in and access rules mirroring ours, its data would sit
outside erasure and the subject export, and a rating must sit next to pay in the merit worksheet, which an outside
tool cannot do without copying pay out.

## The build item that follows

One row, effort M: core migration with the four tables, class `performance` in the sensitivity register and
retention schedule, the `annual_review` process, leak-suite cases (skip-level manager, colleague, resource manager,
agent see nothing; private note readable by its author only), staffing and embedding exclusion test, merit
worksheet showing the rating, and a 375px "my check-ins" page in the employee app.
