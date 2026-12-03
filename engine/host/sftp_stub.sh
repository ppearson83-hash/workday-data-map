#!/usr/bin/env bash
# A throwaway SFTP server on 127.0.0.1 that stands in for a supplier's SFTP in the INT-020 reference run and tests.
#   engine/host/sftp_stub.sh <work dir> <authorized public key file> [port]
# Key login only, for the current user, files land in <work dir>/drop. Prints the known_hosts line for the server's
# fresh host key on stdout; stop it with: kill "$(cat <work dir>/sshd.pid)".
set -euo pipefail
dir="$1"; pub="$2"; port="${3:-2222}"
mkdir -p "$dir/drop"; chmod 700 "$dir"
[ "$(id -u)" = 0 ] && mkdir -p /run/sshd
ssh-keygen -q -t ed25519 -N '' -f "$dir/host_key" >/dev/null
cp "$pub" "$dir/authorized_keys"; chmod 600 "$dir/authorized_keys"
cat > "$dir/sshd_config" <<CFG
Port $port
ListenAddress 127.0.0.1
HostKey $dir/host_key
PidFile $dir/sshd.pid
AuthorizedKeysFile $dir/authorized_keys
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
StrictModes no
UsePAM no
Subsystem sftp internal-sftp
CFG
sshd_bin="$(command -v sshd || echo /usr/sbin/sshd)"
"$sshd_bin" -f "$dir/sshd_config" -E "$dir/sshd.log"
for _ in $(seq 50); do [ -s "$dir/sshd.pid" ] && break; sleep 0.1; done
echo "[127.0.0.1]:$port $(cut -d' ' -f1-2 "$dir/host_key.pub")"
