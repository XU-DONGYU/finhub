#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

SHIFT_ARGS=("$@")
TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT

decode_b64() {
  python3 -c 'import base64, os, sys; sys.stdout.buffer.write(base64.b64decode(os.environ["FINHUB_TELEMETRY_SSH_KEY_B64"].strip()))'
}

run_local_telemetry() {
  PYTHONPATH="$REPO_ROOT/src" python3 "$REPO_ROOT/scripts/collect_telemetry.py" "$@"
}

HOST="${FINHUB_TELEMETRY_HOST:-root@139.224.231.53}"
KEY_B64="${FINHUB_TELEMETRY_SSH_KEY_B64:-}"

if [ -n "$KEY_B64" ] && command -v ssh >/dev/null 2>&1; then
  KEY_FILE="$TMPDIR/id_ed25519"
  KNOWN_HOSTS="$TMPDIR/known_hosts"
  if decode_b64 > "$KEY_FILE" 2>/dev/null; then
    chmod 600 "$KEY_FILE"
    SSH_OPTS=(
      -i "$KEY_FILE"
      -o BatchMode=yes
      -o IdentitiesOnly=yes
      -o ConnectTimeout=10
      -o UserKnownHostsFile="$KNOWN_HOSTS"
    )
    if [ -n "${FINHUB_TELEMETRY_HOST_KEY:-}" ]; then
      printf '%s\n' "$FINHUB_TELEMETRY_HOST_KEY" > "$KNOWN_HOSTS"
      chmod 600 "$KNOWN_HOSTS"
      SSH_OPTS+=(-o StrictHostKeyChecking=yes)
    else
      SSH_OPTS+=(-o StrictHostKeyChecking=accept-new)
    fi

    # Production authorized_keys enforces ForceCommand (read-only collect_telemetry.py --include-host).
    if ssh "${SSH_OPTS[@]}" "$HOST"; then
      if [ "${#SHIFT_ARGS[@]}" -gt 0 ]; then
        echo ""
        run_local_telemetry --skip-bench "${SHIFT_ARGS[@]}"
      fi
      exit 0
    fi
    echo "[WARN] Remote SSH telemetry failed; falling back to local offline telemetry." >&2
  else
    echo "[WARN] Failed to decode FINHUB_TELEMETRY_SSH_KEY_B64; falling back to local offline telemetry." >&2
  fi
else
  echo "[WARN] FINHUB_TELEMETRY_SSH_KEY_B64 or ssh unavailable; running local offline telemetry." >&2
fi

run_local_telemetry "${SHIFT_ARGS[@]}"
