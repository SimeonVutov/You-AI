"""Compare LocalViz designers by generating and compiling held-out designs."""

import argparse
import json
import os
import random
import re
import tempfile
import zipfile
from contextlib import nullcontext
from pathlib import Path

from dataset_v21 import ARCHIVE
from fresh import DATASET_SHA, checkpoint_step
from recover import check, read, save, verify
from resume import BASE
from verify_state import saved_adapter

from youai.localviz.brief import parse
from youai.localviz.compiler import SYSTEM, compact_brief, compile_design, j
from youai.localviz.pipeline import baseline, messages


def validation_rows(run, per_slice):
    path = run / ARCHIVE
    verify(path, DATASET_SHA)
    with zipfile.ZipFile(path) as archive:
        rows = [json.loads(line) for line in archive.read("validation.jsonl").splitlines()]
    rng = random.Random(42)
    selected = []
    for name in ("original", "choose", "decline"):
        group = [row for row in rows if row["slice"] == name]
        check(group, f"No validation examples for {name}")
        selected.extend(rng.sample(group, min(per_slice, len(group))) if per_slice else group)
    # Interleave slices so progress reflects a mixture of tasks.
    rng.shuffle(selected)
    return selected


def score(row, raw):
    reference = row["design"]
    expected = sorted(panel["view"] for panel in reference["panels"])
    result = {
        "id": row["id"],
        "slice": row["slice"],
        "request": row["brief"]["request"],
        "reference": reference,
        "raw": raw,
    }
    try:
        design = parse(raw)
        compile_design(row["brief"], design)
    except (ValueError, KeyError, TypeError, IndexError, RecursionError) as error:
        return result | {
            "valid": False,
            "correct_views": False,
            "exact_design": False,
            "error": str(error),
        }
    chosen = sorted(panel["view"] for panel in design["panels"])
    return result | {
        "valid": True,
        "correct_views": chosen == expected,
        "exact_design": design == reference,
        "design": design,
    }


def summarize(results):
    totals = {}
    for name in ("original", "choose", "decline"):
        group = [result for result in results if result["slice"] == name]
        totals[name] = {"total": len(group)}
        for key in ("valid", "correct_views", "exact_design"):
            totals[name][key] = sum(row[key] for row in group)
    return totals


def compare(name, rows, generate, output):
    print(f"{name}: {len(rows)} briefs", flush=True)
    results = []
    with (output / f"{name}.jsonl").open("x", encoding="utf-8", buffering=1) as stream:
        for index, row in enumerate(rows, start=1):
            result = score(row, generate(row["brief"]))
            stream.write(j(result) + "\n")
            results.append(result)
            if index % 20 == 0:
                print(f"  {index}/{len(rows)}", flush=True)
    return summarize(results)


def trained_designers(run, steps):
    """Load the exact cached base once and attach both local adapters."""
    import torch
    from peft import PeftModel, get_peft_model_state_dict
    from transformers import AutoModelForImageTextToText, AutoTokenizer, GenerationConfig

    check(torch.cuda.is_available(), "CUDA unavailable in the training environment")
    check(torch.cuda.is_bf16_supported(including_emulation=False), "Use a GPU with native BF16")
    pin = read(run / "base.json")
    revision = pin["revision"]
    check(pin["model"] == BASE and re.fullmatch(r"[a-f0-9]{40}", revision), "Invalid run base pin")
    check(read(run / "recipe.json")["revision"] == revision, "Run recipe and base pin differ")
    base = AutoModelForImageTextToText.from_pretrained(
        BASE,
        revision=revision,
        local_files_only=True,
        dtype=torch.bfloat16,
        device_map={"": "cuda:0"},
    )
    model = None
    tokenizer = AutoTokenizer.from_pretrained(
        BASE,
        revision=revision,
        local_files_only=True,
    )
    for step in steps:
        path = run / "checkpoints" / f"checkpoint-{step}"
        checkpoint_step(path)
        name = f"step-{step}"
        check(
            read(path / "adapter_config.json")["base_model_name_or_path"] == BASE,
            "Wrong adapter base",
        )
        if model is None:
            model = PeftModel.from_pretrained(
                base, path, adapter_name=name, strict_adapter_check="error"
            )
        else:
            model.load_adapter(path, adapter_name=name, strict_adapter_check="error")
        reference = saved_adapter(path)
        weights = get_peft_model_state_dict(model, adapter_name=name, save_embedding_layers=False)
        check(weights.keys() == reference.keys(), f"Adapter keys differ for {name}")
        for key, weight in weights.items():
            check(
                weight.detach().cpu().equal(reference[key].to(weight.dtype)),
                f"{name}: {key} differs",
            )
        print(f"Loaded and checked {name}", flush=True)

    check(model is not None, "Select a checkpoint")
    model.eval()
    end = tokenizer.convert_tokens_to_ids("<|im_end|>")
    check(tokenizer.convert_ids_to_tokens(end) == "<|im_end|>", "Training end token is missing")
    check(tokenizer.pad_token_id is not None, "Training pad token is missing")
    config = GenerationConfig(
        max_new_tokens=256,
        do_sample=False,
        use_cache=True,
        eos_token_id=end,
        pad_token_id=tokenizer.pad_token_id,
    )

    def generate(brief):
        prompt = tokenizer.apply_chat_template(
            messages(SYSTEM, j(compact_brief(brief))),
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        inputs = tokenizer(prompt, return_tensors="pt", add_special_tokens=False).to(base.device)
        with torch.inference_mode():
            result = model.generate(**inputs, generation_config=config)
        return tokenizer.decode(
            result[0, inputs["input_ids"].shape[-1] :], skip_special_tokens=True
        )

    for name in ["base", *(f"step-{step}" for step in steps)]:
        inactive = name == "base"
        if not inactive:
            model.set_adapter(name, inference_mode=True)
        with model.disable_adapter() if inactive else nullcontext():
            yield name, generate


def print_table(totals):
    print("\nModel             Valid output   Original views   Choose views   Decline both")
    for name, slices in totals.items():
        valid = sum(group["valid"] for group in slices.values())
        total = sum(group["total"] for group in slices.values())
        cells = [f"{valid}/{total}"]
        for label in ("original", "choose", "decline"):
            group = slices[label]
            cells.append(f"{group['correct_views']}/{group['total']}")
        print(f"{name:<18}{cells[0]:<15}{cells[1]:<17}{cells[2]:<15}{cells[3]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    default_run = default_data / "you-ai/training/localviz-v21-08b-r16"
    parser.add_argument(
        "--run", type=Path, default=Path(os.environ.get("LOCALVIZ_FRESH_RUN") or default_run)
    )
    parser.add_argument("--steps", nargs="+", type=int, default=[400, 1407])
    parser.add_argument(
        "--per-slice", type=int, default=40, help="Number per slice. Use 0 for all validation rows."
    )
    parser.add_argument(
        "--baselines-only",
        action="store_true",
        help="Run the deterministic selectors without loading a model.",
    )
    args = parser.parse_args()
    check(args.per_slice >= 0, "Invalid sample size")
    check(
        min(args.steps) > 0 and len(set(args.steps)) == len(args.steps),
        "Expected distinct positive steps",
    )
    run = args.run.resolve()
    rows = validation_rows(run, args.per_slice)
    out_root = run / "evaluation"
    out_root.mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="comparison-", dir=out_root))
    print("Report directory:", output, flush=True)

    totals = {}
    totals["runtime-fallback"] = compare(
        "runtime-fallback", rows, lambda brief: j(baseline(brief)), output
    )
    totals["first-view"] = compare(
        "first-view",
        rows,
        lambda brief: j({"panels": baseline(brief)["panels"][:1]}),
        output,
    )
    if not args.baselines_only:
        for name, generate in trained_designers(run, args.steps):
            totals[name] = compare(name, rows, generate, output)

    save(
        output / "summary.json", {"data": ARCHIVE, "dataset_sha256": DATASET_SHA, "models": totals}
    )
    print_table(totals)
    print("Raw decisions and summary:", output)


if __name__ == "__main__":
    main()
