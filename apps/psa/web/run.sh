#!/usr/bin/env bash
# PSA-006: one command from a clean checkout to the project pages on http://127.0.0.1:4200/
#   apps/psa/web/run.sh                 start Postgres in Docker (the CI image), migrate, seed, serve
#   PGHOST=... apps/psa/web/run.sh      use an existing Postgres instead (a user that can create databases and roles)
#   apps/psa/web/run.sh --no-serve      prepare the database only
# Env: PSA_WEB_DB (default psa_demo), PSA_WEB_PORT (default 4200). Running it again reuses the database.
set -euo pipefail
cd "$(dirname "$0")/../../.."
SERVE=1; [ "${1:-}" = "--no-serve" ] && SERVE=0
DB="${PSA_WEB_DB:-psa_demo}"
IMAGE="${BLUEPRINT_PG_IMAGE:-pgvector/pgvector:0.8.0-pg16@sha256:a132765ec351c65111b5b675928a3a0515a466a40f97277329db8b8209ad8bc9}"  # same image as CI and blueprint/check
command -v psql >/dev/null || { echo "Needs the Postgres client tools (psql)." >&2; exit 2; }
command -v node >/dev/null || { echo "Needs Node 20 or later." >&2; exit 2; }

if [ -z "${PGHOST:-}" ]; then
  command -v docker >/dev/null || { echo "Docker not found. Install it, or set PGHOST/PGUSER/PGPASSWORD to a Postgres 16 server." >&2; exit 2; }
  PORT="${PSA_WEB_PG_PORT:-55434}"; NAME=psa-demo-pg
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
blueprint/psa/migrate.sh -d "$DB"
blueprint/psa/seed.sh -d "$DB" | tail -1
# Demo sign-in (until SEC-005's identity provider): each seeded person's token subject is their own id.
psql -X -q -v ON_ERROR_STOP=1 -d "$DB" -c "update person set auth_user_id = id where auth_user_id is null"

# The web server logs in as psa_web, which holds core_app and nothing else.
WEB_PW="${PSA_WEB_PASSWORD:-psa_web_local}"
psql -X -q -v ON_ERROR_STOP=1 -d "$DB" -v pw="$WEB_PW" <<'SQL'
select format('create role psa_web login password %L', :'pw') where not exists (select 1 from pg_roles where rolname = 'psa_web') \gexec
select format('alter role psa_web login password %L', :'pw') \gexec
set client_min_messages = warning;
grant core_app to psa_web;
SQL
export PSA_DATABASE_URL="postgres://psa_web:${WEB_PW}@${PGHOST}:${PGPORT:-5432}/${DB}"

[ -d node_modules/pg ] || npm ci --no-audit --no-fund
if [ "$SERVE" = 1 ]; then
  exec node apps/psa/web/server.mjs
fi
echo "database $DB ready; serve with: PSA_DATABASE_URL=postgres://psa_web:...@${PGHOST}:${PGPORT:-5432}/${DB} node apps/psa/web/server.mjs"
