#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
base="$HOME/roban_integration_20261203/Robot/robot_referee/network_service"
sha256sum --check --quiet SHA256SUMS
py="$base/.venv/bin/python"
set -a
source "$base/runtime/team_tokens.sh" >/dev/null 2>&1
set +a
if [[ ${1:-} == --check ]]; then
  export CHECK_VERSION=V2 CHECK_C=http://127.0.0.1:18782
  exec "$py" -B check.py
fi
[[ $# == 0 ]] || exit 2
if ss -H -ltn 'sport = :18782' | grep -q .; then
  echo 'Port 18782 is busy. Verify the previous session.' >&2
  exit 2
fi
echo 'V2 8acd69ebd9c9d42f89c7a5ec5564c1aab898cfaa + C F01 --enable-robot --enable-motion --thinking-action think_gaze --enable-card-search --enable-configurable-rules --enable-v2-session'
exec "$py" -B -u robot_referee/network_service/tools/run_referee_server.py --host 0.0.0.0 --port 18782 --journal-dir "$HOME/roban_runtime_20261217/v2_c" --enable-robot --enable-motion --thinking-action think_gaze --enable-card-search --enable-configurable-rules --enable-v2-session
