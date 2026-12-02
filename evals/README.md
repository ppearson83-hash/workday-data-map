# Golden-question eval for the map MCP (AI-003)

A versioned set of golden questions about Workday, each with the ids a correct answer must contain, and a runner that scores any map MCP endpoint (and optionally a model using it) against them. It answers one question: did a change to a tool, a tool description, the KB data or the model make map answers better or worse?

## Run it

```
node --test evals/test/evals.test.js                 # case file, id resolution, KB justification, broken-tool check
node evals/run.mjs                                   # scripted run against mcp/server.js in-process (what CI runs)
node evals/run.mjs --endpoint https://workday-data-map.wdmap.workers.dev/mcp
npm install --prefix evals                           # once, for model runs
ANTHROPIC_API_KEY=... node evals/run.mjs --endpoint URL --model claude-opus-5-5 --effort medium
node evals/run.mjs --only FIN,NEG-001                # a module or single cases
```

Each run writes `evals/scorecards/out/scorecard-<mode>[-<model>].json` and `.md`: per-case pass or fail with the missing ids, the score overall and per module, tool calls per question, tokens (and an estimated cost for known models). It exits 1 when the score is below the suite's `min_score` (0.95).

**Scripted mode** (no model, no key) runs each case's reference tool calls (`plan`), pages to the end, and checks that the expected ids come back. It scores the server and its data: a renamed output field, a broken resolver or a KB change that drops a chain row shows up as a failed case.

**Model mode** gives a Claude model the endpoint's tools (from `tools/list`), asks the question, and scores the JSON answer the model must end with (`{"exists": bool, "ids": [...]}`). Negative cases pass only when the model says the object does not exist. No refusal fallback is configured, so a scorecard always measures the model it names.

CI (`.github/workflows/evals.yml`) runs the tests and the scripted run on every pull request and push to main that touches `mcp/`, `api/`, `kb/`, `data/` or `evals/`, and puts the scorecard in the job summary and the run's artifacts. Run the workflow by hand with an endpoint and a model to score those (a model run needs the repository secret `ANTHROPIC_API_KEY`).

## Case file

`golden/cases.jsonl`. The first line is the suite header (`suite`, `version`, `min_score`, field notes); every other line is one case:

| Field | Meaning |
|---|---|
| `id` | Stable case id: `HR-`, `PSA-`, `FIN-`, `X-` (cross-module), `NEG-` |
| `module` | `hr`, `psa`, `finance`, `cross` or `negative` |
| `question` | What the agent is asked, in plain words |
| `origin` | Where the case came from: `hand-written`, `persona_run` or `miss_log` |
| `negative` | `true` when the object named does not exist in Workday; the answer must say so |
| `expect` | Typed ids the answer must contain, in [kb/kb-contract.md](../kb/kb-contract.md) form: `table:worker`, `bp:hire`, `op:Staffing.Hire_Employee`, `domain:<name>`, `group:<name>`, plus `target:<table>` for the free system's target schema. `op:` compares case-insensitively, the rest exactly |
| `plan` | Reference tool calls `[tool, args]` for the scripted run |
| `justified_by` | The KB snapshot row that justifies the expectation: `{file, row}` (a CSV row with those values), `{file, contains}` (text), or `{file, absent}` (a negative: the name is not in that file) |

Version 1.0.0 has 64 cases: 18 HR, 14 PSA, 16 Finance, 8 cross-module chains and 8 negatives. All 64 pass against the map at map-4483e601a0.

The tests fail when an expected id does not resolve in the bundle the suite runs against (`mcp/data/map.json.gz`), when a justifying row is not in `kb/snapshot/`, or when a "negative" name turns up in its file. When the KB changes an id, update the case and bump `version`.

## Adding cases

Add a line, keep ids unique, set `origin` honestly (`miss_log` for a question an agent got wrong in real use, `persona_run` for one from a persona run), and point `justified_by` at the row you read. Then run the tests. A negative case needs a name that is not a real Workday name and is not in the map (`find_object` returns no exact or prefix match).

Known gap: "Project Event" is a negative example in the backlog item, but the Finance KB labels `create_project` as "Project Event" (the PSA KB says it is not a real name). It is left out until the two KBs agree.
