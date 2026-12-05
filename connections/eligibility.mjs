// May an unattended job (CONN-002) use a connection? The one check the broker calls
// (backlog/decisions/CONN-001-connection-credentials.md). Anything unknown is "no". Kept apart from server.mjs so the
// page and the broker can import it without pulling in the request handlers.
//
// - Only the service-account kinds: an Integration System User, or an API Client for Integrations with a refresh token.
// - The owner attested it belongs to an Integration System User, not a person.
// - Its last test passed (status 'ready').
// - Refresh-token connections: the last test asked Workday whose token it is (workers/me) and got "no worker"
//   (person_check 'not_worker'). A 'person' mark is sticky until the secrets change; an inconclusive check
//   (network error, 5xx, 429) is a "no".
// - ISU connections have no technical person check: Workday's SOAP sign-in says nothing about whether the user name is
//   a person's. The owner's attestation is the only control there, and the page says so.
import { METHODS } from './store.mjs';

export function jobEligibility(c) {
  let s = c?.settings || {};
  if (typeof s === 'string') { try { s = JSON.parse(s) || {}; } catch { s = {}; } }
  if (METHODS[c?.method]?.use !== 'unattended') return { eligible: false, reason: 'Authorise tokens are for interactive use only' };
  if (c.person_check === 'person') return { eligible: false, reason: 'a test found this token belongs to a person (workers/me answered)' };
  if (s.service_account !== true) return { eligible: false, reason: 'not attested as a service account' };
  if (c.status !== 'ready') return { eligible: false, reason: 'the last test did not pass' };
  if (c.method === 'refresh_token' && c.person_check !== 'not_worker') return { eligible: false, reason: 'the last test could not confirm that no person stands behind this token' };
  return { eligible: true, reason: c.method === 'isu_password' ? 'attested Integration System User (no technical person check for direct login), last test passed' : 'service account, no worker behind the token, last test passed' };
}

// CONN-002: the workflow files on main that may read through the broker (connections/broker.mjs); the owner ticks, per
// connection, which of them may use it.
export const BROKER_WORKFLOWS = Object.freeze(['capture.yml', 'migrate-run.yml', 'migrate-sync.yml', 'tenant-daily.yml', 'assessment-pull.yml']);
