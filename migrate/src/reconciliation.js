// INT-023: the reconciliation report shape every loader of a staging run writes, whatever the target. Same keys and
// rules as staging/reconciliation.py: source_rows and source_sha256 come from the run's manifest, so two loaders of
// one run report the same source counts; balanced says every staged row is accounted for. Counts and reasons only.
export const SHAPE = 'staging-reconciliation/1';

export function reconciliation({ entity, target, mode, runId, table, manifestEntry, toCreate, toUpdate, unchanged, rejected }) {
  const rej = Object.fromEntries(Object.entries(rejected || {}).filter(([, v]) => v).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([k, v]) => [k, Number(v)]));
  const rows = Number(manifestEntry.rows);
  const accounted = toCreate + toUpdate + unchanged + Object.values(rej).reduce((a, b) => a + b, 0);
  return { shape: SHAPE, entity, target, mode, run_id: runId, table, source_rows: rows, source_sha256: manifestEntry.sha256,
    to_create: toCreate, to_update: toUpdate, unchanged, rejected: rej, balanced: accounted === rows };
}
