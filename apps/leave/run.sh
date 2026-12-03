#!/usr/bin/env bash
# HR-021: one command from a clean checkout to the leave pages on http://127.0.0.1:4100/
#   apps/leave/run.sh                 start Postgres in Docker (the CI image), migrate, seed, serve
#   PGHOST=... apps/leave/run.sh      use an existing Postgres instead (a user that can create databases and roles)
#   apps/leave/run.sh --no-serve      prepare the database only (CI uses this, then starts the server itself)
# Env: LEAVE_DB (default leave_demo), LEAVE_PORT (default 4100). Running it again reuses the database.
set -euo pipefail
cd "$(dirname "$0")/../.."
SERVE=1; [ "${1:-}" = "--no-serve" ] && SERVE=0
DB="${LEAVE_DB:-leave_demo}"
IMAGE="${BLUEPRINT_PG_IMAGE:-pgvector/pgvector:0.8.0-pg16@sha256:a132765ec351c65111b5b675928a3a0515a466a40f97277329db8b8209ad8bc9}"  # same image as CI and blueprint/check
command -v psql >/dev/null || { echo "Needs the Postgres client tools (psql)." >&2; exit 2; }
command -v node >/dev/null || { echo "Needs Node 20 or later." >&2; exit 2; }

if [ -z "${PGHOST:-}" ]; then
  command -v docker >/dev/null || { echo "Docker not found. Install it, or set PGHOST/PGUSER/PGPASSWORD to a Postgres 16 server." >&2; exit 2; }
  PORT="${LEAVE_PG_PORT:-55433}"; NAME=leave-demo-pg
  if ! docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
    docker run -d --rm --name "$NAME" -e POSTGRES_PASSWORD=postgres -p "127.0.0.1:$PORT:5432" "$IMAGE" >/dev/null
    echo "started Postgres in Docker ($NAME, port $PORT); stop it with: docker stop $NAME"
  fi
  export PGHOST=127.0.0.1 PGPORT="$PORT" PGUSER=postgres PGPASSWORD=postgres
  for _ in $(seq 60); do pg_isready -q -d postgres && break; sleep 1; done
fi

if [ "$(psql -X -A -t -d postgres -c "select count(*) from pg_database where datname = '$DB'")" = 0 ]; then
  psql -X -q -d postgres -c "create database \"$DB\""
fi
blueprint/core/migrate.sh -d "$DB"
blueprint/core/seed.sh -d "$DB" | tail -1
# Demo sign-in (until SEC-005's identity provider): each seeded person's token subject is their own id, and the
# server sends it as request.jwt.claims, so the core records the signed-in person (SEC-028, FIN-023).
psql -X -q -v ON_ERROR_STOP=1 -d "$DB" -c "update person set auth_user_id = id where auth_user_id is null"
# Demo roles (HR-007's headcount page): Demo Person 18 holds the manager role over their own org subtree, so their
# page shows their part of the organisation. Without a role, a person sees only their own row.
psql -X -q -v ON_ERROR_STOP=1 -d "$DB" <<'SQL'
insert into role_assignment (position_id, role_code, scope)
select w.position_id, 'manager', 'org_subtree' from worker_current w join person p on p.id = w.person_id
where p.work_email = 'person18@demo.invalid' and w.position_id is not null
  and not exists (select 1 from role_assignment r where r.position_id = w.position_id and r.role_code = 'manager');
SQL

# The web server logs in as leave_web, which holds core_app and nothing else.
WEB_PW="${LEAVE_WEB_PASSWORD:-leave_web_local}"
psql -X -q -v ON_ERROR_STOP=1 -d "$DB" -v pw="$WEB_PW" <<'SQL'
select format('create role leave_web login password %L', :'pw') where not exists (select 1 from pg_roles where rolname = 'leave_web') \gexec
select format('alter role leave_web login password %L', :'pw') \gexec
set client_min_messages = warning;
grant core_app to leave_web;
SQL
export LEAVE_DATABASE_URL="postgres://leave_web:${WEB_PW}@${PGHOST}:${PGPORT:-5432}/${DB}"

[ -d node_modules/pg ] || npm ci --no-audit --no-fund
if [ "$SERVE" = 1 ]; then
  exec node apps/leave/server.mjs
fi
echo "database $DB ready; serve with: LEAVE_DATABASE_URL=postgres://leave_web:...@${PGHOST}:${PGPORT:-5432}/${DB} node apps/leave/server.mjs"
