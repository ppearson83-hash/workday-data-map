// AI-009 test database: the AI-014 demo company (blueprint/demo, about 500 people with managers, HR partners and
// pay) built in PGlite through the same files blueprint/demo/build.sh applies to Postgres: core migrations, the
// autonomy policy, the core seed, PSA migrations, the PSA seed, then blueprint/demo/seed.sql. Every person gets a
// sign-in id so a test can act as anyone. Built once per process (about 10 s); each caller gets a fresh copy.
// PGlite comes from mcp/act's dependencies: npm ci --prefix mcp/act.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BP = path.join(ROOT, 'blueprint');
const need = createRequire(path.join(ROOT, 'mcp', 'act', 'package.json'));
const { PGlite } = need('@electric-sql/pglite');
const { btree_gist } = need('@electric-sql/pglite/contrib/btree_gist');
const { pgcrypto } = need('@electric-sql/pglite/contrib/pgcrypto');
const EXTENSIONS = { btree_gist, pgcrypto };
const read = (p) => fs.readFileSync(p, 'utf8');
const sqlFiles = (dir, re) => fs.readdirSync(dir).filter((f) => re.test(f)).sort().map((f) => path.join(dir, f));

async function build() {
  const db = new PGlite({ extensions: EXTENSIONS });
  await db.exec('set client_min_messages = warning');
  for (const f of sqlFiles(path.join(BP, 'core', 'migrations'), /^\d+_.*\.sql$/)) await db.exec(read(f));
  for (const f of sqlFiles(path.join(BP, 'core', 'policy'), /\.sql$/)) await db.exec(read(f));
  await db.exec(read(path.join(BP, 'core', 'seed', 'seed.sql')));
  for (const f of sqlFiles(path.join(BP, 'psa', 'migrations'), /^\d+.*\.sql$/)) await db.exec(read(f));
  await db.exec(read(path.join(BP, 'psa', 'seed', 'seed.sql')));
  await db.exec('set search_path = public');
  await db.exec(read(path.join(BP, 'demo', 'seed.sql')));
  await db.exec('update person set auth_user_id = gen_random_uuid() where auth_user_id is null');
  const dump = await db.dumpDataDir('none');
  await db.close();
  return dump;
}

let image;
/** A fresh copy of the demo company. */
export async function openDemoDb() {
  image ??= build();
  const db = new PGlite({ loadDataDir: await image, extensions: EXTENSIONS });
  await db.waitReady;
  return db;
}

/** A demo person's id from their public id (P-000238). */
export const personId = async (db, publicId) =>
  (await db.query('select id from person where public_id = $1', [publicId])).rows[0]?.id;
