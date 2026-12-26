#!/usr/bin/env bash
# Foreground launcher. All mutable data, caches and environments stay off the source tree.
set -euo pipefail
umask 077

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
scripts="$repo/training/localviz"
home="${LOCALVIZ_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/you-ai/training/localviz-v2-08b-r16-v1}"
downloads="${1:-$HOME/Downloads}"
precision="${LOCALVIZ_PRECISION:-fp32}"

mkdir -p "$home"
home=$(cd "$home" && pwd)
exec 9>"$home/session.lock"
flock -n 9 || { echo "Another session holds $home/session.lock" >&2; exit 1; }

python3 "$scripts/recover.py" "$downloads" "$home/run"
if ! command -v nvidia-smi >/dev/null; then
    echo "Recovery complete. No NVIDIA driver detected. CUDA training has not started." >&2
    exit 1
fi
nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv
command -v uv >/dev/null || { echo "Install uv first (Arch: sudo pacman -S --needed uv)" >&2; exit 1; }

cd "$home"
env_dir="$home/cuda-env"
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
"$python" -u "$scripts/resume.py" "$home/run" --precision "$precision" 2>&1 | tee -a "$home/train.log"
