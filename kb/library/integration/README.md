# Integration concept library (KB contract 1.1)

A keyed, flat copy of the integration engine's concept library, so each concept joins to the map with the same keys HR, PSA and Finance use. The master stays `engine/knowledge/concepts.yaml`, owned by the integration engine; do not edit `concepts.csv` by hand.

Regenerate after any change to concepts.yaml:

```
python3 -m kb.integration_concepts
python3 -m kb.gen_manifest kb/config/integration.json kb/library/integration
python3 -m kb.validate --all --report-dir kb/reports
```

`source.json` holds the sha256 of concepts.yaml; a test fails when the two differ.

One row per concept and Workday source, best first (`rank`). `table_id`, `column_ref` and `op_id` are contract keys. `op_id` comes from the first step of `ws_path`; an operation the API catalog does not list (`Get_Payment_Elections`) stays in `ws_operation` with `op_id` empty. A concept with no Workday source in the core catalog has one row with `rank` 0 and the engine's note. The report is [`kb/reports/integration.md`](../../reports/integration.md).
