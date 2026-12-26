"""Start or resume a fresh Qwen3.5 0.8B LoRA run on LocalViz v2.1."""

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import uuid
import zipfile
from functools import partial
from pathlib import Path

from batches import collate, example
from dataset_v21 import ARCHIVE, WIDTH, messages
from prepare import encode
from recover import check, read, save, verify
from resume import BASE, TARGETS, arguments
from verify_state import PARAMETERS, saved_adapter

DATASET_SHA = "87eb86551862c936a39b2fc324dbd29197f32c115f27bbf573c3416d8e366b9e"
SAVE_INTERVAL = 25
EVAL_INTERVAL = 100
RECIPE = {
    "epochs": 3,
    "batch": 1,
    "gradient_accumulation": 16,
    "rank": 16,
    "alpha": 32,
    "vl_context": WIDTH,
    "precision": "bf16",
}


def initialize(run, source):
    """Preserve one copy of the exact dataset and read the last completed update."""
    run.mkdir(parents=True, exist_ok=True)
    data = run / ARCHIVE
    if not data.exists():
        verify(source, DATASET_SHA)
        stage = data.with_suffix(".tmp")
        shutil.copyfile(source, stage)
        verify(stage, DATASET_SHA)
        stage.replace(data)
    verify(data, DATASET_SHA)

    root = run / "checkpoints"
    paths = sorted(root.glob("checkpoint-*"), key=lambda p: int(p.name.removeprefix("checkpoint-")))
    complete = []
    for path in paths:
        if (path / "localviz-complete.json").exists():
            complete.append(path)
    latest = complete[-1] if complete else None
    if latest:
        step = checkpoint_step(latest)
        state = read(latest / "trainer_state.json")
        check(state["global_step"] == step, f"Invalid state in {latest}")
        best = state.get("best_model_checkpoint")
        if best:
            check(Path(best) in complete, f"Best checkpoint is missing or run was moved: {best}")
        check((run / "recipe.json").is_file(), "Missing saved run recipe")
    for path in paths:
        if path not in complete:
            destination = root / f"incomplete-{path.name}-{uuid.uuid4().hex[:8]}"
            path.rename(destination)
            print(f"Preserved incomplete save at {destination.name}")
    return data, latest


def checkpoint_step(folder):
    step = int(folder.name.removeprefix("checkpoint-"))
    check(read(folder / "localviz-complete.json") == {"step": step}, f"Invalid marker: {folder}")
    return step


def load_data(data, tokenizer):
    encoded = {}
    fingerprint = hashlib.sha256()
    with zipfile.ZipFile(data) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        for split in ("train", "validation"):
            raw = archive.read(f"{split}.jsonl")
            info = manifest["splits"][split]
            check(hashlib.sha256(raw).hexdigest() == info["sha256"], f"Corrupt {split}")
            rows = []
            for line in raw.splitlines():
                row = json.loads(line)
                boundary, ids = encode(
                    tokenizer, messages(row["brief"], row["design"]), width=WIDTH
                )
                rows.append(example(boundary, ids, width=WIDTH))
                fingerprint.update(json.dumps([row["id"], boundary, ids]).encode())
            check(len(rows) == info["count"], f"Wrong {split} size")
            encoded[split] = rows
            print(f"{split}: {len(rows)} examples")
    return encoded, fingerprint.hexdigest()


def base_pin(run):
    path = run / "base.json"
    revision = os.environ.get("LOCALVIZ_BASE_REVISION")
    if path.exists():
        pin = read(path)
        check(pin["model"] == BASE and revision in (None, pin["revision"]), "Base pin differs")
        revision = pin["revision"]
    elif not revision:
        from huggingface_hub import HfApi

        revision = HfApi().model_info(BASE).sha
    check(re.fullmatch("[0-9a-f]{40}", revision or ""), "Expected a full Hub commit")
    if not path.exists():
        save(path, {"model": BASE, "revision": revision})
    return revision


def verify_loaded(folder, model, optimizer, scheduler):
    import torch
    from peft import get_peft_model_state_dict

    saved = saved_adapter(folder)
    actual = get_peft_model_state_dict(model, save_embedding_layers=False)
    check(actual.keys() == saved.keys(), "Adapter keys differ")
    for key, tensor in actual.items():
        check(tensor.detach().cpu().equal(saved[key].to(tensor.dtype)), f"Adapter differs: {key}")
    step = checkpoint_step(folder)
    scheduler_state = torch.load(folder / "scheduler.pt", map_location="cpu", weights_only=True)
    check(
        scheduler.state_dict() == scheduler_state and scheduler_state["last_epoch"] == step,
        "Scheduler was not restored",
    )
    old = torch.load(folder / "optimizer.pt", map_location="cpu", weights_only=True)
    new = optimizer.state_dict()
    check(old["param_groups"] == new["param_groups"], "Optimizer groups changed")
    check(old["state"].keys() == new["state"].keys() and old["state"], "Missing AdamW states")
    for key, state in old["state"].items():
        check(state["step"].item() == step, "AdamW step differs")
        for field in ("step", "exp_avg", "exp_avg_sq"):
            value = new["state"][key][field].detach().cpu()
            check(value.equal(state[field].to(value.dtype)), f"AdamW mismatch: {key}/{field}")


def recovery(latest):
    from transformers import TrainerCallback

    class Recovery(TrainerCallback):
        stop = False

        def request_stop(self, signum, frame):
            self.stop = True

        def on_train_begin(self, args, state, control, model, optimizer, lr_scheduler, **kwargs):
            if latest:
                step = checkpoint_step(latest)
                saved = read(latest / "trainer_state.json")
                check(
                    state.global_step == step and state.max_steps == saved["max_steps"],
                    "Training schedule changed",
                )
                verify_loaded(latest, model, optimizer, lr_scheduler)
                print(f"Restored full training state at step {step}.")
            else:
                check(state.global_step == 0, "Fresh run must start at step 0")
                print("Fresh adapter at step 0.")

        def on_step_end(self, args, state, control, **kwargs):
            if self.stop or state.global_step % SAVE_INTERVAL == 0:
                control.should_save = True
            if state.global_step == state.max_steps:
                control.should_save = control.should_evaluate = True
            if self.stop:
                control.should_training_stop = True

        def on_save(self, args, state, control, **kwargs):
            path = Path(args.output_dir) / f"checkpoint-{state.global_step}"
            for name in (
                "adapter_model.safetensors",
                "adapter_config.json",
                "optimizer.pt",
                "scheduler.pt",
                "trainer_state.json",
                "rng_state.pth",
            ):
                check((path / name).stat().st_size > 0, f"Missing checkpoint data: {name}")
            check(
                read(path / "trainer_state.json")["global_step"] == state.global_step,
                "Bad checkpoint",
            )
            save(path / "localviz-complete.json", {"step": state.global_step})
            print(f"Saved checkpoint {state.global_step}", flush=True)

    return Recovery()


def train(run, source):
    data, latest = initialize(run, source)
    if latest:
        state = read(latest / "trainer_state.json")
        if state["global_step"] == state["max_steps"]:
            print("Run completed. Best validation-loss checkpoint:", state["best_model_checkpoint"])
            return

    from unsloth import FastLanguageModel  # isort: skip

    import torch
    from datasets import Dataset
    from transformers import Trainer, set_seed

    check(torch.cuda.is_available() and torch.cuda.device_count() == 1, "Expose one CUDA GPU")
    check(
        torch.cuda.is_bf16_supported(including_emulation=False), "The recipe requires native BF16"
    )
    revision = base_pin(run)
    print(f"Training {BASE}@{revision} on {torch.cuda.get_device_name()}")
    set_seed(42)
    model, processor = FastLanguageModel.from_pretrained(
        model_name=BASE,
        revision=revision,
        use_exact_model_name=True,
        max_seq_length=WIDTH,
        dtype=torch.bfloat16,
        load_in_4bit=False,
        load_in_16bit=True,
        full_finetuning=False,
    )
    tokenizer = getattr(processor, "tokenizer", processor)
    pad = tokenizer.pad_token_id
    check(pad is not None, "Tokenizer has no padding token")
    rows, fingerprint = load_data(data, tokenizer)
    recipe = RECIPE | {
        "dataset_sha256": DATASET_SHA,
        "token_digest": fingerprint,
        "pad": pad,
        "revision": revision,
        "seed": 42,
        "learning_rate": 1e-4,
        "eval_steps": EVAL_INTERVAL,
        "targets": TARGETS,
    }
    recipe_path = run / "recipe.json"
    if recipe_path.exists():
        check(read(recipe_path) == recipe, "Dataset, tokenizer, or recipe changed")
    else:
        save(recipe_path, recipe)

    model = FastLanguageModel.get_peft_model(
        model,
        r=RECIPE["rank"],
        target_modules=TARGETS,
        lora_alpha=RECIPE["alpha"],
        lora_dropout=0,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=42,
    )
    FastLanguageModel.for_training(model)
    check(
        sum(p.numel() for p in model.parameters() if p.requires_grad) == PARAMETERS,
        "Unexpected adapter size",
    )
    callback = recovery(latest)
    trainer = Trainer(
        model=model,
        processing_class=tokenizer,
        callbacks=[callback],
        args=arguments(
            run,
            True,
            per_device_train_batch_size=RECIPE["batch"],
            per_device_eval_batch_size=1,
            gradient_accumulation_steps=RECIPE["gradient_accumulation"],
            num_train_epochs=RECIPE["epochs"],
            eval_steps=EVAL_INTERVAL,
            save_steps=EVAL_INTERVAL,
        ),
        train_dataset=Dataset.from_list(rows["train"]),
        eval_dataset=Dataset.from_list(rows["validation"]),
        data_collator=partial(collate, width=WIDTH, pad=pad),
    )
    signal.signal(signal.SIGINT, callback.request_stop)
    signal.signal(signal.SIGTERM, callback.request_stop)
    trainer.train(resume_from_checkpoint=str(latest) if latest else None)
    print(
        "Last step:",
        trainer.state.global_step,
        "Best validation-loss checkpoint:",
        trainer.state.best_model_checkpoint,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    train(args.run.resolve(), args.dataset.resolve())
