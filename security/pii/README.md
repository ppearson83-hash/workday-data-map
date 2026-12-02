# Real people out of sample files (SEC-022)

Suppliers asked for a sample file often send last month's real one. The integration engine's ingest step has an AI agent read the supplier's material, so a real file would put people's National Insurance numbers, bank details and pay in front of a model. Committed examples would then put them in the repo.

## The gate

Run this on every sample file before an agent or a model reads it:

```
python security/pii/detect.py check SAMPLE              # exit 1 when it holds real-looking people
python security/pii/detect.py scrub SAMPLE --out SAFE   # print a report; write the scrubbed copy only when nothing is left (else exit 1)
```

From Python, `gate(text, name)` returns `(safe_text, report)`. Pass `safe_text` to the model only when `report['ok']` is true; otherwise send nothing and ask the supplier for a synthetic file. The report names the rule, the place and the value's length only (a key that looks like a value is shown as `<key>`), so it is safe to log or show to a model.

The check leans to flagging. On a supplier sample a date of birth for an adult is enough on its own, and a name next to any identifier counts. A false alarm costs a scrub; a miss puts a person in front of a model.

| Rule | Real-looking means | Never flagged (ranges no real person holds) |
|---|---|---|
| `ni_number` | a National Insurance number with a prefix HMRC can issue | first letter D, F, I, Q, U, V; second letter D, F, I, O, Q, U, V; prefixes BG, GB, KN, NK, NT, TN, ZZ (so `QQ 12 34 56 A`) |
| `iban` | an IBAN whose check digits pass mod 97 | failing check digits, and the documentation examples in `DOC_IBANS` |
| `uk_bank` | a sort code next to an account number, or any value in a sort code or account number field (with or without dashes or spaces) | sort codes starting `00`, account numbers of all zeros |
| `email` | an address outside the reserved domains | `example.com`, `example.org`, `example.net`, `*.example`, `*.test`, `*.invalid`, `*.localhost` (RFC 2606, RFC 6761) |
| `name_with_dob` | a record (CSV row, JSON object, XML element) or line with a date of birth, in any common format, that makes the person 16 to 100; the names in it are flagged too | none. Our own generated files are checked with `--fictional` (the generator's vocabulary); a supplier sample never is |
| `name_with_id` | a name in the same record as any identifier above | as above |

Formats: CSV (comma, semicolon, tab or pipe; title lines above the header and headerless files too), JSON and JSON Lines (nested objects, lists, arrays of arrays, values used as keys), XML (Workday RaaS descriptors, attributes, loose text), and plain text line by line. A byte-order mark and JSON escapes are decoded first; well-formed XML is kept as it is and scrubbed in its escaped form, so the model still gets valid XML. Two-digit years, nicknames, letters beyond Latin-1 and Workday's `National_ID` are covered. Every line is also scanned whatever the shape. A PDF has to be turned into text first.

## Generators

Every committed example and test file must come from a seeded generator that uses only the ranges in the right-hand column. The engine's generator is `engine/ie/testdata.py`, with seed 7. Its NI numbers start `QQ`, its e-mails are `personN@example.com` and its phones are in Ofcom's drama range `07700 900xxx`. Its names come from its own `FIRST` and `LAST` lists. Names and dates of birth have no range a real person can't hold, so the generator's output is checked against its own vocabulary (every word in `testdata.py` and the specs) and nothing else. The engine CI job (`engine.yml`) rebuilds `engine/examples/*/out` and fails when anything differs, so a hand-edited or unseeded file fails the build.

## Tests (`security/tests/test_pii_gate.py`, run in CI)

- A planted sample in CSV, JSON, XML and plain text, and 46 other shapes real supplier files come in (from two review rounds), is caught and scrubbed. No planted value appears in the scrubbed text or the report, which is everything a model or a log would see.
- Values in the safe ranges pass.
- Every text file under `engine/` holds no real-looking people.
- The generator's NI numbers, e-mails, phones and names come from the safe ranges.
- The SEC-003 scan (`pipeline/scan_public.py`) covers `engine/` and passes. Its allowed hits, each with a reason, are in [engine_clearances.json](engine_clearances.json).

## Left for the integration engine module

- Call `gate()` in the ingest step before any model call, and keep only the scrubbed text and the report.
- Have `engine/ie/testdata.py` export `FICTIONAL_NAMES` (the test now uses every word in the generator and its specs, which is broader than it should be) and state its safe ranges in its docstring. The test already prefers `FICTIONAL_NAMES` when it exists.
