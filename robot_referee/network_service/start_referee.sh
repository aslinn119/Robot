#!/usr/bin/env bash
# Portable C launcher. Token values never appear in output or argv.
set -euo pipefail
umask 077
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
base="$HOME/roban_integration_20261203/Robot/robot_referee/network_service"
if [[ -n "${ROBAN_TOKEN_FILE:-}" ]]; then
    token_file="$ROBAN_TOKEN_FILE"
elif [[ -f "$base/runtime/team_tokens.sh" ]]; then
    token_file="$base/runtime/team_tokens.sh"
else
    token_file="$here/runtime/team_tokens.sh"
fi
if [[ -f "$token_file" ]]; then
    # This is the existing operator-owned shell configuration, not downloaded code.
    set +x
    set -a
    if ! source "$token_file" >/dev/null 2>&1; then
        set +a
        printf 'C start refused: cannot load token configuration.\n' >&2
        exit 2
    fi
    set +a
    export ROBAN_START_TOKEN_SOURCE="$token_file"
elif [[ -n "${ROBAN_TOKEN_FILE:-}" ]]; then
    printf 'C start refused: ROBAN_TOKEN_FILE does not exist.\n' >&2
    exit 2
else
    export ROBAN_START_TOKEN_SOURCE='existing terminal environment'
fi
if [[ -n "${ROBAN_PYTHON:-}" ]]; then
    python_bin="$ROBAN_PYTHON"
elif [[ -x "$here/.venv/bin/python" ]]; then
    python_bin="$here/.venv/bin/python"
elif [[ -x "$base/.venv/bin/python" ]]; then
    python_bin="$base/.venv/bin/python"
else
    printf 'C start refused: virtual environment missing; set ROBAN_PYTHON or create .venv.\n' >&2
    exit 2
fi
if [[ ! -x "$python_bin" ]]; then
    printf 'C start refused: Python interpreter is not executable.\n' >&2
    exit 2
fi
cd -- "$here"
exec "$python_bin" -u "$here/tools/start_referee.py" "$@"
