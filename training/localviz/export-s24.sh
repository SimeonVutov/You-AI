#!/usr/bin/env bash
set -euo pipefail
umask 077
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
run_dir="${LOCALVIZ_FRESH_RUN:-${XDG_DATA_HOME:-$HOME/.local/share}/you-ai/training/localviz-v21-08b-r16}"
out="$run_dir/export-400"
python="$run_dir/cuda-env/bin/python"
source_dir="$out/llama.cpp"
q4="$out/localviz-v2.1-0.8b-step400-q4_k_m.gguf"
commit=2f0d9de96def63bfe36cfc61a42921ada5f226dd
export PYTHONPATH="$repo/src" PYTHONNOUSERSITE=1

[[ -x "$python" ]] || { echo "Missing training environment at $python" >&2; exit 1; }
mkdir -p "$out"
exec 9>"$out/export.lock"
flock -n 9 || { echo 'Another export is running' >&2; exit 1; }
cd "$out"
run_export() {
    "$python" -u "$repo/training/localviz/export_s24.py" "$1" "$run_dir"
}
case "${1:-}" in
    package|evaluate) run_export "$1"; exit ;;
    build) ;;
    *) echo "Usage: bash training/localviz/export-s24.sh build|evaluate|package"; exit 2 ;;
esac
run_export merge
if [[ ! -d "$source_dir/.git" ]]; then
    git clone --depth 1 --branch b13700 https://github.com/ggml-org/llama.cpp.git "$source_dir"
fi
[[ "$(git -C "$source_dir" rev-parse HEAD)" == "$commit" ]] || { echo "Unexpected llama.cpp commit" >&2; exit 1; }
cmake -S "$source_dir" -B "$out/build" -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=OFF \
    -DLLAMA_BUILD_SERVER=ON -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_TOOLS=ON
cmake --build "$out/build" --target llama-quantize llama-server -j 4
if [[ ! -f "$q4" ]]; then
    if [[ ! -f "$out/f16.gguf" ]]; then
        if [[ ! -x "$out/converter/bin/python" ]]; then
            uv venv --python 3.12 "$out/converter"
        fi
        uv pip install --python "$out/converter/bin/python" --torch-backend cpu \
            -r "$source_dir/requirements/requirements-convert_hf_to_gguf.txt"
        "$out/converter/bin/python" "$source_dir/convert_hf_to_gguf.py" "$out/merged" \
            --outfile "$out/pending.gguf" --outtype f16
        mv "$out/pending.gguf" "$out/f16.gguf"
    fi
    "$out/build/bin/llama-quantize" "$out/f16.gguf" "$out/pending-q4.gguf" Q4_K_M
    mv "$out/pending-q4.gguf" "$q4"
fi
sha256sum "$q4"
run_export evaluate
