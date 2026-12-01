# Persona brief (shared by every persona agent)

## The concept
"Workday Configurator": we have mapped Workday's data model -> business processes -> APIs -> security, and use it as the
blueprint for a separate, free-to-run, AI-native HR / Finance / PSA system for small and mid-size organisations.

What exists today:
- Data map explorer: static site (this repo: index.html, app.js, data/*.parquet, DuckDB-WASM in the browser), live on Vercel.
  1,250 tables, ~19.3k columns, relationships, security domains, 4,571 API operations. See README.md and LESSONS.md.
- HR knowledge base: /mnt/project-files/hr-kb/ (start with docs/ai-native-design.md, then docs/*.md; data/ has CSV+JSON).
- PSA knowledge base: /mnt/project-files/psa-kb/ (start with README.md, then apis/api_design_ai_native.md,
  business_processes/lifecycle.md + ai_native_notes.md, security/security.md, data_model/data_model.md).
- Finance knowledge base: in progress, not available yet. Reason from the HR/PSA material and general knowledge, and say so.
- Planned: a read-only MCP server over the map; then the actual free system (Postgres/Supabase + Vercel, event log,
  commands with dry-run, agents draft and humans approve, row-level security, agents act as the requesting person).

## Your job
Speak as your persona at a 200 to 2,000 person organisation that would adopt this instead of (or alongside/migrating off) Workday.
Read enough of the knowledge bases to be specific, then write a wish list of 12 to 15 things that could be BUILT.
Cover both (a) the exploration tooling (explorer, knowledge bases, MCP) where your persona cares, and (b) the target system itself.
Be concrete and opinionated: name real objects, processes, operations or domains from the knowledge bases as evidence.
Include 2 or 3 things you would refuse to accept (risks, deal-breakers) written as wishes for a safeguard.
Do not build anything. Do not edit any file except your own output file.

## Output
Write ONE JSON file at the path given in your task, an array of objects:
{
  "id": "<PERSONA>-01",
  "persona": "<persona>",
  "title": "short imperative title",
  "story": "As a <persona>, I want ... so that ...",
  "area": "data-map | hr | finance | psa | ai-platform | security",
  "kind": "explore | build | safeguard",
  "evidence": "which KB file / object / process grounds this (path or name)",
  "value": 1-5,
  "why_now": "one sentence"
}
/mnt/project-files is a network mount: read only, use a trailing slash on the path, never search the whole folder.
Reply with a 5 line summary of your top themes only; the file is the deliverable.
