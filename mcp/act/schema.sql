-- AI-002 write contract: the two stores the contract adds on top of the shared core (blueprint/core).
-- Owned by the MCP and AI module until AI-004 moves the command registry, and these tables, into a core migration.

-- Dry-run tokens. A dry-run writes here and nowhere else. Only the token's sha256 is kept, so a leaked table
-- cannot be replayed. A token is bound to one person, one agent, one command, one input and one diff, and is used once.
create table act_dry_run_token (
  token_sha256 text primary key,
  command text not null,
  person_id uuid not null,
  via_agent text,                                -- null when the person called the tool without an agent
  input_sha256 text not null,
  diff_sha256 text not null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  used_at timestamptz,
  used_with_key text);
comment on table act_dry_run_token is 'AI-002: one row per dry-run; the only table a dry-run may change.';

-- Idempotency. The first submit with a key stores its response; a repeat with the same key and the same request
-- gets that response back (replayed: true) and writes nothing. The same key with a different request is refused.
create table act_idempotency (
  person_id uuid not null,
  command text not null,
  idempotency_key text not null,
  request_sha256 text not null,
  event_id bigint not null references event_log,
  response jsonb not null,
  created_at timestamptz not null default now(),
  primary key (person_id, command, idempotency_key));
comment on table act_idempotency is 'AI-002: the stored response for each (person, command, idempotency key).';
