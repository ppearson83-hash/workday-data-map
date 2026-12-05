# CONN-001: stored tenant connection credentials

**Decided on 2026-12-02 under Phill's standing approval, reviewed by the Security thread**, following Phill's request for a tenant picker with an Authorise button
and direct login. The Security thread reviewed it on PR #227. This record squares the stored credentials with SEC-001
(agent identity) and SEC-020 (tenant pull gate).

## Decision

`/connections` stores three kinds of credential. Each kind has one owner and one permitted use.

| Kind (method) | Whose identity it is | Owner of record | May be used for | Never used for |
|---|---|---|---|---|
| Authorise (`oauth_code`) | The person who signed in at Workday | That person | Interactive use only, by that person, through this site while they use it (CONN-003: the live MCP and Tenant health signing in through this connection's API client) | Any job, schedule or broker token. It is never a source of tokens for unattended work. |
| API Client for Integrations + refresh token (`refresh_token`) | The API client's integration identity | Named on the connection (`owner_of_record`), with its grant (`grant`), both required | Unattended **read-only** jobs under CONN-002, only through the main-only stage 2 jobs (SEC-032/034) | Acting as any person |
| Integration System User (`isu_password`) | The ISU, a service account | Named on the connection (`owner_of_record`), with the ISU's security group or domains (`grant`), both required | Unattended **read-only** SOAP and report calls under CONN-002, through the same main-only jobs | Interactive sign-in for a person |

- **Service accounts are read-only (Phill, 2026-12-02 16:04).** Phill agreed that unattended jobs may sign in as a service account, which amends SEC-001, on three conditions:
  - they only read;
  - each service account has a named owner;
  - every use is logged.

  A broker token for a `refresh_token` or `isu_password` connection is therefore never used for a tenant write. Before CONN-002 is built, its design must say how "read-only" is enforced (not only intended) and what each use logs, and the Security thread agrees it. The jobs it serves must not run in the `tenant-write` environment for these reads. Writes stay with the signed-in person (SEC-001) and the write guards below.
- **Who may open the page.** The page is locked by a GitHub sign-in limited to the owner's account, which is free and needs no payment method. Phill declined Cloudflare Zero Trust because it asks for a card. Cloudflare Access remains an optional alternative.
- **SEC-001.** Agents act as the signed-in person. An Authorise token is that person's, so it stays interactive. Unattended work runs as a named service account with a narrow grant and an accountable owner. This is SEC-001's open point 2, and the ISU and Integrations client kinds satisfy it. The owner of record and the grant are shown on the page, and every change to them is kept in the connection's history.
- **SEC-020.** A pull still meets every gate precondition. CONN-004 hands the gate a short-lived access token minted for that run, via `WDPULL_ACCESS_TOKEN`. That keeps the gate's "no standing credential in the run" rule, because the standing credential stays sealed on the Worker. The gate still checks the pinned tenant, the granted domains against the plan, and the issued notice. Only `refresh_token` or `isu_password` connections can feed it.
- **Telling a person's token from a service account's** (Security rounds 2 and 3). The "refresh token" method could be given a person's token by mistake. A connection is job-eligible only if all of these hold: the owner attests it is an Integration System User's; its last test passed; and, for a refresh token, the last `workers/me` check positively found no worker (403 or 404). A 200 marks it as a person's until the secrets change, and an unreachable or unclear answer (network error, 5xx, 429) counts as "no". An ISU has no technical check, so it rests on the attestation, owner of record and grant. `jobEligibility()` in connections/eligibility.mjs is the one check CONN-002 calls. The person mark also follows the token (L1, done 2026-12-05): a keyed hash of every token found to be a person's is kept, and that token is marked again wherever it is pasted on the same tenant, whatever a later `workers/me` answer says. CONN-002 must check `isPersonToken()` as well as `jobEligibility()`.
- **CONN-002 (broker).** Agreed with the Security thread on 2026-12-05: it is a read proxy, not a token handout. A job sends one read call and the Worker makes it, so read-only is enforced in code. It serves only `refresh_token` and `isu_password` connections (ISU in a later step), refuses `oauth_code` by design (a test holds it), and serves only GitHub OIDC callers from this repository, on `main`, from allow-listed workflows, in environment `tenant-read` (not `tenant-write`). Each call is logged, and each run is bound to one connection and its tenant. connections/README.md has the details.
- **Writes.** A connection never switches writes on. Write paths keep their own lists and guards (`WRITE_TENANTS`, SEC-002, SEC-024, SEC-034).
- **Keys.** Credentials are sealed under `CONNECTIONS_SEALING_KEY`, a secret of their own with a key id and an `_OLD` slot for rotation (connections/README.md). Rotating the live MCP's `LIVE_SEALING_KEY` does not touch them.
- **Owners.** Everyone on `CONNECTIONS_OWNERS` shares one registry and can change any connection. History records who did what.

## Reverse

Delete the connection rows, or remove `TENANT_CONNECTIONS`, `CONNECTIONS_SEALING_KEY` or the Access variables. The
page then fails closed with a 503, and nothing else reads the registry until CONN-002, -003 and -004 land.
