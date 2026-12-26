"""Reproduce the exact Colab supervision boundaries with the saved tokenizer."""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from youai.localviz.compiler import SYSTEM, compact_brief, compile_design

COUNTS = {"train": 5967, "validation": 771, "test": 744}
WIDTH = 576
ROOT = Path(__file__).resolve().parents[2]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(tok, messages, *, width=WIDTH):
    prompt = tok.apply_chat_template(
        messages[:2], tokenize=False, add_generation_prompt=True, enable_thinking=False
    )
    ids = tok(prompt, add_special_tokens=False)["input_ids"]
    target = tok(messages[-1]["content"], add_special_tokens=False)["input_ids"]
    eos = tok.convert_tokens_to_ids("<|im_end|>")
    require(
        tok.convert_ids_to_tokens(eos) == "<|im_end|>" and target, "End token or target missing"
    )
    require(
        len(ids) + len(target) + 1 <= width, "Example exceeds fixed width, refusing to truncate"
    )
    return [len(ids), ids + target + [eos]]


def records(data, split, hashes):
    files = []
    for suffix in ("", "_metadata"):
        name = f"{split}{suffix}.jsonl"
        raw = (data / name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == hashes[name], f"Unexpected file: {name}")
        files.append([json.loads(line) for line in raw.splitlines()])
    return zip(*files, strict=True)


def prepare(data, run, output):
    from transformers import AutoTokenizer

    cfg = json.loads((run / "run-config.json").read_text())
    hashes = json.loads((ROOT / "docs/localviz-audit.json").read_text())["sha256"]
    checkpoint = run / "checkpoints/checkpoint-700"
    tok = AutoTokenizer.from_pretrained(checkpoint, local_files_only=True)
    stats = {"width": WIDTH, "pad": tok.pad_token_id, "splits": {}}
    ids = set()
    groups = {}
    encoded = {}
    for split, count in COUNTS.items():
        require(cfg["dataset_sha256"][split] == hashes[split + ".jsonl"], "Run dataset changed")
        order = []
        samples = []
        for row, meta in records(data, split, hashes):
            key = meta["id"]
            require(meta["split"] == split and key not in ids, "Wrong partition or duplicate ID")
            require(groups.setdefault(meta["split_group"], split) == split, "Group leakage")
            ids.add(key)
            order.append(key)
            messages = row["messages"]
            require([m["role"] for m in messages] == ["system", "user", "assistant"], "Bad roles")
            require(messages[0]["content"] == SYSTEM, "Wrong system prompt")
            require(
                json.loads(messages[1]["content"]) == compact_brief(meta["brief"]), "Brief mismatch"
            )
            require(json.loads(messages[2]["content"]) == meta["design"], "Target mismatch")
            compile_design(meta["brief"], meta["design"])
            if split != "test":
                samples.append([key, *encode(tok, messages)])
        require(len(order) == count, "Wrong split count")
        if split == "train":
            require(order == cfg["train_ids"], "Training order mismatch")
        if samples:
            lengths = [len(x[2]) for x in samples]
            stats["splits"][split] = dict(
                count=count,
                maximum=max(lengths),
                mean=sum(lengths) / count,
                supervised=sum(len(i) - p for _, p, i in samples),
            )
            encoded[split] = samples
        print(split, count, "verified", flush=True)

    # Make the small transfer archive deterministic and keep test examples out.
    with zipfile.ZipFile(output, "x") as archive:

        def add(name, raw):
            archive.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)

        add("summary.json", json.dumps(stats))
        for split, samples in encoded.items():
            add(
                split + ".tokens.jsonl",
                "\n".join(json.dumps(x, separators=(",", ":")) for x in samples),
            )
            for suffix in ("", "_metadata"):
                name = f"{split}{suffix}.jsonl"
                add(name, (data / name).read_bytes())
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    a = parser.parse_args()
    prepare(a.data, a.run, a.output)
