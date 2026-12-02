# Skill: draft an Interface Spec Model from a supplier's PDF (INT-002)

Use this when a supplier's interface specification arrives as a PDF (or Word file) rather than OpenAPI, an XSD or a
field table. Those three have adapters (`ie/adapters.py`); a PDF needs reading, so a model drafts and a person checks.

## Before the model reads anything

1. Turn the PDF into text (for example `pdftotext -layout spec.pdf spec.txt`).
2. Run the PII gate on the text: `python3 -m ie ingest spec.txt > spec.safe.txt` (from `engine/`). If it exits 1,
   stop: the document holds real-looking people (a pasted sample file). Ask the supplier for a version without it.
   Only `spec.safe.txt` may go to the model. Sample data files go through the same gate.
3. If the spec has a field table, try `ie.adapters.from_field_table` on an export of that table first; use this
   skill only for what is left.

## Prompt for the model

> You are converting a supplier interface specification into the Interface Spec Model defined in
> `engine/schemas/interface_spec.md` (attached). Read the specification text (attached, already scrubbed of
> personal data) and write one `spec.yaml`.
>
> Rules:
> - Keep the supplier's field names, order and record layout exactly. One field per supplier field, including
>   constants and always-blank fields.
> - Copy types, lengths, formats, mandatory/conditional/optional status and code lists only from the text.
> - When the text does not settle something (a length, a status, a date format, which record a field belongs to,
>   whether a code list is complete), make your best reading and add `unsure: "<what is unclear and where>"` to
>   that field. Never leave a guess unmarked. Put document-wide assumptions in `supplier.source_notes`.
> - Do not add `concept`; mapping happens later against the concept library.
> - Output only the YAML.

## After the draft

1. `python3 -m ie check-spec spec.yaml` must say `valid`. It lists every field marked `unsure`.
2. A person checks each unsure field against the PDF, fixes it and deletes the `unsure` line, and records the review
   in `source_notes`. `python3 -m ie build` refuses a spec that is invalid or still has an `unsure` field.
3. Then build as usual: `python3 -m ie build <folder>`.
