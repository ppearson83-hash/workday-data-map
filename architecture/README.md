# Architecture tab

The explorer's **Architecture** tab (`#arch`) shows every module as one layered diagram, how the modules connect, and which AI models run where.

| File | What it is |
|---|---|
| `modules.json` | The source: layers, modules (summary, what it does, code paths, workflows, docs), connections and AI uses with evidence |
| `arch.js` | The view. Self-registers its nav button like `procmap.js`; uses `design/dist/charts.mjs` and tokens only |

`tests/test_architecture.py` keeps the page true to the repo. It fails when a module names a path, doc or workflow that no longer exists,
when an AI model id stops appearing in the file cited as evidence (for example the model constants in `nl2sql/server.mjs`),
or when a module marked `"ai": []` starts calling a model. Fix `modules.json` in the same pull request.

Adding a module: add an entry with its layer, paths and workflows, add its connections to `edges`, and list any model it calls under `ai`.
A module still in a pull request gets `"status": "in_review", "pr": N`; switch it to on main (drop both keys) when that PR merges.

Public file (SEC-003): roles and module names only, never hosts, ids, names or records from a Workday system.
