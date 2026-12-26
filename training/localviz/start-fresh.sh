#!/usr/bin/env bash
set -euo pipefail
umask 077

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
scripts="$repo/training/localviz"
run_dir="${LOCALVIZ_FRESH_RUN:-${XDG_DATA_HOME:-$HOME/.local/share}/you-ai/training/localviz-v21-08b-r16}"
dataset="${1:-$HOME/Downloads/LocalViz-v2.1-Dataset.zip}"

dataset=$(realpath -m -- "$dataset")
mkdir -p "$run_dir"
run_dir=$(cd -- "$run_dir" && pwd)
exec 9>"$run_dir/session.lock"
flock -n 9 || { echo "A training session is active in $run_dir" >&2; exit 1; }

if [[ ! -f "$dataset" && ! -f "$run_dir/LocalViz-v2.1-Dataset.zip" ]]; then
    echo "Missing dataset: $dataset" >&2
    exit 1
fi

nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv
command -v uv >/dev/null || { echo "Install uv first (Arch: sudo pacman -S --needed uv)" >&2; exit 1; }
env_dir="$run_dir/cuda-env"

if [[ ! -e "$env_dir" ]]; then
    uv venv --python 3.12 "$env_dir"
    touch "$env_dir/.you-ai-localviz"
fi
if [[ ! -f "$env_dir/.you-ai-localviz" ]]; then
    echo "Refusing to sync an unrelated environment at $env_dir" >&2
    exit 1
fi

python="$env_dir/bin/python"
uv pip sync --python "$python" --torch-backend cu130 --require-hashes "$scripts/requirements.lock"
uv pip check --python "$python"

export PYTHONNOUSERSITE=1 PYTHONPATH="$repo/src"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
export HF_HUB_DISABLE_TELEMETRY=1
cd -- "$run_dir"
"$python" -u "$scripts/fresh.py" "$run_dir" "$dataset" 2>&1 | (
    trap '' INT TERM
    exec tee -a "$run_dir/train.log"
)
