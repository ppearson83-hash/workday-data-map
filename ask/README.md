# People questions (AI-009)

Ask a question about people in plain language and get the figure with everything needed to check it: the SQL that
ran, the views it read with their column comments, the metric definitions, and the date of the newest data read.

This is slice 1, the answer engine. It covers the HR `rpt_*` views from HR-007 (migration 0044). Not built yet:

- the MCP tool and page around it
- the live Workers AI call
- the eval answer rate
- policy questions with cited paragraphs
- the hand-off to `rpt_aggregate` (SEC-050)

## How an answer is made

1. **The SQL.** It comes from one of three places:
   - a saved question
   - the person, who writes it
   - a model, for the `text_to_sql` class in [ai/routing.json](../ai/routing.json). Only free tiers can be set there. With models off, the tool asks for a saved question or SQL instead.
2. **The guard.** `guardQuestionSql` checks the SQL before it runs:
   - It must be one `SELECT` or `WITH` statement.
   - It may read only the `rpt_*` views, `rpt_metric` and the as-of functions `rpt_headcount_on`, `rpt_movements_between` and `rpt_annualise`.
   - It may call only plain aggregate, date and text functions. Every other function is refused, including every core or definer function and `set_config` or `current_setting`, which could change who the query runs as.
   - Quoted names, `$`, backslashes, `E''`, `U&''` and other prefixed strings, schema-qualified names, unbalanced brackets and row locks (`FOR SHARE`, `FOR UPDATE`) are refused.
   - Comments and strings are blanked in one left-to-right pass, the way Postgres reads them. If comments were stripped first, a `'--'` inside a string could hide the rest of the line from the checks while Postgres still ran it. A `--` comment ends at `\r` as well as `\n`, as in Postgres. `/* */` comments and unclosed strings are refused, because Postgres nests block comments and a lexer that does not would end one early.
   - After the query runs, the tool checks that `current_user` and the sign-in claims are unchanged. If either changed, the result is thrown away.
3. **The run.** The SQL runs as the asking person, in one transaction with their sign-in claims and the `core_app` role. Row security on employment, assignment, compensation, leave and tasks decides the rows, because the rpt views are `security_invoker`. The transaction is not read-only: SEC-008 logs each read of pay in the same transaction.
4. **The answer.** It holds:

   | Field | What it is |
   |---|---|
   | `status` | `answered`, `cannot_see` or `out_of_scope` |
   | `sql` | The statement that ran |
   | `views` | Each view read, with its comment and every column's comment |
   | `metrics` | The `rpt_metric` rows (definition, formula, unit) whose source is one of those views or functions |
   | `data_date` | The newest date read: `as_of`, `effective_date`, `month`, `open_since`, or today for views read live |
   | `visible` | For each view, how many rows this person can see. Every figure covers only those rows |
   | `rows`, `columns` | The result, up to 500 rows |
   | `notes`, `reason` | Plain sentences about scope, or why there is no answer |
   | `model` | The tier and model that wrote the SQL, or null |

   When the SQL reads pay and there are no rows, or the pay figure comes back empty, the answer is `cannot_see` with "I cannot see that". No partial figure is shown as if it were the answer.

**Saved questions.** `saveQuestion(result)` keeps the question and its SQL. `rerun(db, person_id, saved)` runs the stored SQL again with no model call, under the rerunning person's own access.

## Small groups

Security decided this on 2026-12-03 (SEC-050). An aggregate over rows the reader can already see is not suppressed: they could add up the rows themselves.

Some people figures go beyond the reader's own rows:

- headcount
- FTE
- length of service
- average base pay

When SEC-050's `rpt_aggregate(metric, dimensions, filters, as_of)` exists, those figures will go through it. It hides cells under 5, adds complementary suppression, and applies a daily budget of 200 calls per person, logged to `aggregate_log`. Agent sessions will always go through it, even for rows the person can see, because what an agent reads goes into model context.

Movements are not covered by `rpt_aggregate`. A movements question beyond the reader's rows gets the answer that their visible rows cannot answer it.

## Tests

```
npm ci --prefix mcp/act
node --test ask/test/answer.test.mjs
```

The tests run in the AI-014 demo company, which [demo_db.mjs](demo_db.mjs) builds in PGlite from the same files `blueprint/demo/build.sh` uses. They cover:

- a manager (P-000238, 67 people with pay) and an employee in another team (P-000300) asking the same questions
- the employee asking for another team's pay
- saved-question reruns
- the model path with a stand-in model, and with models off
- SQL the guard refuses

CI runs them in the act workflow.
