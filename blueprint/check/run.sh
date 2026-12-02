#!/usr/bin/env bash
# Check the three blueprint schemas in one Postgres and report collisions (HR-020).
#   blueprint/check/run.sh            start the CI Postgres image in Docker, run the check, stop it
#   PGHOST=... blueprint/check/run.sh use an existing empty Postgres instead (needs CREATE DATABASE rights)
# Writes blueprint/check/collisions.md and collisions.json; exits 1 on a load failure or a baseline mismatch.
set -euo pipefail
cd "$(dirname "$0")/../.."
IMAGE="${BLUEPRINT_PG_IMAGE:-pgvector/pgvector:0.8.0-pg16@sha256:a132765ec351c65111b5b675928a3a0515a466a40f97277329db8b8209ad8bc9}"  # keep in step with .github/workflows/blueprint-schemas.yml
command -v psql >/dev/null && command -v pg_isready >/dev/null && command -v pg_dump >/dev/null || { echo "Needs the Postgres client tools (psql, pg_isready, pg_dump)." >&2; exit 2; }
if [ -z "${PGHOST:-}" ]; then
  command -v docker >/dev/null || { echo "Docker not found. Install it, or set PGHOST/PGUSER/PGPASSWORD to an empty Postgres with pgvector." >&2; exit 2; }
  PORT="${BLUEPRINT_PG_PORT:-55432}"
  NAME="blueprint-check-$$"
  docker run -d --rm --name "$NAME" -e POSTGRES_PASSWORD=postgres -p "127.0.0.1:$PORT:5432" "$IMAGE" >/dev/null
  trap 'docker stop "$NAME" >/dev/null' EXIT
  export PGHOST=127.0.0.1 PGPORT="$PORT" PGUSER=postgres PGPASSWORD=postgres
  for _ in $(seq 60); do pg_isready -q -d postgres && break; sleep 1; done
  pg_isready -q -d postgres || { echo "Postgres in $IMAGE did not start within 60s" >&2; exit 2; }
fi
python3 blueprint/check/check_schemas.py "$@"
