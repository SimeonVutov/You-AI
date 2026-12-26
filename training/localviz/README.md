# Resume LocalViz v2 on one NVIDIA GPU

For a new adapter on the updated corpus, see [fresh LocalViz v2.1 training](FRESH.md).

This recipe is specific to `localviz-v2-08b-r16-v1`. The chat runtime and phone installation do not use this environment. Keep the two original input files in a backup outside Git.

| File in ~/Downloads | Purpose |
|---|---|
| `LocalViz-training-20261225T183813Z-1-001.zip` | Unmodified Drive snapshot including checkpoints 400, 500, 600 and 700 |
| `LocalViz-v2-Prepared.zip` | Frozen train and validation messages, metadata, token IDs and prompt boundaries |

## Start on Arch Linux

From the repository root, with a working NVIDIA driver, Python 3.11+ and `flock` available, run the following. First launch needs network access for Python, pinned CUDA packages and the base weights. Stop any local inference workers competing for VRAM first.

```bash
sudo pacman -S --needed uv tmux
tmux new-session -s localviz
```

Inside tmux, run the launcher. An optional first argument specifies a different downloads directory.

```bash
cd ~/Projects/Personal/You-AI
bash training/localviz/start.sh
```

The launcher verifies both archive digests, imports a working copy once and checks the GPU. It syncs a dedicated Python 3.12 environment from the hashed Linux x86-64 CUDA 13.0 lock. It refuses to run without the specified versions. The nine direct pins come from Colab. Transitive versions were resolved for this laptop recipe.

Expect **checkpoint-700**, then **First resumed optimizer step complete: 701** on the first successful launch. Only the latter confirms training progressed. The trainer checks the actual adapter, Adam moments and schedule before the first update. The original base revision is unknown. The first launch resolves the current Qwen base and pins it in `run/base.json`. To supply a known original commit, set `LOCALVIZ_BASE_REVISION` to its full Hub SHA before first launch. The tokenizer must reproduce all prepared sequences. That check cannot establish identical base weights.

The default requests Colab's FP32. If you decide to migrate precision before the first new save, run `LOCALVIZ_PRECISION=bf16 bash training/localviz/start.sh` on a GPU with native BF16. Repeat that setting on restart. A precision change can alter the result. Inspect the printed parameter types and available VRAM. No automatic precision change, batch reduction, model export or fallback to adapter-only training occurs.

## Monitor and stop

Detach with Ctrl+B then D. Reattach with `tmux attach-session -t localviz`. Press Ctrl+C once to request a save at an optimizer boundary. Wait for the save message. Rerun the same launcher to resume. An incomplete newest checkpoint blocks the next launch so you can inspect it before moving it aside. A second launcher cannot enter the same workspace.

```bash
home="${LOCALVIZ_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/you-ai/training/localviz-v2-08b-r16-v1}"
tail -f "$home/train.log"
```

All working state lives under this home. Use a separate, stable directory for `LOCALVIZ_HOME` if needed. The working trainer states contain absolute paths. The original ZIP stays unchanged. Step 400 references the rotated-out step 200 for its historical best. The active state references step 500, which is present.

## What stays fixed

- 5,967 training examples and 771 validation examples. Family-balanced validation order reproduces the 80 saved baseline IDs. The 744 independent test examples stay outside the transfer archive.
- Fixed width 576. Labels ignore prompt and padding. Assistant targets include their end token. No truncation.
- Rank 16, alpha 32, effective batch 16, 373 updates per epoch, 1,119 maximum updates. Save every 25 steps, retain every checkpoint, validate every 100 steps and at the final step.
- Best loss through step 700 was 0.074141 at 500. The following two evaluations worsened. Under the original patience rule, step 800 needs an improvement greater than 0.002 over that best to reset the counter. A stop at 800 can therefore be expected.

Evaluate generation quality on the same validation subset before choosing an adapter. Reserve test data for the final candidate. Changes to flawed references, the grammar or controls belong in a new dataset version and experiment.

## Reproduce the checks

The standard test suite does not install training packages. With the training environment available, use these separate checks from the repository root. The CPU smoke test uses a tiny synthetic model in a temporary directory. The state verifier restores AdamW onto shape-matched CPU parameters and checks the real saved adapter, scheduler, RNG data and batches without training.

```bash
home="${LOCALVIZ_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/you-ai/training/localviz-v2-08b-r16-v1}"
python3 training/localviz/recover.py ~/Downloads "$home/run"
PYTHONPATH=src "$home/cuda-env/bin/python" training/localviz/smoke_cpu.py
PYTHONPATH=src "$home/cuda-env/bin/python" training/localviz/verify_state.py "$home/run"
```

To audit the original corpus and reconstruct a new copy of the transfer ZIP, point `data` at the directory containing the six v2 JSONL files. The output path must be unused. The loader accepts the pinned transfer file only. ZIP compression differences across systems can change the archive hash.

```bash
data="$HOME/ai/localviz_v2/data"
PYTHONPATH=src "$home/cuda-env/bin/python" training/localviz/prepare.py \
    "$data" "$home/run" "$home/rebuilt.zip"
```
