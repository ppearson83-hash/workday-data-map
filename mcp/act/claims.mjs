// SEC-016: the claims every layer in this repository sets as request.jwt.claims when it runs a statement as a person.
//
// The database's sign-in policy (core 0075: identity_provider, session_revocation) reads the verified token's iss,
// aud, app_metadata.provider, amr and sign-in time. A layer that verified a token must hand those on, or the
// database sees a session with no issuer and no second factor and gives it no person. This module is the one place
// that says which claims are forwarded. It has no dependencies, so the demo servers import it too.
//
//   sessionClaims(sub, { token, signed_in_at, reauthenticated_at, via_agent, extra })
//
// sub            person.auth_user_id of the person the layer signed in (looked up by the caller).
// token          the claims of the token the layer VERIFIED (signature, expiry), as an object. Only the claims the
//                policy reads are forwarded; anything else in the token stays out of the database session.
// signed_in_at   for a layer that signs its own session (a cookie) and holds no provider token: when that session
//                started, in epoch seconds, as the layer itself verified it. Sent as iat when the token gives none.
// reauthenticated_at  for the same kind of layer (no provider token): when the person last proved who they are again,
//                in epoch seconds, as the layer itself verified it. Sent as auth_time. Refused beside a token: with a
//                provider, a re-authentication is a newly verified token, whose own auth_time is forwarded.
// via_agent      the agent acting for the person, when there is one.
// extra          the layer's own claims (channel, purpose, task). Never the subject, the issuer's evidence or a sign-in
//                time: sub, iss, aud, amr, app_metadata, auth_time, iat and via_agent in extra are dropped, so no
//                caller-supplied value can move a session past a revocation.
//
// A caller with neither token nor signed_in_at sends { sub } alone: a development or test harness. With a provider
// row set the database refuses that session (docs/IDENTITY.md, "Layers in this repository").
const FORWARDED = ['iss', 'aud', 'amr', 'auth_time', 'iat'];
const NOT_EXTRA = ['sub', 'iss', 'aud', 'amr', 'app_metadata', 'auth_time', 'iat', 'via_agent'];
const SKEW = 300;   // seconds a layer's clock may run ahead; the database allows the same (core_sign_in_refusal)

const epoch = (v, name) => {
  const at = Math.floor(Number(v));
  if (!Number.isFinite(at) || at <= 0) throw new Error(`sessionClaims: ${name} must be epoch seconds`);
  return at;
};

export function sessionClaims(sub, { token = null, signed_in_at = null, reauthenticated_at = null, via_agent = null, extra = {} } = {}) {
  if (!sub) throw new Error('sessionClaims: no subject');
  const claims = { sub };
  if (token != null) {
    if (typeof token !== 'object' || Array.isArray(token)) throw new Error('sessionClaims: token must be the verified claims object');
    // The token must be this person's own: a layer never pairs one person's sub with another's evidence.
    // A token that names no subject is nobody's evidence, so it is refused too.
    if (token.sub !== sub) throw new Error('sessionClaims: the token is not this person\'s');
    if (reauthenticated_at != null) throw new Error('sessionClaims: with a token, a re-authentication is a newly verified token');
    for (const k of FORWARDED) if (token[k] != null) claims[k] = token[k];
    const provider = token.app_metadata?.provider;
    if (typeof provider === 'string') claims.app_metadata = { provider };
  }
  if (claims.iat == null && claims.auth_time == null && signed_in_at != null) {
    claims.iat = epoch(signed_in_at, 'signed_in_at');
  }
  if (reauthenticated_at != null) {
    const at = epoch(reauthenticated_at, 'reauthenticated_at');
    if (at > Date.now() / 1000 + SKEW) throw new Error('sessionClaims: reauthenticated_at is in the future');
    claims.auth_time = at;
  }
  // The layer's own claims never replace the subject, the evidence of who issued the token and how, or when the person
  // signed in: a sign-in time comes only from the verified token, signed_in_at or reauthenticated_at.
  for (const [k, v] of Object.entries(extra ?? {})) if (v != null && !NOT_EXTRA.includes(k)) claims[k] = v;
  if (via_agent) claims.via_agent = via_agent;
  return claims;
}

/** The same, for a session object { person_id, via_agent, token?, signed_in_at?, reauthenticated_at? } as the act engine and the gateway take. */
export const claimsOfSession = (sub, session, extra = {}) =>
  sessionClaims(sub, { token: session?.token ?? null, signed_in_at: session?.signed_in_at ?? null,
    reauthenticated_at: session?.reauthenticated_at ?? null, via_agent: session?.via_agent ?? null, extra });
