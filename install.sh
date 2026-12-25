#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
printf '\n  You-AI   /   local runtime\n\n'
if ! command -v python3 >/dev/null || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "Install Python 3.11+ first (Arch: sudo pacman -S --needed python, Termux: pkg install python)." >&2
    exit 3
fi

if [[ ! -e .venv ]]; then
    echo '  [1/3] Creating an isolated environment without pip or downloads'
    python3 -m venv --without-pip .venv
else
    echo '  [1/3] Keeping the existing .venv'
fi

if [[ ! -x .venv/bin/python ]] || ! .venv/bin/python -c 'import tomllib, sys; sys.exit(sys.prefix == sys.base_prefix)'; then
    echo 'Expected a working Python 3.11+ virtual environment in .venv.' >&2
    exit 3
fi

echo '  [2/3] Validating the starter profile'
bash bin/you-ai validate
echo '  [3/3] Running a local smoke test'
bash bin/you-ai run "Ready"
printf '\n  Ready. Try: bash bin/you-ai chat\n  No weights, servers or global packages were installed.\n\n'
