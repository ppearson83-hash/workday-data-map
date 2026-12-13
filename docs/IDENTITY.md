# Identity: sign-in, sessions and accounts (SEC-016, HR-009)

What the repository enforces about who can sign in, and what has to be set up outside it. Nothing here has been run
against a real identity provider: the tests sign in with the claims an API layer would hand over after verifying a
token, and a test double stands in for the directory.

## What the database enforces (core migration 0075)

| Rule | Where | Test |
|---|---|---|
| A token is a person only when its `iss` is the configured provider's, its `aud` holds the configured audience (when set), `app_metadata.provider` names the configured directory (when set) and its `amr` holds a configured second-factor method | `identity_provider`, `core_person_id()` | `blueprint/core/tests/test_sign_in_policy.py` |
| Password sign-in is off: a token whose `amr` is only `pwd` (or `password`) is nobody, and a password can never be listed as a second factor | check constraint on `identity_provider.mfa_methods` | same |
| An unknown directory user (a `sub` on no `person.auth_user_id`) gets no person record and reads nothing | `core_person_id()`; signing in never inserts a person | same |
| A production database with no provider row gives nobody a person | `core_sign_in_refusal()` reads `environment_gate.tier` | same |
| A termination ends the leaver's sessions and agent tokens from the day after the last day, or at once when that has passed | `session_revocation`, written by the `worker.terminated` event | same (timed) |
| A security admin, in person, ends someone's sessions at once | `core_revoke_sessions(person, reason)` | same |
| Roles follow the position, so a Change Job moves them | `role_assignment.position_id` (0009) | same, and `test_access.py` |
| A delegated approval is dated (a year at most), names the delegator and the delegation on the decision, and is never the requester's own | `task_delegation`, `inbox_access` (0020), `sod_rule no_self_approval` (0021) | same, and `test_inbox.py` |

A refused token is still a signed-in application session with no person. Every row policy and command reads
`core_person_id()`, so it sees nothing and can do nothing; it never falls back to the owner's or a job's rights.
`select core_sign_in_status()` returns the reason for the caller's own token (`unknown_user`, `issuer`, `audience`,
`provider`, `mfa`, `no_provider`, `revoked`) so a page can ask the person to sign in again with their second factor.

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

`mfa_methods` defaults to `mfa`, `otp`, `hwk` (RFC 8176). Choose it from what the issuer really puts in `amr`:

- A directory token names the methods used (`pwd` and `mfa` together after a password plus a second factor).
- A broker's token names the broker's own methods. A broker that only relays the directory's sign-in (`oauth`,
  `sso/saml`) does not say whether the directory asked for a second factor. Listing such a method means trusting the
  directory's own enforcement (conditional access, 2-step verification) and should be a recorded decision; the
  stricter choice is a second factor at the broker (`totp`).

## Accounts follow HR events (core migration 0076)

| Rule | Where | Test |
|---|---|---|
| A completed hire creates the directory account; a job change updates it; a termination disables it from the day after the last day | outbox topics `provision.account`, `provision.account_update`, `provision.account_close`; `blueprint/core/jobs/directory_sync.py` | `blueprint/core/tests/test_directory_sync.py` (timed) |
| The handler is the integration engine's SCIM example, 12 of 12 fields resolved, not a second connector | `core_directory_extract()` holds `engine/examples/scim/out/blueprint/extract.sql`; the engine renders and validates each User; an unsigned mapping sends nothing | same, and `engine/tests/test_blueprint.py` |
| Every call is on the outbox row with its result; a failed call is retried, then listed with its error, and never touches the HR event | `outbox.result`, `core_integration_failures()` | same |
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
   `PUT`) with a provisioning token. Whether the customer's directory accepts that for its own users has to be
   checked with their identity team before go-live, and has not been checked here: Entra ID's SCIM support is mainly
   for provisioning out to applications and its inbound provisioning API takes SCIM bulk requests, and Google
   Workspace manages users through its own Directory API. Where the directory does not take these calls, the choices
   are an identity product in front of it that does, or a second transport for the same engine mapping. Nothing in
   this repository schedules the job, the committed engine example is unsigned (INT-015), and a pre-hire gets an
   account on the hire date, not before.
7. **Proof against a live tenant.** The acceptance criterion "a user without MFA cannot obtain a session" is met here
   as "a token without a second factor is not a session". Whether the provider issues such a token at all has to be
   checked in the customer's tenant.
