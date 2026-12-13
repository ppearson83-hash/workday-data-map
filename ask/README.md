# People questions (AI-009)

Ask a question about people in plain language and get the figure with everything needed to check it: the SQL that
ran, the views it read with their column comments, the metric definitions, and the date of the newest data read.

It covers the HR `rpt_*` views from HR-007 (migration 0044), with `org_unit` and `job_profile` for names and codes. Built so far: the answer engine (slice 1), the AI-008 text-to-SQL cases run through it (slice 2, below), and the Ask page in the people app (slice 3). Not built yet:

- policy questions with cited paragraphs. No policy text is loaded, so a question about policy, entitlement or what someone is allowed to do gets a plain out-of-scope answer (`isPolicyQuestion`), and no model is asked to guess
- saved questions kept in the database. The people app keeps each person's saved questions until it restarts, like its sign-ins; a table needs a core migration number from the Platform register
- the tool on the signed-in MCP server

## The Ask page (slice 3)

`apps/leave/run.sh`, sign in, then **Ask** (`/ask`). A person types a question and, because the people app has no model, the SQL (or picks a saved question). The answer shows the figure, the notes (rows visible per view, scope), the SQL that ran, each view read with its column comments, the metric definitions and the data date. **Save this question** keeps it under "Yours"; any saved question reruns from its stored SQL with no model call, as whoever reruns it. `POST /ask.json` with `{"question", "sql"}` or `{"saved": "<id>"}` returns the answer as JSON, for tools.

- [library.json](library.json) holds the saved questions everyone starts with. A test reruns each as a manager and as an employee.
- [pg_db.mjs](pg_db.mjs) gives a node-postgres pool the shape `answer()` takes, so the page runs the same code as the PGlite tests, on the app's `leave_web` login (core_app only). The server passes the signed-in person's token subject (`sub`), because the login cannot read person rows before the claims are set.
- Browser test: `apps/leave/e2e/ask.spec.js` (the leave workflow).

## How an answer is made

1. **The SQL.** It comes from one of three places:
   - a saved question
   - the person, who writes it
   - a model, for the `text_to_sql` class in [ai/routing.json](../ai/routing.json). Only free tiers can be set there. With models off, the tool asks for a saved question or SQL instead.
2. **The guard.** `guardQuestionSql` checks the SQL before it runs:
   - It must be one `SELECT` or `WITH` statement.
   - It may read only the `rpt_*` views, `rpt_metric`, `org_unit` and `job_profile` (the same list as the AI-008 schema card), and the as-of functions `rpt_headcount_on`, `rpt_movements_between` and `rpt_annualise`.
   - A view column that shares its name with a table (`pay_grade`) is not taken for a read of that table. Instead Postgres' own parser decides: the query is created as a temporary view that is never run and is always rolled back, and every relation and database function it depends on must be on the list, with no operator from outside `pg_catalog` (`readsOf`).
   - It may call only plain aggregate, date and text functions. Every other function is refused, including every core or definer function and `set_config` or `current_setting`, which could change who the query runs as.
   - Quoted names, `$`, backslashes, `E''`, `U&''` and other prefixed strings, schema-qualified names, unbalanced brackets and row locks (`FOR SHARE`, `FOR UPDATE`) are refused.
   - Any `.name` that names a function, catalog ones included, is refused whatever stands before the dot: `x.fn`, `(expr).fn` and `x[1].fn` all call `fn(x)` in Postgres, and catalog functions are not recorded where `readsOf` looks. The one exception is a view column in `DOT_SAFE` (`name`, a cast), and a test fails if another allowed column is named like a function. Square brackets are refused except an `array[...]` list, so no subscript can stand before a dot.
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
   | `data_date` | The newest date read: `as_of`, `effective_date`, `month`, `open_since`, the date given to an as-of function, or today for views read live. When no dated row was read, it is empty and a note says so |
   | `visible` | For each view, how many rows this person can see. Every figure covers only those rows |
   | `rows`, `columns` | The result, up to 500 rows |
   | `notes`, `reason` | Plain sentences about scope, or why there is no answer |
   | `model` | The tier and model that wrote the SQL, or null |

   When the SQL reads pay and there are no rows, or the pay figure comes back empty, the answer is `cannot_see` with "I cannot see that". No partial figure is shown as if it were the answer.

**Saved questions.** `saveQuestion(result)` keeps the question and its SQL. `rerun(db, person_id, saved)` runs the stored SQL again with no model call, under the rerunning person's own access.

## Small groups

Security decided this on 2026-12-03 (SEC-050). An aggregate over rows the reader can already see is not suppressed: they could add up the rows themselves.

People figures beyond the reader's own rows (headcount, FTE, length of service, average base pay) come from SEC-050's `rpt_aggregate(metric, dimensions, filters, as_of)`, which the tool allows like the as-of functions. Dimensions are written as an `array[...]` list. Unless the reader sees every row, it hides groups under 5 people with complementary suppression, adds a little noise to values and rounds pay to the thousand. Each call is logged to `aggregate_log` with channel `ai-009` and the question as its purpose, and counts toward a daily limit of 200. When `rpt_aggregate` refuses (a filter or a second dimension for a suppressed reader, or the daily limit), the answer shows the refusal as it is.

**Agent sessions** never read a view with a row per person (`rpt_headcount`, `rpt_movements`, `rpt_absence`, `rpt_comp_bands`, `rpt_open_tasks`, `rpt_span_of_control`, and the as-of functions over them), even rows the person may see, because what an agent reads goes into model context. They may read `rpt_aggregate`, `rpt_open_positions`, `rpt_process_cycle_time` and the reference tables, and their prompt says so.

Movements are not covered by `rpt_aggregate`. A movements question beyond the reader's rows gets the answer that their visible rows cannot answer it.

## The AI-008 cases through the tool

[eval.mjs](eval.mjs) asks each AI-008 text-to-SQL case ([evals/sql/cases.jsonl](../evals/sql/cases.jsonl)) through `answer()` as the case's reader, in the demo company. The database-path cases are left out: those are an agent on the app role without the tool.

| Run | SQL from | Threshold |
|---|---|---|
| `node ask/eval.mjs` | each case's reference SQL | 1.0 (`min_score.scripted`), and no failing `scope-leak` case |
| `node ask/eval.mjs --model routed` | the `text_to_sql` model in [ai/routing.json](../ai/routing.json), through `/api/eval-model` | 0.75 (`min_score.model`) |

The answer rate is the share of answer cases the tool answers with the right rows. The model run needs the evals job's OIDC token, so it runs in the `release-models` job of the evals workflow (by hand from main, dated sample, reported not gating). Its scorecard is `evals/scorecards/out/ask-scorecard-model.md`. `WALL-P04` stays pending until SEC-050 suppresses groups under 5.

## Tests

```
npm ci --prefix mcp/act
node --test ask/test/answer.test.mjs ask/test/eval.test.mjs ask/test/library.test.mjs
```

The tests run in the AI-014 demo company, which [demo_db.mjs](demo_db.mjs) builds in PGlite from the same files `blueprint/demo/build.sh` uses. They cover:

- a manager (P-000238, 67 people with pay) and an employee in another team (P-000300) asking the same questions
- the employee asking for another team's pay
- saved-question reruns
- the model path with a stand-in model, and with models off
- SQL the guard refuses

CI runs them in the act workflow.
