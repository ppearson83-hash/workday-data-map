// SEC-016: the claims every layer in this repository sets as request.jwt.claims when it runs a statement as a person.
//
// The database's sign-in policy (core 0075: identity_provider, session_revocation) reads the verified token's iss,
// aud, app_metadata.provider, amr and sign-in time. A layer that verified a token must hand those on, or the
// database sees a session with no issuer and no second factor and gives it no person. This module is the one place
// that says which claims are forwarded. It has no dependencies, so the demo servers import it too.
//
//   sessionClaims(sub, { token, signed_in_at, via_agent, extra })
//
// sub            person.auth_user_id of the person the layer signed in (looked up by the caller).
// token          the claims of the token the layer VERIFIED (signature, expiry), as an object. Only the claims the
//                policy reads are forwarded; anything else in the token stays out of the database session.
// signed_in_at   for a layer that signs its own session (a cookie) and holds no provider token: when that session
//                started, in epoch seconds, as the layer itself verified it. Sent as iat when the token gives none.
// via_agent      the agent acting for the person, when there is one.
// extra          the layer's own claims (channel, purpose, task, a fresh auth_time from a re-authentication).
//
// A caller with neither token nor signed_in_at sends { sub } alone: a development or test harness. With a provider
// row set the database refuses that session (docs/IDENTITY.md, "Layers in this repository").
const FORWARDED = ['iss', 'aud', 'amr', 'auth_time', 'iat'];

export function sessionClaims(sub, { token = null, signed_in_at = null, via_agent = null, extra = {} } = {}) {
  if (!sub) throw new Error('sessionClaims: no subject');
  const claims = { sub };
  if (token != null) {
    if (typeof token !== 'object' || Array.isArray(token)) throw new Error('sessionClaims: token must be the verified claims object');
    // The token must be this person's own: a layer never pairs one person's sub with another's evidence.
    if (token.sub != null && token.sub !== sub) throw new Error('sessionClaims: the token is not this person\'s');
    for (const k of FORWARDED) if (token[k] != null) claims[k] = token[k];
    const provider = token.app_metadata?.provider;
    if (typeof provider === 'string') claims.app_metadata = { provider };
  }
  if (claims.iat == null && claims.auth_time == null && signed_in_at != null) {
    const at = Math.floor(Number(signed_in_at));
    if (!Number.isFinite(at) || at <= 0) throw new Error('sessionClaims: signed_in_at must be epoch seconds');
    claims.iat = at;
  }
  // The layer's own claims never replace the subject or the evidence of who issued the token and how.
  for (const [k, v] of Object.entries(extra ?? {})) if (v != null && !['sub', 'iss', 'aud', 'amr', 'app_metadata', 'via_agent'].includes(k)) claims[k] = v;
  if (via_agent) claims.via_agent = via_agent;
  return claims;
}

/** The same, for a session object { person_id, via_agent, token?, signed_in_at? } as the act engine and the gateway take. */
export const claimsOfSession = (sub, session, extra = {}) =>
  sessionClaims(sub, { token: session?.token ?? null, signed_in_at: session?.signed_in_at ?? null, via_agent: session?.via_agent ?? null, extra });
