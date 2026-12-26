"""Inspect real recovery data on CPU without loading the base model or training."""

import argparse
import math
from pathlib import Path

from recover import STEPS, check, checkpoint_state, latest

PARAMETERS = 6389760
TENSORS = 192


def verify_optimizer(optimizer, schedule, step):
    import torch

    check(schedule["last_epoch"] == step, "Scheduler position changed")
    expected = 0.00005 * (1 + math.cos(math.pi * (step - 34) / (1119 - 34)))
    check(len(optimizer.state) == TENSORS, "Missing optimizer parameters")
    for group, lr in zip(optimizer.param_groups, schedule["_last_lr"], strict=True):
        check(group["lr"] == lr and math.isclose(lr, expected, abs_tol=1e-14), "Schedule mismatch")
        for parameter in group["params"]:
            state = optimizer.state[parameter]
            check(state["step"].item() == step, "Incorrect Adam step")
            for key in ("exp_avg", "exp_avg_sq"):
                value = state[key]
                check(
                    value.shape == parameter.shape and torch.isfinite(value).all().item(),
                    "Invalid Adam moments",
                )


def saved_adapter(folder):
    import torch
    from safetensors.torch import load_file

    weights = load_file(folder / "adapter_model.safetensors")
    check(
        len(weights) == TENSORS and sum(v.numel() for v in weights.values()) == PARAMETERS,
        "Unexpected adapter size",
    )
    check(all(torch.isfinite(v).all().item() for v in weights.values()), "Invalid adapter weights")
    return weights


def verify_checkpoint(folder):
    import torch
    from transformers import get_cosine_schedule_with_warmup
    from transformers.trainer_pt_utils import safe_globals

    step = checkpoint_state(folder)["global_step"]
    saved_adapter(folder)
    with safe_globals():
        rng = torch.load(folder / "rng_state.pth", weights_only=True, map_location="cpu")
    check({"python", "numpy", "cpu", "cuda"} <= rng.keys(), "RNG state missing")

    # Shape-only parameters exercise PyTorch deserialization. The actual model
    # and its parameter ordering are checked separately during the CUDA launch.
    data = torch.load(folder / "optimizer.pt", weights_only=True, map_location="cpu")
    groups = []
    for group in data["param_groups"]:
        params = [
            torch.nn.Parameter(torch.empty_like(data["state"][i]["exp_avg"]))
            for i in group["params"]
        ]
        groups.append({"params": params})
    optimizer = torch.optim.AdamW(groups, lr=1e-4)
    scheduler = get_cosine_schedule_with_warmup(optimizer, 34, 1119)
    optimizer.load_state_dict(data)
    scheduler.load_state_dict(
        torch.load(folder / "scheduler.pt", weights_only=True, map_location="cpu")
    )
    verify_optimizer(optimizer, scheduler.state_dict(), step)
    print(f"Step {step}: adapter, RNG data, AdamW and cosine schedule verified on CPU")


def main(run):
    import torch
    from batches import collate, examples
    from transformers import AutoTokenizer

    torch.set_num_threads(2)
    folder, state = latest(run)
    for step in sorted(set(STEPS) | {state["global_step"]}):
        verify_checkpoint(run / "checkpoints" / f"checkpoint-{step}")
    tok = AutoTokenizer.from_pretrained(folder, local_files_only=True)
    for dataset in examples(run, tok):
        for i in range(0, len(dataset), 2):
            batch = collate(dataset[i : i + 2])
            check(
                (batch["labels"][batch["attention_mask"] == 0] == -100).all().item(),
                "Padding supervised",
            )
    print("All batches checked. No model updates performed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    main(parser.parse_args().run.resolve())
