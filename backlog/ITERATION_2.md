# Iteration 2 addendum (read after your role brief)

This is a refresh, not a fresh start. Work in /home/user/workday-data-map (branch already synced with main).

## What now exists that did not in iteration 1
- Read-only MCP server over the map, live at /mcp with six intent tools (AI-001, done). Code in mcp/ and api/.
- Reproducible pipeline with lock file, manifest, tests and CI (MAP-001, done). See pipeline/, tests/, requirements.lock.
- Knowledge base contract and validator (MAP-002, done). See kb/kb-contract.md, kb/validate.py, kb/reports/. HR has 16 errors, PSA 7, Finance 0.
- Finance knowledge base: /mnt/project-files/finance-kb/ (read its README first). Iteration 1 Finance wishes were written without it.
- Setup and operating model assessment ("consultant in a box"): /mnt/project-files/consultant-in-a-box/ (62 checks, 15 gaps), backlog area `assessment` (ASM items).
- Spec-to-integration build engine: /mnt/project-files/integration-engine/ and engine/ in draft PR #6, backlog area `integration` (INT items).
- blueprint/ directory in the repo.
- Current backlog: BACKLOG.md / backlog.json (121 items). Statuses: AI-001, MAP-001, MAP-002 done; INT-001 in progress.
- Two contradictions between the HR and PSA designs are still undecided by the owner: agent identity (SEC-001) and auto-approval (SEC-002).

## Personas
Read your own iteration 1 file backlog/wishlists/<persona>.json and BACKLOG.md's "Do next" table. Then write backlog/wishlists/<persona>.iter2.json:
a JSON array of 4 to 7 NEW wishes only, same schema as before, ids continuing from your last (e.g. CEO-16), with `area` now allowed to be
`assessment` or `integration` too. Each wish must be something you could only ask now: a reaction to what was built, to the Finance KB,
to the assessment or integration work, or a correction ("iteration 1 got this wrong because ..."). Add a field "reacts_to" naming the
item id, file or wish it responds to. Do not repeat a wish already covered by a backlog item. Do not edit any other file.

## Product managers
Read every backlog/wishlists/*.iter2.json and your own backlog/areas/<key>.json. Update your own area file in place:
- Never change an existing item's id. Never change the status of an item that is done, in_progress or picked.
- Add items for new wishes that are yours (continue your id sequence); fold a new wish into an existing item where it fits by appending
  to its source_wishes and adjusting acceptance criteria.
- Re-rank: at most 3 items that are not done may be P0. Demote the rest. Prefer items whose dependencies are now done.
- Update depends_on where a dependency is now done or has a real id in another area.
- Remove an open question from open_questions_for_owner only if the repo now answers it; add at most one new one.
Reply with: your (up to 3) P0 items now, what you changed, and anything another PM must know. Do not edit any other file.
