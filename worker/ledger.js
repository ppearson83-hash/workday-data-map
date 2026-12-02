// Durable Object behind the WRITE_LEDGER binding (SEC-025): the append-only store of live tenant write records.
// Its only methods are append, find and verify (see mcp/ledger.js); nothing here can change or delete a record, and
// the SQLite triggers refuse UPDATE and DELETE too. One object per tenant (idFromName('tenant:<name>')).
import { DurableObject } from 'cloudflare:workers';
import { LedgerCore } from '../mcp/ledger.js';

export class WriteLedger extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    const sql = ctx.storage.sql;
    this.core = new LedgerCore((q, ...args) => sql.exec(q, ...args).toArray());
  }
  async append(record) { return this.core.append(record); }
  async find(filter) { return this.core.find(filter); }
  async verify() { return this.core.verify(); }
}
