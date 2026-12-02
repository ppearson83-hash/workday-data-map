// AI-002 reference database: PGlite (Postgres in WebAssembly, in-process) with the shared core migrations and seed,
// the HR, PSA and Finance blueprint schemas, the contract's own stores (schema.sql) and the example fixtures.
// Building it takes a few seconds, so it is built once per process and each caller gets a fresh copy.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { PGlite } from '@electric-sql/pglite';
import { btree_gist } from '@electric-sql/pglite/contrib/btree_gist';
import { pgcrypto } from '@electric-sql/pglite/contrib/pgcrypto';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(HERE, '..', '..');
const BP = path.join(ROOT, 'blueprint');
const EXTENSIONS = { btree_gist, pgcrypto };
export const SCHEMAS = ['public', 'psa'];
const SEARCH_PATH = SCHEMAS.join(', ');

const read = (p) => fs.readFileSync(p, 'utf8');

// PGlite has no pgvector build, so the HR schema's one embedding column becomes real[] here. Nothing in the
// contract reads it.
function hrSchema() {
  return read(path.join(BP, 'hr', 'schema.sql'))
    .replace(/create extension if not exists vector;/i, '-- pgvector: not available in PGlite (AI-002 reference db)')
    .replace(/vector\(1536\)/g, 'real[]');
}

async function build() {
  const db = new PGlite({ extensions: EXTENSIONS });
  const mig = path.join(BP, 'core', 'migrations');
  for (const f of fs.readdirSync(mig).filter((f) => /^\d+_.*\.sql$/.test(f)).sort()) await db.exec(read(path.join(mig, f)));
  // SEC-006: the autonomy policy as security/autonomy says it now (migrate.sh applies the same file).
  const pol = path.join(BP, 'core', 'policy');
  for (const f of fs.readdirSync(pol).filter((f) => f.endsWith('.sql')).sort()) await db.exec(read(path.join(pol, f)));
  await db.exec(read(path.join(BP, 'core', 'seed', 'seed.sql')));
  await db.exec(hrSchema());
  await db.exec(read(path.join(BP, 'psa', 'schema.sql')));        // PSA-017: creates its tables in schema psa
  await db.exec('set search_path = public');                       // the PSA file prepends psa for the session
  await db.exec(read(path.join(BP, 'finance', 'schema.sql')));
  await db.exec(read(path.join(HERE, 'schema.sql')));
  await db.exec(read(path.join(HERE, 'fixtures.sql')));
  const dump = await db.dumpDataDir('none');
  await db.close();
  return dump;
}

let image;
/** A fresh reference database. Every call returns an independent copy of the same starting state. */
export async function openReferenceDb() {
  image ??= build();
  const db = new PGlite({ loadDataDir: await image, extensions: EXTENSIONS });
  await db.waitReady;
  await db.exec(`set search_path = ${SEARCH_PATH}`);                // as an app that reads PSA does (blueprint/psa/schema.sql)
  return db;
}

/** Demo ids, the same ones the core seed uses. */
export const uid = async (db, label, n) => (await db.query(`select md5($1 || ':' || $2)::uuid as id`, [label, String(n)])).rows[0].id;
