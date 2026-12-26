"""Resume the original LocalViz v2 experiment. Never initialize a fresh run."""

import argparse
import math
import os
import re
import signal
from importlib.metadata import version
from pathlib import Path

from batches import collate, examples
from recover import check, checkpoint_state, latest, read, save
from verify_state import PARAMETERS, saved_adapter, verify_optimizer

BASE = "Qwen/Qwen3.5-0.8B"
TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def plateau(history):
    best = math.inf
    stale = 0
    for entry in history:
        if "eval_loss" not in entry:
            continue
        loss = entry["eval_loss"]
        check(math.isfinite(loss), "Nonfinite validation loss")
        if best - loss > 0.002:
            best, stale = loss, 0
        elif entry["epoch"] >= 1.0:
            stale += 1
    return stale >= 3


def base_revision(run):
    pin = run / "base.json"
    requested = os.environ.get("LOCALVIZ_BASE_REVISION")
    if pin.exists():
        info = read(pin)
        check(info["model"] == BASE and requested in (None, info["revision"]), "Base pin differs")
        revision = info["revision"]
    elif requested:
        revision = requested
    else:
        from huggingface_hub import HfApi

        revision = HfApi().model_info(BASE).sha
    check(re.fullmatch("[0-9a-f]{40}", revision or ""), "Expected full Hub revision")
    if not pin.exists():
        save(pin, dict(model=BASE, revision=revision, original_revision_known=False))
    print(f"Continuation base {BASE}@{revision}. Colab did not record its original revision.")
    return revision


def arguments(run, bf16, **overrides):
    from transformers import TrainingArguments

    settings = dict(
        output_dir=str(run / "checkpoints"),
        per_device_train_batch_size=2,
        per_device_eval_batch_size=2,
        gradient_accumulation_steps=8,
        num_train_epochs=3,
        learning_rate=1e-4,
        warmup_steps=0.03,
        lr_scheduler_type="cosine",
        optim="adamw_torch",
        weight_decay=0.01,
        max_grad_norm=1.0,
        fp16=False,
        bf16=bf16,
        logging_steps=10,
        disable_tqdm=True,
        eval_strategy="steps",
        eval_steps=100,
        save_strategy="steps",
        save_steps=100,
        save_total_limit=None,
        save_only_model=False,
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        prediction_loss_only=True,
        report_to="none",
        seed=42,
        data_seed=42,
        remove_unused_columns=False,
        label_names=["labels"],
        dataloader_num_workers=0,
    )
    return TrainingArguments(**(settings | overrides))


def guard(folder, resumed):
    from transformers import TrainerCallback

    class Recovery(TrainerCallback):
        stop = False

        def request_stop(self, signum, frame):
            self.stop = True
            print("Stopping after the next completed optimizer step and save.")

        def on_train_begin(self, args, state, control, model, optimizer, lr_scheduler, **kwargs):
            from peft import get_peft_model_state_dict

            check(
                state.global_step == resumed and state.max_steps == 1119,
                "Training position changed",
            )
            check(args.get_warmup_steps(state.max_steps) == 34, "Warmup changed")
            verify_optimizer(optimizer, lr_scheduler.state_dict(), resumed)
            reference = saved_adapter(folder)
            actual = get_peft_model_state_dict(model, save_embedding_layers=False)
            check(actual.keys() == reference.keys(), "Adapter keys changed")
            for key, weight in actual.items():
                check(
                    weight.detach().cpu().equal(reference[key].to(weight.dtype)),
                    f"Adapter differs: {key}",
                )
            print(
                f"Restored adapter, AdamW and scheduler at step {resumed}. Next step {resumed + 1}."
            )

        def on_step_end(self, args, state, control, **kwargs):
            if state.global_step == resumed + 1:
                print(f"First resumed optimizer step complete: {state.global_step}")
            if state.global_step % 25 == 0 or self.stop:
                control.should_save = True
            if state.global_step == state.max_steps:
                control.should_evaluate = control.should_save = True
            if self.stop:
                control.should_training_stop = True

        def on_evaluate(self, args, state, control, **kwargs):
            if plateau(state.log_history):
                print("Validation plateau. Stopping under the original patience rule.")
                control.should_training_stop = control.should_save = True

        def on_save(self, args, state, control, **kwargs):
            path = Path(args.output_dir) / f"checkpoint-{state.global_step}"
            checkpoint_state(path, marker=False)
            saved_adapter(path)
            save(
                path.parent.parent / "precision.json",
                {"requested": "bf16" if args.bf16 else "fp32"},
            )
            save(path / "localviz-complete.json", {"step": state.global_step})
            print("Saved", path)

    return Recovery()


def train(run, precision):
    folder, state = latest(run)
    step = state["global_step"]
    if step == 1119 or plateau(state["log_history"]):
        print("Training already stopped. Evaluate", state["best_model_checkpoint"])
        return

    config = read(run / "run-config.json")
    check(config["model"] == BASE, "Wrong base model")
    expected_recipe = dict(
        seed=42,
        context=1024,
        batch=2,
        accum=8,
        epochs=3,
        lr=1e-4,
        rank=16,
        eval_steps=100,
        patience=3,
        validation_limit=0,
        gen_limit=80,
        bf16=False,
    )
    check(all(config[k] == v for k, v in expected_recipe.items()), "Unexpected Colab recipe")
    check(
        read(run / "training-policy.json")
        == dict(min_epochs=1.0, min_delta=0.002, precision="torch.float32", warmup_steps=0.03),
        "Unexpected training policy",
    )
    for package, expected in read(run / "dependency-versions.json").items():
        check(version(package) == expected, f"Expected {package}=={expected}")

    # Unsloth must patch Transformers before it is imported.
    from unsloth import FastLanguageModel  # isort: skip

    import torch
    from datasets import Dataset
    from transformers import Trainer, set_seed
    from verify_state import verify_checkpoint

    verify_checkpoint(folder)
    check(torch.cuda.is_available() and torch.cuda.device_count() == 1, "Expose one CUDA GPU")
    bf16 = precision == "bf16"
    check(
        not bf16 or torch.cuda.is_bf16_supported(including_emulation=False),
        "Native BF16 unavailable",
    )
    free, total = torch.cuda.mem_get_info()
    device = torch.cuda.get_device_name()
    print(f"{device}: {free / 2**30:.2f} / {total / 2**30:.2f} GiB free · requested {precision}")
    revision = base_revision(run)
    set_seed(42)
    model, processor = FastLanguageModel.from_pretrained(
        model_name=BASE,
        revision=revision,
        use_exact_model_name=True,
        max_seq_length=1024,
        dtype=torch.bfloat16 if bf16 else torch.float32,
        load_in_4bit=False,
        load_in_16bit=True,
        full_finetuning=False,
    )
    tokenizer = getattr(processor, "tokenizer", processor)
    training, validation = examples(run, tokenizer)
    model = FastLanguageModel.get_peft_model(
        model,
        r=16,
        target_modules=TARGETS,
        lora_alpha=32,
        lora_dropout=0,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=42,
    )
    FastLanguageModel.for_training(model)
    check(
        sum(p.numel() for p in model.parameters() if p.requires_grad) == PARAMETERS,
        "Unexpected trainable parameters",
    )
    precision_info = run / "precision.json"
    if precision_info.exists():
        check(read(precision_info)["requested"] == precision, "Keep the same precision on restart")
    callback = guard(folder, step)
    trainer = Trainer(
        model=model,
        args=arguments(run, bf16),
        processing_class=tokenizer,
        train_dataset=Dataset.from_list(training),
        eval_dataset=Dataset.from_list(validation),
        data_collator=collate,
        callbacks=[callback],
    )
    dtypes = sorted({str(p.dtype) for p in model.parameters()})
    print("Parameter types:", dtypes)
    save(
        run / f"launch-{step}.json",
        dict(device=device, revision=revision, requested=precision, dtypes=dtypes),
    )
    signal.signal(signal.SIGINT, callback.request_stop)
    signal.signal(signal.SIGTERM, callback.request_stop)
    trainer.train(resume_from_checkpoint=str(folder))
    print("Best validation loss:", trainer.state.best_metric, trainer.state.best_model_checkpoint)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--precision", choices=["fp32", "bf16"], default="fp32")
    args = parser.parse_args()
    train(args.run.resolve(), args.precision)
