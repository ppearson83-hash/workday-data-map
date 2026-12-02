# Real people out of sample files (SEC-022)

Suppliers asked for a sample file often send last month's real one. The integration engine's ingest step has an AI agent read the supplier's material, so a real file would put people's National Insurance numbers, bank details and pay in front of a model. Committed examples would then put them in the repo.

## The gate

Run this on every sample file before an agent or a model reads it:

```
python security/pii/detect.py check SAMPLE              # exit 1 when it holds real-looking people
python security/pii/detect.py scrub SAMPLE --out SAFE   # write a scrubbed copy, print a report; exit 1 if anything is left
```

From Python, `gate(text, name)` returns `(safe_text, report)`. Only `safe_text` goes to the model. The report names the rule and where each value was found, with the value's length only, so the report is safe to log or show to a model as well.

| Rule | Real-looking means | Never flagged (ranges no real person holds) |
|---|---|---|
| `ni_number` | a National Insurance number with a prefix HMRC can issue | first letter D, F, I, Q, U, V; second letter D, F, I, O, Q, U, V; prefixes BG, GB, KN, NK, NT, TN, ZZ (so `QQ 12 34 56 A`) |
| `iban` | an IBAN whose check digits pass mod 97 | failing check digits, and the documentation examples in `DOC_IBANS` |
| `uk_bank` | a sort code next to an 8-digit account number (same text or same record) | sort codes starting `00` |
| `email` | an address outside the reserved domains | `example.com`, `example.org`, `example.net`, `*.example`, `*.test`, `*.invalid`, `*.localhost` (RFC 2606, RFC 6761) |
| `name_with_dob` | a record (CSV row, JSON object, XML element) with a name and a date of birth that makes the person 16 to 100 | names on the generator's declared fictional list |

Formats: CSV (comma, tab or pipe), JSON, XML (Workday RaaS), and plain text line by line. A PDF has to be turned into text first.

## Generators

Every committed example and test file must come from a seeded generator that uses only the ranges in the right-hand column. The engine's generator is `engine/ie/testdata.py`, with seed 7. Its NI numbers start `QQ`, its e-mails are `personN@example.com` and its phones are in Ofcom's drama range `07700 900xxx`. Its names come from its own `FIRST` and `LAST` lists. The engine CI job (`engine.yml`) rebuilds `engine/examples/*/out` and fails when anything differs, so a hand-edited or unseeded file fails the build.

## Tests (`security/tests/test_pii_gate.py`, run in CI)

- A planted sample in CSV, JSON, XML and plain text is caught and scrubbed. No planted value appears in the scrubbed text or the report, which is everything a model or a log would see.
- Values in the safe ranges pass.
- Every file under `engine/examples/` holds no real-looking people.
- The generator's NI numbers, e-mails, phones and names come from the safe ranges.
- The SEC-003 scan (`pipeline/scan_public.py`) covers `engine/` and passes. Its allowed hits, each with a reason, are in [engine_clearances.json](engine_clearances.json).

## Left for the integration engine module

- Call `gate()` in the ingest step before any model call, and keep only the scrubbed text and the report.
- Have `engine/ie/testdata.py` export `FICTIONAL_NAMES` and state its safe ranges in its docstring. The test already prefers `FICTIONAL_NAMES` when it exists.
