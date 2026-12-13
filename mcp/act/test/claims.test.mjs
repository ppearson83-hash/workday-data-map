// SEC-016: the layers in this repository hand the verified token's issuer, audience, methods and sign-in time to the
// database, so its sign-in policy (core 0075) can decide. Each claim builder is run here against the reference
// database with a provider row set, and again after the person's sessions are revoked.
//   npm ci --prefix mcp/act && node --test mcp/act/test/claims.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { openReferenceDb, uid } from '../db.mjs';
import { sessionClaims, claimsOfSession } from '../claims.mjs';
import { asSession, signInEveryone } from '../trace.mjs';
import { readEvents } from '../events.mjs';
import { asPerson } from '../../../ask/answer.mjs';

const ISS = 'https://login.directory.invalid/tenant-0000/v2.0';
const AUD = 'api://hr-core.invalid';
const now = () => Math.floor(Date.now() / 1000);
const WHO = `select coalesce(core_person_id()::text, 'nobody') as who, core_sign_in_status() ->> 'refused' as refused`;

/** What the verified token of a person who signed in with a second factor carries (plus claims the policy never reads). */
const verified = (sub, at = now() - 60, more = {}) => ({ sub, iss: ISS, aud: AUD, amr: ['pwd', 'mfa'], auth_time: at, iat: now(),
  email: 'someone@demo.invalid', name: 'Not Forwarded', ...more });

/** The demo servers' builder (apps/leave/server.mjs, apps/psa/web/server.mjs): their own signed session, no provider token. */
const appWho = async (db, personId, signedInAt) => db.transaction(async (tx) => {
  await tx.query(`select set_config('request.jwt.claims', $1, true)`, [JSON.stringify(sessionClaims(personId, { signed_in_at: signedInAt }))]);
  await tx.exec('set local role core_app');
  return (await tx.query(WHO)).rows[0];
});

async function setUp() {
  const db = await openReferenceDb();
  await signInEveryone(db);
  const person_id = await uid(db, 'person', 7);
  const sub = (await db.query('select auth_user_id as a from person where id = $1', [person_id])).rows[0].a;
  // Person 7 reads every event (an HR partner for everyone), so the event feed shows whether the session is a person.
  await db.query(`insert into role_assignment (position_id, role_code, scope)
    select a.position_id, 'hr_partner', 'all' from assignment a join employment e on e.id = a.employment_id
    where e.person_id = $1 and upper_inf(a.recorded_during)`, [person_id]);
  return { db, person_id, sub };
}
const setProvider = (db) => db.query(`insert into identity_provider (name, issuer, audience) values ('entra_id', $1, $2)`, [ISS, AUD]);
async function revoke(db, person_id) {
  const ev = (await db.query(`insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
    values ('session.revoked', 'person', $1, current_date, '{"reason": "security"}', 'seed') returning id`, [person_id])).rows[0].id;
  await db.query(`insert into session_revocation (person_id, revoked_at, reason, event_id) values ($1, clock_timestamp(), 'security', $2)`, [person_id, ev]);
}

test('only the claims the policy reads are forwarded, and never another person\'s evidence', () => {
  const c = sessionClaims('sub-1', { token: { ...verified('sub-1', 1700000000), app_metadata: { provider: 'azure', roles: ['x'] } }, via_agent: 'helper',
    extra: { channel: 'ai-009', sub: 'someone-else', iss: 'https://evil.invalid', amr: ['mfa'], via_agent: 'other', nothing: null } });
  assert.deepEqual(Object.keys(c).sort(), ['amr', 'app_metadata', 'aud', 'auth_time', 'channel', 'iat', 'iss', 'sub', 'via_agent']);
  assert.equal(c.sub, 'sub-1'); assert.equal(c.iss, ISS); assert.deepEqual(c.amr, ['pwd', 'mfa']); assert.equal(c.via_agent, 'helper');
  assert.deepEqual(c.app_metadata, { provider: 'azure' }); assert.equal(c.auth_time, 1700000000);
  assert.throws(() => sessionClaims('sub-1', { token: verified('sub-2') }), /not this person/);
  assert.throws(() => sessionClaims('sub-1', { token: 'eyJ...' }), /verified claims object/);
  assert.throws(() => sessionClaims('', {}), /no subject/);
  // A layer that signs its own session sends when it started; a harness with neither sends the subject alone.
  assert.deepEqual(sessionClaims('sub-1', { signed_in_at: 1700000000.9 }), { sub: 'sub-1', iat: 1700000000 });
  assert.throws(() => sessionClaims('sub-1', { signed_in_at: 'yesterday' }), /epoch seconds/);
  assert.deepEqual(sessionClaims('sub-1'), { sub: 'sub-1' });
  assert.deepEqual(claimsOfSession('sub-1', { person_id: 'p', via_agent: 'a' }), { sub: 'sub-1', via_agent: 'a' });
  // A token that names no subject is nobody's evidence.
  assert.throws(() => sessionClaims('sub-1', { token: { iss: ISS, aud: AUD, amr: ['mfa'], auth_time: 1700000000 } }), /not this person/);
  // A sign-in time is never the layer's free-form claim: extra cannot set or replace auth_time or iat, so no caller
  // can state a time after every revocation.
  const far = 4102444800;
  assert.equal(sessionClaims('sub-1', { token: verified('sub-1', 1000), extra: { auth_time: far } }).auth_time, 1000);
  const kept = verified('sub-1', 1000);
  assert.equal(sessionClaims('sub-1', { token: kept, extra: { iat: far } }).iat, kept.iat);
  const { auth_time: _a, ...noAuthTime } = kept;
  assert.equal('auth_time' in sessionClaims('sub-1', { token: noAuthTime, extra: { auth_time: far } }), false);
  assert.deepEqual(sessionClaims('sub-1', { signed_in_at: 1700000000, extra: { auth_time: far, iat: far } }), { sub: 'sub-1', iat: 1700000000 });
  assert.deepEqual(sessionClaims('sub-1', { extra: { auth_time: far, iat: far, channel: 'x' } }), { sub: 'sub-1', channel: 'x' });
  // A layer with its own session and no token states a re-authentication it verified itself, separately; with a
  // token it is refused (the newly verified token carries its own auth_time), and so is a time that has not come.
  assert.deepEqual(sessionClaims('sub-1', { signed_in_at: 1700000000, reauthenticated_at: 1700000500.4 }), { sub: 'sub-1', iat: 1700000000, auth_time: 1700000500 });
  assert.deepEqual(claimsOfSession('sub-1', { person_id: 'p', signed_in_at: 1700000000, reauthenticated_at: 1700000500 }), { sub: 'sub-1', iat: 1700000000, auth_time: 1700000500 });
  assert.throws(() => sessionClaims('sub-1', { token: verified('sub-1'), reauthenticated_at: now() }), /newly verified token/);
  assert.throws(() => sessionClaims('sub-1', { reauthenticated_at: far }), /in the future/);
  assert.throws(() => sessionClaims('sub-1', { reauthenticated_at: 'just now' }), /epoch seconds/);
});

test('with a provider row set, the act and ask layers are a person only when they forward the verified token', async () => {
  const { db, person_id, sub } = await setUp();
  try {
    const session = { person_id, via_agent: 'act-reference-agent', token: verified(sub) };
    const bare = { person_id, via_agent: 'act-reference-agent' };
    const before = (await readEvents(db, bare, { limit: 5 })).events.length;
    assert.ok(before > 0, 'with no policy the harness session reads events, as before');
    await setProvider(db);

    // mcp/act/trace.mjs
    assert.deepEqual((await asSession(db, session, (tx) => tx.query(WHO))).rows[0], { who: person_id, refused: null });
    assert.deepEqual((await asSession(db, bare, (tx) => tx.query(WHO))).rows[0], { who: 'nobody', refused: 'issuer' });
    assert.equal((await asSession(db, { ...session, token: verified(sub, now() - 60, { amr: ['pwd'] }) }, (tx) => tx.query(WHO))).rows[0].refused, 'mfa');
    assert.equal((await asSession(db, session, (tx) => tx.query(`select core_via_agent() as a`))).rows[0].a, 'act-reference-agent');
    // mcp/act/events.mjs: the same person reads the feed with the token, and nothing without it.
    assert.ok((await readEvents(db, { person_id, token: verified(sub) }, { limit: 5 })).events.length > 0);
    assert.equal((await readEvents(db, session, { limit: 5 })).events.length, before);
    assert.equal((await readEvents(db, bare, { limit: 5 })).events.length, 0);
    assert.equal((await readEvents(db, { person_id }, { limit: 5 })).events.length, 0);
    // ask/answer.mjs
    assert.deepEqual(await asPerson(db, person_id, async (tx) => (await tx.query(WHO)).rows[0], { token: verified(sub), purpose: 'headcount by team' }),
      { who: person_id, refused: null });
    assert.deepEqual(await asPerson(db, person_id, async (tx) => (await tx.query(WHO)).rows[0], { token: verified(sub), via_agent: 'claude', task: 't-1' }),
      { who: person_id, refused: null });
    // ask refuses to run anything when the session is not the person it was asked to run as.
    await assert.rejects(asPerson(db, person_id, async (tx) => (await tx.query(WHO)).rows[0]), /does not belong to that person/);
    await assert.rejects(asPerson(db, person_id, async () => 1, { token: verified(sub, now() - 60, { amr: ['otp'] }) }), /does not belong to that person/);
    // The demo servers hold no provider token: under a policy they are nobody (docs/IDENTITY.md says so).
    await db.query('update person set auth_user_id = id where id = $1', [person_id]);
    assert.deepEqual(await appWho(db, person_id, now() - 60), { who: 'nobody', refused: 'issuer' });
  } finally { await db.close(); }
});

test('after a revocation every layer refuses the session that signed in before it, and a new sign-in works', async () => {
  const { db, person_id, sub } = await setUp();
  try {
    await setProvider(db);
    const old = verified(sub, now() - 3600);
    assert.equal((await asSession(db, { person_id, via_agent: 'helper', token: old }, (tx) => tx.query(WHO))).rows[0].who, person_id);
    await revoke(db, person_id);
    assert.deepEqual((await asSession(db, { person_id, via_agent: 'helper', token: old }, (tx) => tx.query(WHO))).rows[0], { who: 'nobody', refused: 'revoked' });
    assert.equal((await readEvents(db, { person_id, token: old }, { limit: 5 })).events.length, 0);
    await assert.rejects(asPerson(db, person_id, async (tx) => (await tx.query(WHO)).rows[0], { token: old }), /does not belong to that person/);
    // A refreshed token keeps auth_time: the forwarded claim is what the database reads, so a new iat changes nothing.
    assert.equal((await asSession(db, { person_id, via_agent: 'helper', token: { ...old, iat: now() + 5 } }, (tx) => tx.query(WHO))).rows[0].refused, 'revoked');
    const fresh = verified(sub, now() + 2);
    assert.deepEqual((await asSession(db, { person_id, via_agent: 'helper', token: fresh }, (tx) => tx.query(WHO))).rows[0], { who: person_id, refused: null });
    assert.ok((await readEvents(db, { person_id, token: fresh }, { limit: 5 })).events.length > 0);
    assert.deepEqual(await asPerson(db, person_id, async (tx) => (await tx.query(WHO)).rows[0], { token: fresh }), { who: person_id, refused: null });
  } finally { await db.close(); }
});

test('with no provider row, a revocation still ends the demo servers\' and the harnesses\' sessions, and not for ever', async () => {
  const { db, person_id } = await setUp();
  try {
    await db.query('update person set auth_user_id = id where id = $1', [person_id]);   // as apps/leave/run.sh and apps/psa/web/run.sh do
    const started = now() - 3600;
    assert.deepEqual(await appWho(db, person_id, started), { who: person_id, refused: null });
    assert.deepEqual((await asSession(db, { person_id, via_agent: 'helper' }, (tx) => tx.query(WHO))).rows[0], { who: person_id, refused: null });
    await revoke(db, person_id);
    // The demo server's session that began before the revocation is refused; signing in again there is a new session.
    assert.deepEqual(await appWho(db, person_id, started), { who: 'nobody', refused: 'revoked' });
    assert.deepEqual(await appWho(db, person_id, now() + 2), { who: person_id, refused: null });
    // A harness that sends no sign-in time is refused for a day, not for ever (the row here is made two days old).
    assert.deepEqual((await asSession(db, { person_id, via_agent: 'helper' }, (tx) => tx.query(WHO))).rows[0], { who: 'nobody', refused: 'revoked' });
    await assert.rejects(asPerson(db, person_id, async (tx) => (await tx.query(WHO)).rows[0]), /does not belong to that person/);
    // The leave app's question page passes its session start (signed_in_at): refused when it began before the revocation.
    await assert.rejects(asPerson(db, person_id, async () => 1, { sub: person_id, signed_in_at: started }), /does not belong to that person/);
    assert.deepEqual(await asPerson(db, person_id, async (tx) => (await tx.query(WHO)).rows[0], { sub: person_id, signed_in_at: now() + 2 }), { who: person_id, refused: null });
    await db.exec(`set session_replication_role = replica; update session_revocation set revoked_at = revoked_at - interval '2 days'; set session_replication_role = origin`);
    assert.deepEqual((await asSession(db, { person_id, via_agent: 'helper' }, (tx) => tx.query(WHO))).rows[0], { who: person_id, refused: null });
    assert.deepEqual(await appWho(db, person_id, started - 3 * 86400), { who: 'nobody', refused: 'revoked' });   // a stated time before it stays refused
  } finally { await db.close(); }
});
