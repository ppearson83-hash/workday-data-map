# Model routing by task class (AI-013)

Each kind of work a model might do is a **task class**. [routing.json](routing.json) maps every class to a **tier**, and each tier names one model, so a class's model changes in that file, with no code change. Every process also has a **no-model path**: its form.

| Class | What it is | Tier now |
|---|---|---|
| `text_to_sql` | The plain-English SQL box (`nl2sql/server.mjs`) | `free-coder` |
| `drafting` | Drafting a write command (hire, time entry, journal, time off) | `off`: drafts come from the person's own agent over MCP, or the form |
| `extraction` | Pulling fields out of a document | `off` |
| `classification` | Sorting a request into a category | `off` |
| `contract_reading` | Reading a contract for rates, dates and terms | `off` |
| `planning` | Multi-step tool use | `off`: the MCP servers run no model; the client's agent plans |

Each class's `why` in routing.json gives the reason for its tier, with the cost numbers.

## Tiers

| Tier | Model | Cost |
|---|---|---|
| `off` | None. The person uses the form | Nothing |
| `free-coder` | Workers AI `@cf/qwen/qwen2.5-coder-32b-instruct` | Free daily allowance: 60,000 / 90,909 neurons per million tokens in / out |
| `free-general` | Workers AI `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | Free daily allowance: 26,668 / 204,805 |
| `local` | A model on your own machine (default `qwen2.5-coder:7b`) | Nothing, and nothing leaves the machine |

No paid model can be listed. `paid_spend_limit` must be 0, and the only providers the lint allows are `none`, `workers-ai` and `local`. Adding a paid model later means an owner decision first, then a change to the lint.

## Changing a class's model

1. Edit the class's `tier` in routing.json and update its `why`.
2. Run `node ai/check.mjs --check`. It lints the file against the repo and prints where each class now goes.
3. Update `architecture/modules.json` if the model a feature uses has changed.

The next call uses the new tier, and its trace records the new model:

- An act agent run (`mcp/act/routed.mjs`, AI-011 trace store) records it in `agent_run.model`.
- The SQL box's log line carries `model`.

## Turning models off

There are two ways:

- Set `"models": "off"` in routing.json to turn models off everywhere.
- Set the `AI_MODELS=off` Worker variable or environment variable to turn them off for one deployment or run.

Either way every class is off:

- The SQL box says it is not switched on, for every provider (a Claude key too), and people write SQL themselves. Setting only `text_to_sql` to `off` does the same for the box.
- The eval endpoint (`/api/eval-model`) answers 503 and the eval runners (`evals/model_client.mjs`) refuse every model, so the daily suites report "skipped".
- `startRoutedRun` starts no run.
- Every process goes through its form.

`mcp/act/test/routing.test.mjs` proves this for every command in the registry. With models off, it fills in each command as the person, with no agent, and submits it (hire, time entry, the finance journal draft and time off). It then checks that the trace store holds no agent run and no tokens. The registry has no invoice command yet. When one is added, the test covers it automatically, because it fails on any registry command without a reference command.

## What the lint holds

`node ai/check.mjs --check` runs in the evals workflow. Each problem names the class or tier.

- Every class AI-013 names is configured, and has a tier that exists and a `why`.
- No paid provider, and `paid_spend_limit` is 0.
- A class with a model meets all of these:
  - an `eval` suite scores it (`act`, `sql`, `map`, `live` or `nl2sql`)
  - it lists what it `sends`
  - on Workers AI, it has a `budget_caller` with a share of the free allowance (`nl2sql/budget.mjs` `DEFAULT_SHARES`, AI-044), so it cannot use another caller's share
- Nothing SEC-010 walls off is listed in `sends`: special-category data, bank details, national IDs or pay. The gateway's redaction (`security/wall`, SEC-010) is the second line of defence.
- A class the site's Worker serves (`text_to_sql`) can use only a Workers AI tier or `off`: the Worker cannot reach a local model.
- A Workers AI tier's model is one the eval endpoint allows (`EVAL_MODELS`), at the same rate (`EVAL_RATES`). A local tier costs `[0, 0]` and names the environment variable that holds its endpoint.

## Score and cost per tier

The side-by-side release run scores both free tiers on the act and text-to-SQL suites. To run it, go to Actions, choose evals, then Run workflow on main with release_models ticked.

`evals/release/tiers.mjs` reads that run's cards and adds a table to the job summary. For each class and tier, the table shows:

- the score
- the cases scored
- the tokens
- the neurons used, in total and per case

It marks the chosen tier, so a class's `why` can be checked against the numbers. As of 2026-12-03 no model run had scored: the free allowance was spent when the first run came. So `text_to_sql`'s `why` rests on cost at the published rates, and says when to switch.

To score a local model on a class, start an OpenAI-compatible server on your machine, then run the release suite against it:

```
ollama serve &   # or llama.cpp's server, or LM Studio
LOCAL_MODEL_URL=http://127.0.0.1:11434/v1/chat/completions node evals/release/run.mjs --suite act --model local:qwen2.5-coder:7b
node evals/release/tiers.mjs
```

`LOCAL_MODEL_URL` must point at this machine. Redirects are not followed, and Ollama's `-cloud` models (which run on ollama.com) are refused, so a prompt cannot leave the machine.
