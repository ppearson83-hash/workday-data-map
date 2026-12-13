// AI-009: answer() takes a PGlite-shaped database (query, exec, transaction with rollback). This gives a node-postgres
// pool the same shape, so the question tool runs on a real Postgres server (apps/leave's /ask page) exactly as it
// runs on the PGlite demo company in the tests. Each transaction holds one pooled client until it ends.
//
//   const db = pgDb(pool)     pool: a pg.Pool logged in as a role that holds core_app and nothing else
export function pgDb(pool) {
  const wrap = (c) => ({
    query: (sql, params = [], opts = {}) => c.query(opts.rowMode ? { text: sql, values: params, rowMode: opts.rowMode } : { text: sql, values: params }),
    exec: (sql) => c.query(sql),
  });
  return {
    ...wrap(pool),
    async transaction(fn) {
      const c = await pool.connect();
      let ended = false;
      const tx = { ...wrap(c), async rollback() { if (!ended) { ended = true; await c.query('rollback'); } } };
      try {
        await c.query('begin');
        const out = await fn(tx);
        if (!ended) { ended = true; await c.query('commit'); }
        return out;
      } catch (e) {
        if (!ended) { ended = true; await c.query('rollback').catch(() => {}); }
        throw e;
      } finally {
        c.release();
      }
    },
  };
}
