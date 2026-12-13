# Identity: sign-in, sessions and accounts (SEC-016, HR-009)

What the repository enforces about who can sign in, and what has to be set up outside it. Nothing here has been run
against a real identity provider: the tests sign in with the claims an API layer would hand over after verifying a
token, and a test double stands in for the directory.

## What the database enforces (core migration 0075)

| Rule | Where | Test |
|---|---|---|
| A token is a person only when its `iss` is the configured provider's, its `aud` holds the configured audience (when set), `app_metadata.provider` names the configured directory (when set), its `amr` shows a configured second factor and it states a sign-in time (`auth_time`, an `amr` timestamp or `iat`) | `identity_provider`, `core_person_id()` | `blueprint/core/tests/test_sign_in_policy.py` |
| A one-time code or a hardware key on its own is one factor: `otp`, `sms`, `tel`, `hwk`, `swk`, `pop` and `sc` count, when listed, only beside a different kind of factor in the same token (a password, a biometric, the directory's own sign-in) | `core_token_second_factor()` | same |
| Password sign-in is off: a token whose `amr` is only `pwd` (or `password`) is nobody, and a password can never be listed as a second factor | check constraint on `identity_provider.mfa_methods` | same |
| An unknown directory user (a `sub` on no `person.auth_user_id`) gets no person record and reads nothing | `core_person_id()`; signing in never inserts a person | same |
| A production database with no provider row gives nobody a person | `core_sign_in_refusal()` reads `environment_gate.tier` | same |
| A termination ends the leaver's sessions and agent tokens from the day after the last day (midnight UTC), or at once when that has passed. A rehire that has not started does not stop it; once a rehire starts, the old revocation refuses nothing | `session_revocation`, written by the `worker.terminated` event | same (timed) |
| A security admin, in person, ends someone's sessions at once | `core_revoke_sessions(person, reason)` | same |
| Roles follow the position, so a Change Job moves them | `role_assignment.position_id` (0009) | same, and `test_access.py` |
| A delegated approval is dated (a year at most), names the delegator and the delegation on the decision, and is never the requester's own | `task_delegation`, `inbox_access` (0020), `sod_rule no_self_approval` (0021) | same, and `test_inbox.py` |

A refused token is still a signed-in application session with no person. Every row policy and command reads
`core_person_id()`, so it sees nothing and can do nothing; it never falls back to the owner's or a job's rights.
`select core_sign_in_status()` returns the reason for the caller's own token (`unknown_user`, `issuer`, `audience`,
`provider`, `mfa`, `sign_in_time`, `no_provider`, `revoked`) so a page can ask the person to sign in again with their second factor.

### Setting the policy

The schema owner writes the one row; every change is a `sign_in.policy_changed` event.

```sql
-- Tokens issued by the directory itself (OIDC): amr is a list of strings.
insert into identity_provider (name, issuer, audience)
values ('entra_id', 'https://login.microsoftonline.com/<tenant id>/v2.0', '<application id>');

-- Tokens issued by a broker (Supabase Auth) after the directory signed the person in.
insert into identity_provider (name, issuer, audience, broker_provider, mfa_methods)
values ('entra_id', 'https://<project ref>.supabase.co/auth/v1', 'authenticated', 'azure', '{totp}');
```

`mfa_methods` defaults to `mfa` alone (RFC 8176: the issuer's own statement that more than one factor was used).
Choose it from what the issuer really puts in `amr`:

- A directory token names the methods used (`pwd` and `mfa` together after a password plus a second factor).
- A one-time code is not a second factor on its own. Supabase's email and phone code sign-in issues a token whose
  only method is `otp`: one factor (the inbox or the phone). The same holds for a hardware key (`hwk`): possession of
  one thing. So `otp`, `sms`, `tel`, `hwk`, `swk`, `pop` and `sc` are not in the default, and when the owner lists
  one it counts only when the same token also names a different kind of factor: something known (`pwd`, `password`,
  `pin`, `kba`), something the person is (`fpt`, `face`, `iris`, `retina`, `vbm`) or the directory's own sign-in
  (`oauth`, `sso/saml`, `wia`). `amr: ["otp"]` is refused however the row is set; `amr: ["pwd", "otp"]` is accepted
  when `otp` is listed. A refresh entry (`token_refresh`) is bookkeeping and never counts.
- A broker's token names the broker's own methods. A broker that only relays the directory's sign-in (`oauth`,
  `sso/saml`) does not say whether the directory asked for a second factor. Listing such a method means trusting the
  directory's own enforcement (conditional access, 2-step verification) and should be a recorded decision; the
  stricter choice is a second factor at the broker (`totp`).

`broker_provider` is not proof of how this session signed in. In Supabase Auth `app_metadata.provider` is the provider
the account was first created with; it stays `azure` when the same account later signs in with an emailed code or a
password, if the broker still allows those. The check keeps out accounts that were never created through the
directory, and nothing more. What says how this session signed in is the session's own `amr` (`oauth`, `sso/saml`,
`totp`), which is why `mfa_methods` is read from `amr`, and why every other sign-in method must be turned off at the
broker (item 1 below).

The token must also say when the person signed in (`auth_time`, the newest `amr` timestamp, or `iat`). Under a
policy a token with none, with a number that is not a date, or with a time more than five minutes ahead of the
database's clock is refused (`sign_in_time`): a future sign-in would sit after every revocation still to come. With no
provider row a future time counts as no time at all (see below).

### Revocation and coming back

- A token signed in before `revoked_at` is refused from `revoked_at` on; one signed in after it is a new session.
- A termination's revocation holds while the person has no job running today. When a rehire starts (or the
  termination is undone) the person is a worker again and the old row refuses nothing; the row itself stays.
  A security admin's revocation is not lifted by a job: only a new sign-in gets past it.
- With no provider row (development, tests, the demo servers) a token may carry no sign-in time. It cannot be placed
  before or after a revocation, so it is refused by a termination's revocation while that holds and by a security
  revocation for one day (longer than an access token should live), and never for ever.

## Layers in this repository

Every layer here that runs a statement as a person builds `request.jwt.claims` with `mcp/act/claims.mjs`, which
forwards from the verified token only what the policy reads: `iss`, `aud`, `amr`, `auth_time`, `iat` and
`app_metadata.provider`. `mcp/act/test/claims.test.mjs` runs each builder with a provider row set and after a
revocation.

| Layer | Identity it holds | What it sends |
|---|---|---|
| `mcp/act/events.mjs` (event feed), `mcp/act/trace.mjs` (model gateway) | `session.token`: the claims of the token the HTTP layer in front verified | the forwarded claims, plus `via_agent` |
| `ask/answer.mjs` (people questions) | the `token` option, the same claims | the forwarded claims, plus channel, purpose and `via_agent` |
| `apps/leave/server.mjs`, `apps/psa/web/server.mjs` (demo servers) | their own signed cookie, which holds when the session started | `sub` and that start as `iat`; a re-authentication the server itself checked adds `auth_time` (`reauthenticated_at`, refused beside a token) |

Known gaps, stated plainly:

- **No layer in this repository verifies a provider's token.** `mcp/act` and `ask` are libraries: they forward what
  their caller says it verified. The HTTP layer that checks the signature and expiry and passes `session.token` is
  not here (item 2 below). A caller that passes no token sends `sub` alone, and with a provider row set that session
  is nobody.
- **The demo servers have a demo sign-in** (a work email, no password; they bind 127.0.0.1 and must never be
  deployed). They hold no issuer and no second factor, so with a provider row set, or in a production-tier database,
  everyone signed in to them is nobody. That is intended. Their sessions do end on a revocation, by start time:
  each request first asks the database whether the session is still a person and signs it out if not (the leave
  pages of migration 0010 read `app.person_id`, which the policy never sees, so the server checks before them).
- **Development and test harnesses send `sub` alone**: `mcp/act/trace_demo.mjs`, `blueprint/demo/walk.py`,
  `evals/sql/pack.mjs`, the eval runners and the test suites. They run against databases with no provider row.
- **The act engine's reference implementation** (`mcp/act/engine.mjs`, on PGlite) takes `session.person_id` from its
  caller and writes as the database owner; it does not ask `core_person_id()`, so the sign-in policy and revocations
  are not checked there. A deployment's engine must run its statements as the person, as the event feed and the
  gateway do.

## Accounts follow HR events (core migration 0076)

| Rule | Where | Test |
|---|---|---|
| A completed hire creates the directory account; a job change updates it; a termination disables it from the day after the last day; a rescind of any of them updates the account at once | outbox topics `provision.account`, `provision.account_update`, `provision.account_close`; `blueprint/core/jobs/directory_sync.py` | `blueprint/core/tests/test_directory_sync.py` (timed) |
| The handler is the integration engine's SCIM example, 12 of 12 fields resolved, not a second connector | `core_directory_extract()` holds `engine/examples/scim/out/blueprint/extract.sql`; the engine renders and validates each User; an unsigned mapping sends nothing | same, and `engine/tests/test_blueprint.py` |
| Every call is on the outbox row with its result; a failed call is retried, then listed with its error, and never touches the HR event | `outbox.result`, `core_integration_failures()` (directory messages only) | same |
| The lists are read by security admins and by HR admins for everyone (scope all), not by an HR admin for one org; a security admin is not told why a worker is not employed | `core_directory_reader()`, `directory_account` policy | same |
| One run at a time: a second instance sends nothing | `core_directory_lock()`, held for the whole run | same |
| An erasure clears the sign-in name held for the person, and a later listing does not bring it back | trigger on `person` inside `core_erase` (0067), `core_directory_erased()` | same |
| The reconciliation lists active accounts with no active employment and active employments with no account | `directory_account`, `core_directory_reconciliation()` | same (empty after a full sync of the demo data; a seeded orphan and a seeded worker with no account are both listed) |

The directory in those tests is a small SCIM server inside the test process. The job, its settings and its service
account are in `blueprint/core/jobs/README.md`.

## What stays outside the repository

1. **The provider itself.** Registering the application in Entra ID or Google Workspace, requiring a second factor
   there for every user (a conditional access policy; enforced 2-step verification), and turning off every other
   sign-in method at the broker (email and password, magic links, other social providers). The database refuses a
   password-only token, but the provider is what stops one being issued.
2. **Signature, expiry and audience checks.** The API layer (PostgREST, Supabase or the MCP server) verifies the
   token before any claim reaches `request.jwt.claims`. The database trusts those claims and nothing else. Token
   lifetime is set there too; keep access tokens short (an hour or less).
3. **Linking a directory user to a person.** `person.auth_user_id` is set by HR's hire or by the owner. There is no
   self-registration, and none should be added.
4. **Closing the refresh path for a leaver.** A revocation refuses tokens signed in before it. A leaver who can still
   sign in afresh gets a new session (with no role, and only their own record). Disabling the directory account is
   what prevents that; HR-009's SCIM handler does it from the termination event (below), and the broker's own
   sessions should be ended there as well.
5. **Admin sign-in to the hosting provider** (the Supabase dashboard, the database owner's login) is not a token
   session and is not covered here: `environment_gate.admin_mfa_reviewed_on` (SEC-014) records its review.
6. **The SCIM endpoint and its schedule.** The handler speaks plain SCIM 2.0 `/Users` (find by `externalId`, `POST`,
   `PUT`) with a provisioning token. `PUT` replaces the whole resource (RFC 7644, 3.5.1): an attribute the directory
   holds that the engine's mapping does not send (a phone number someone typed in the directory, group membership
   kept on the user, a second email) is cleared by a server that follows the RFC. Check this with the customer's
   identity team before the first run; where the directory keeps attributes of its own, the transport needs `PATCH`
   with the mapped attributes only, which is not built. The job never deletes an account: after an erasure the
   directory's own copy is the directory's to delete, and the job must run as one instance
   (`blueprint/core/jobs/README.md`). Whether the customer's directory accepts that for its own users has to be
   checked with their identity team before go-live, and has not been checked here: Entra ID's SCIM support is mainly
   for provisioning out to applications and its inbound provisioning API takes SCIM bulk requests, and Google
   Workspace manages users through its own Directory API. Where the directory does not take these calls, the choices
   are an identity product in front of it that does, or a second transport for the same engine mapping. Nothing in
   this repository schedules the job, the committed engine example is unsigned (INT-015), and a pre-hire gets an
   account on the hire date, not before.
7. **Proof against a live tenant.** The acceptance criterion "a user without MFA cannot obtain a session" is met here
   as "a token without a second factor is not a session". Whether the provider issues such a token at all has to be
   checked in the customer's tenant.
