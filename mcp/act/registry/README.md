# Command registry (AI-004)

One file per write command in [commands/](commands/), shared by HR, PSA and Finance. Everything that must agree
with the command is generated from it, so nothing drifts:

| Generated file | What it is | Used by |
|---|---|---|
| `generated/commands.mjs` | The act input schema, a generated request validator and the examples | The command modules in `../commands/`, so the engine validates requests from the registry |
| `generated/tools.json` | MCP tool definitions (JSON Schema 2020-12; dates are `string` with `format: date`) | MCP servers that expose act commands |
| `generated/docs/*.md` | One documentation page per command, and an index | People |

Never edit `generated/`. Edit the entry, then run:

```sh
node mcp/act/registry/build.mjs          # lint, then regenerate
node mcp/act/registry/build.mjs --check  # CI: lint, and fail if generated/ differs from a fresh build
npm ci --prefix mcp/act && node --test mcp/act/registry/test/registry.test.mjs
```

## An entry

`id` (as in security/autonomy/commands.csv), `module`, `title`, `summary`, `description`, `implementation` (the
command module that plans the change), `approval` (`tier`, `rule` when rule_completed, `approver`, `agent`),
`fields` and `examples`.

A field has `name`, `type` (`string`, `number`, `integer`, `boolean`, `date`, `array`), `description`, and optionally
`required`, `enum`, `format` (`email`), `minimum`, `maximum`, `max_length`, and for arrays `min_items`, `max_items` and
`items` (the fields of each item). An example has `title`, `input` and optionally `use`: `valid`, `variant` and
`out_of_policy` examples are the inputs the AI-002 conformance kit runs, so a registry command needs no test code of
its own.

## The lint

Each failure names the command and the rule.

| Rule | Fails when |
|---|---|
| R1 | More than 30 input fields (fields inside arrays count) |
| R2 | No example |
| R3 | No approval behaviour (tier, approver, agent), or rule_completed with no rule |
| R4 | An example fails the generated validator |
| R5 | The command is not in security/autonomy/commands.csv, or its tier differs from it |
| R6 | An unknown type; a field name that is missing, repeated or not lower_snake_case; no description; a limit that is not a number or does not apply to the type; an enum that is not plain text; a format other than email; an array with no item fields |
| R7 | The id is not module/name, the file is not named after it, two commands share an MCP tool name, or the implementation does not exist |

The tier is never decided here: security/autonomy/commands.csv (SEC-002) is the source and R5 checks the entry agrees.
