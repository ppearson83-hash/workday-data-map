#!/usr/bin/env bash
# INT-020 reference run: the PAPDIS example on the engine's synthetic extract, delivered by SFTP to a throwaway
# server on this machine that trusts only the key in INT_SFTP_KEY (filled by the scheduler from its secret store).
#   engine/host/reference_run.sh <work dir> <run log.jsonl>
# Without INT_SFTP_KEY it fails, so the alert fires: the owner makes the key once with new_key.sh.
set -euo pipefail
work="$1"; log="$2"
root="$(cd "$(dirname "$0")/../.." && pwd)"
if [ -z "${INT_SFTP_KEY:-}" ]; then
  # a run that cannot run is a failed run, so the alert fires: a missing or deleted key never looks green
  echo "::error::INT_REF_SFTP_KEY is not set in the integration-runs environment, so nothing ran: the owner runs engine/host/new_key.sh once (security/workflows/README.md)."
  exit 1
fi
mkdir -p "$work"; chmod 700 "$work"
# the public half comes from the key itself, through an agent, so the private key is never written to disk
eval "$(ssh-agent -s)" >/dev/null
trap 'ssh-agent -k >/dev/null 2>&1 || true; [ -s "$work/srv/sshd.pid" ] && kill "$(cat "$work/srv/sshd.pid")" 2>/dev/null || true' EXIT
printf '%s\n' "$INT_SFTP_KEY" | ssh-add -q -
ssh-add -L > "$work/client.pub"
ssh-agent -k >/dev/null; unset SSH_AUTH_SOCK SSH_AGENT_PID
port=$((20000 + RANDOM % 20000))
INT_SFTP_KNOWN_HOSTS="$("$root/engine/host/sftp_stub.sh" "$work/srv" "$work/client.pub" "$port")"
export INT_SFTP_KNOWN_HOSTS
python3 -c 'import sys,yaml; yaml.safe_dump(yaml.safe_load(open(sys.argv[1]))["test_parameters"], open(sys.argv[2], "w"))' \
  "$root/engine/examples/papdis/decisions.yaml" "$work/params.yaml"
cd "$root/engine"
python3 -m ie.host examples/papdis examples/papdis/out/test/raas_sample.json --params "$work/params.yaml" \
  --deliver "sftp://$(id -un)@127.0.0.1:$port$work/srv/drop" --log "$log" --synthetic --drop-invalid-synthetic-rows
