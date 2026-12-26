# Train a fresh LocalViz v2.1 specialist

This recipe fine-tunes a new rank-16 LoRA adapter on the pretrained `Qwen/Qwen3.5-0.8B` using one NVIDIA GPU with native BF16. It records the resolved model revision on first launch and starts training at step 0. The v2.1 examples use the production LocalViz v2 brief and renderer contract.

## Launch and resume

Put `LocalViz-v2.1-Dataset.zip` in `~/Downloads`. From the checkout on Arch Linux:

```bash
sudo pacman -S --needed uv tmux
nvidia-smi
tmux new-session -s localviz-v21
```

Inside tmux:

```bash
cd ~/Projects/Personal/You-AI
bash training/localviz/start-fresh.sh
```

The launcher installs the pinned Python 3.12 and CUDA stack in the run directory and downloads the base weights on first use. Check driver access and free VRAM before starting. The default run is under `${XDG_DATA_HOME:-$HOME/.local/share}/you-ai/training/localviz-v21-08b-r16`. Use `LOCALVIZ_FRESH_RUN` if you want to choose a different location before the first launch.

Detach with Ctrl+B then D. Reattach with `tmux attach-session -t localviz-v21`. Press Ctrl+C **once** during training and wait for `Saved checkpoint N`. The trainer requests a save after a complete optimizer step. Periodic saves happen every 25 updates. A crash can lose work since the last complete save. The launcher preserves interrupted checkpoint directories under names beginning with `incomplete-`.

Run the same command again to resume. Keep the entire run directory at its original path. It holds the dataset, pinned base revision, trainer state, adapters, optimizer, scheduler and RNG state. A run lock prevents simultaneous launches into the same directory. Checkpoints accumulate throughout training, so reserve disk space for the checkpoints, dependencies and model cache.

```bash
run_dir="${LOCALVIZ_FRESH_RUN:-${XDG_DATA_HOME:-$HOME/.local/share}/you-ai/training/localviz-v21-08b-r16}"
tail -f "$run_dir/train.log"
```

## Corpus

| Split | Original retained | Two candidates, choose one | Two candidates, decline both | Total |
|---|---:|---:|---:|---:|
| Train | 5,966 | 1,152 | 384 | 7,502 |
| Validation | 771 | 288 | 96 | 1,155 |

The training split excludes a known overlapping-label DNA example. The synthetic rows reuse views only within their source partition. Alternatives come from other families and split groups, with the same domain preferred when available. They exercise view ranking and abstention with two populated choices. These cases are synthetic, so compare real user prompts before choosing a checkpoint. Reference compilation is an integrity check. The independent v2 test partition is kept out of this package.

Every target compiled and fit the 768-token training width with the saved Qwen tokenizer. The recipe uses one example per microbatch, accumulates 16 batches, and runs three epochs with validation every 100 optimizer steps and at the end. Training reports the best validation-loss checkpoint. Use generation results and interactive rendering to choose an adapter before GGUF export.

To reproduce the dataset, pass the audited v2 `data/` directory and the tokenizer from the saved checkpoint to `dataset_v21.py`. The training launcher verifies the digest of the distributed ZIP.

```bash
PYTHONPATH=src python training/localviz/dataset_v21.py \
    /path/to/localviz_v2/data /path/to/checkpoint-700 /path/to/new-dataset.zip
```

## Choose a checkpoint after training

Run this from the repository root using the existing training environment. The evaluator loads the pinned cached Qwen base and the local adapters, generates at temperature zero and compiles every reply with the same parser and compiler as You-AI.

```bash
run_dir="${LOCALVIZ_FRESH_RUN:-${XDG_DATA_HOME:-$HOME/.local/share}/you-ai/training/localviz-v21-08b-r16}"
PYTHONPATH="$PWD/src" "$run_dir/cuda-env/bin/python" -u training/localviz/evaluate.py \
    --run "$run_dir" --steps 400 1407
```

By default, the comparison uses 40 examples each from the original validation slice, the two-view choice slice and the decline-both slice. Every contender sees the same briefs. The reference-free generation is scored against the held-out view decisions. The report includes the runtime fallback and a first-view selector so you can see how much the models add. Use `--per-slice 0` for all 1,155 validation examples or `--baselines-only` to check the scoring without a GPU.

The final table reports compile validity and correct views by slice. Invalid outputs count as misses, including on decline cases. The script keeps each raw reply and its reference in JSON Lines under the printed report directory. Start with view-selection and decline accuracy when comparing adapters. Use exact-design agreement as a diagnostic, since more than one layout may be reasonable. The output is a specialist comparison on supplied briefs. Follow it with real prompt and renderer checks before selecting an adapter for GGUF export.
