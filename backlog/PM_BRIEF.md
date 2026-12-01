# Product manager brief (shared by every PM agent)

Read backlog/PERSONA_BRIEF.md first for the concept and what exists.

## Areas (one PM each)
| key | Area | Owns |
|---|---|---|
| data-map | Data map and explorer | The static explorer, pipeline, Parquet data, knowledge base quality and joins (table -> BP -> API -> security) |
| hr | HR system | Hire to retire in the target system |
| finance | Finance system | GL, AP/AR, close, budgets; the Finance knowledge base itself (not built yet) |
| psa | PSA system | Projects, staffing, time, expenses, billing, revenue recognition |
| ai-platform | AI/agent platform and MCP | MCP server over the map, agent tools, evals, semantic search, agent runtime |
| security | Security and trust | Roles, RLS, audit, privacy, agent identity, hosting/tenant-data safeguards |

## Your job
1. Read ALL files in backlog/wishlists/*.json. Take every wish whose `area` is yours, plus wishes filed elsewhere that are really yours.
2. Dedupe and merge into 10 to 16 backlog items. Keep the persona wish ids each item came from.
3. Size and score each item. value 1-5 (how many personas want it, how much it unlocks), effort S/M/L/XL
   (S = one thread in under a day, M = one thread of a few days, L = several threads, XL = needs splitting first).
   priority: P0 = do next (max 3 per area), P1 = soon, P2 = later, P3 = parked.
   Prefer small items that unblock others and that can be verified. Split anything XL into a first slice.
4. Write acceptance criteria that a reviewer can check without trusting the builder (3 to 5 per item, observable).
5. Note dependencies using item ids, including items you expect other areas to own (write them as "<area>: <short name>").
Do not build anything. Do not edit any file except your own output file.

## Output
ONE JSON file at backlog/areas/<key>.json:
{
  "area": "<key>", "vision": "2 sentences", "open_questions_for_owner": ["max 3, decisions only Phill can make"],
  "items": [{
    "id": "<PREFIX>-001", "title": "...", "type": "explore | build | safeguard | research",
    "problem": "1-2 sentences", "outcome": "what exists when done",
    "personas": ["ceo", ...], "source_wishes": ["CEO-03", ...],
    "value": 1-5, "effort": "S|M|L|XL", "priority": "P0|P1|P2|P3",
    "acceptance_criteria": ["..."], "depends_on": ["..."], "evidence": "KB file/object", "status": "proposed"
  }]
}
Id prefixes: data-map MAP, hr HR, finance FIN, psa PSA, ai-platform AI, security SEC, assessment ASM, integration INT, tenant-health TH.
Validate the JSON with python -m json.tool. Reply with your three P0 items and open questions only.
