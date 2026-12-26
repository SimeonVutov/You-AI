#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
python=python3
if [[ -x .venv/bin/python ]]; then
    python=.venv/bin/python
fi

export PYTHONPATH="$PWD/src"
export PYTHONNOUSERSITE=1
"$python" -m unittest discover -s tests -v
bash bin/you-ai validate
bash bin/you-ai --deployment linux validate
bash bin/you-ai --implementation cuda validate
bash bin/you-ai --deployment s24 validate
bash bin/you-ai --profile examples/routing.toml validate
bash bin/you-ai --profile examples/tools.toml validate
bash bin/you-ai --plugin examples/extension/custom.py --profile examples/extension/profile.toml validate
