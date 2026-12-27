#!/usr/bin/env bash
# Run in Termux from the verified transfer directory.
set -euo pipefail
umask 077
cd -- "${1:-$(dirname -- "${BASH_SOURCE[0]}")}"
sha256sum -c SHA256SUMS
[[ "$(uname -m)" == aarch64 ]] || { echo "Expected Android ARM64" >&2; exit 1; }
: "${PREFIX:?Run inside Termux}"
runtime="$HOME/ai/llama-npu/b13700"
app="$HOME/You-AI"
models="$HOME/ai/models"
libs="$HOME/ai/adreno-libs"
visual=localviz-v2.1-0.8b-step400-q4_k_m.gguf
mkdir -p "$models" "$libs" "$HOME/bin" "$HOME/ai/llama-npu"
stage=$(mktemp -d "$HOME/ai/llama-npu/unpack.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT

if [[ ! -x "$runtime/bin/llama-server" ]]; then
    mkdir "$stage/runtime"
    tar -xzf llama-b13700-bin-android-arm64-snapdragon.tar.gz -C "$stage/runtime"
    server=$(find "$stage/runtime" -path '*/bin/llama-server' -type f -print -quit)
    [[ -n "$server" ]] || { echo "Archive is missing bin/llama-server" >&2; exit 1; }
    root=$(dirname "$(dirname "$server")")
    [[ -d "$root/lib" && ! -e "$runtime" ]] || { echo "Check the extracted runtime layout" >&2; exit 1; }
    mv "$root" "$runtime"
fi

copy_device_library() {
    local name="$1" directory
    for directory in /vendor/lib64 /vendor/lib64/hw /vendor/lib64/egl /odm/lib64 /system/vendor/lib64 /system_ext/lib64; do
        if [[ -r "$directory/$name" ]] && cp "$directory/$name" "$stage/$name"; then
            echo "Using device library $directory/$name"
            mv "$stage/$name" "$libs/$name" || return 1
            return 0
        fi
    done
    return 1
}

for name in libcdsprpc.so libvmmem.so vendor.qti.hardware.dsp@1.0.so vendor.qti.hardware.dsp-V1-ndk.so; do
    copy_device_library "$name" || continue
done

printf '%s\n' "$runtime" > "$stage/npu-root.txt"
cat > "$stage/npu-run" <<'WRAPPER'
#!/data/data/com.termux/files/usr/bin/bash
set -eu
ROOT=$(cat "$HOME/ai/npu-root.txt")
export LD_LIBRARY_PATH="$ROOT/lib:$HOME/ai/adreno-libs:$PREFIX/lib"
export ADSP_LIBRARY_PATH="$ROOT/lib"
export GGML_HEXAGON_POWER_MODE=balanced
export GGML_HEXAGON_OPPOLL=0
tool="${1:?Specify a llama.cpp executable}"
shift
exec "$ROOT/bin/$tool" "$@"
WRAPPER
install_once() {
    if [[ -e "$2" ]]; then
        cmp -s "$1" "$2" || { echo "Existing file differs: $2" >&2; exit 1; }
    else
        cp "$1" "$2.new"
        mv "$2.new" "$2"
    fi
}
install_once "$stage/npu-root.txt" "$HOME/ai/npu-root.txt"
install_once "$stage/npu-run" "$HOME/bin/npu-run"
chmod 700 "$HOME/bin/npu-run"
# Android resolves the OpenCL dependency before llama-server selects HTP0.
probe_runtime() {
    local log="$1" missing attempt
    local pattern='library "([[:alnum:]_][[:alnum:]_.@+-]*[.]so)" not found'
    shift
    for ((attempt=0; attempt<24; attempt++)); do
        if "$HOME/bin/npu-run" llama-server "$@" > "$log" 2>&1; then
            cat "$log"
            return 0
        fi
        if [[ $(cat "$log") =~ $pattern ]]; then
            missing="${BASH_REMATCH[1]}"
            if [[ ! -e "$libs/$missing" ]] && copy_device_library "$missing"; then
                continue
            fi
        fi
        cat "$log" >&2
        return 1
    done
    echo "Dependency lookup limit reached. See $log" >&2
    return 1
}

probe_runtime "$HOME/ai/version.log" --version
probe_runtime "$HOME/ai/devices.log" --list-devices
grep -q 'HTP0' "$HOME/ai/devices.log" || { echo "HTP0 unavailable. Inspect ~/ai/devices.log" >&2; exit 1; }

install_once "$visual" "$models/$visual"
install_once qwen3.5-2b.gguf "$models/qwen3.5-2b.gguf"
if [[ ! -e "$app" ]]; then
    mkdir "$stage/app"
    tar -xf app.tar -C "$stage/app"
    mv "$stage/app" "$app"
fi
mkdir -p "$app/config/local"
sed -e 's/base08b/localviz400/g' -e "s/qwen3.5-0.8b-q8.gguf/$visual/g" \
    -e 's/LocalViz-0.8B/LocalViz-v21-400/g' "$app/config/deployments/s24.toml" > "$stage/s24-local.toml"
install_once "$stage/s24-local.toml" "$app/config/local/s24-local.toml"
cd "$app"
bash install.sh
cli=(bash bin/you-ai --implementation config/local/s24-local.toml)
"${cli[@]}" validate
"${cli[@]}" verify --role assistant
"${cli[@]}" verify --role specialist
"${cli[@]}" plan --role specialist
echo "Ready. Run: cd ~/You-AI && bash bin/you-ai --implementation config/local/s24-local.toml webui"
