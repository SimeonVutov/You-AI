"""Read the frozen v2 corpus and reproduce the original validation order."""

import collections
import json
import random
import zipfile

from prepare import COUNTS, WIDTH, encode
from recover import DATA, DATA_SHA, check, read, verify

PAD = 248044


def balanced_order(metadata):
    rng = random.Random(42)
    buckets = collections.defaultdict(list)
    for index, row in enumerate(metadata):
        buckets[row["family"]].append(index)

    keys = list(buckets)
    rng.shuffle(keys)
    for bucket in buckets.values():
        rng.shuffle(bucket)
    while any(buckets.values()):
        for key in keys:
            if buckets[key]:
                yield buckets[key].pop()


def example(boundary, ids, *, width=WIDTH):
    check(0 < boundary < len(ids) - 1 and len(ids) <= width, "Invalid training boundary")
    return {
        "input_ids": ids,
        "labels": [-100] * boundary + ids[boundary:],
        "attention_mask": [1] * len(ids),
    }


def collate(rows, *, width=WIDTH, pad=PAD):
    import torch

    result = {}
    for key, padding in (("input_ids", pad), ("labels", -100), ("attention_mask", 0)):
        values = []
        for row in rows:
            length = len(row[key])
            check(length == len(row["input_ids"]) <= width, "Invalid sequence length")
            values.append(row[key] + [padding] * (width - length))
        result[key] = torch.tensor(values, dtype=torch.long)
    return result


def examples(run, tokenizer):
    verify(run / DATA, DATA_SHA)
    check(tokenizer.pad_token_id == PAD, "Base tokenizer padding differs from Colab")
    train_ids = read(run / "run-config.json")["train_ids"]
    baseline = [r["id"] for r in read(run / "baseline-validation.json")["results"]]
    result = []
    with zipfile.ZipFile(run / DATA) as archive:

        def rows(name):
            return [json.loads(line) for line in archive.read(name + ".jsonl").splitlines()]

        for split in ("train", "validation"):
            tokens = rows(split + ".tokens")
            records = rows(split)
            metadata = rows(split + "_metadata")
            check(len(tokens) == COUNTS[split], "Invalid example count")
            dataset = []
            for (key, boundary, ids), row, meta in zip(tokens, records, metadata, strict=True):
                check(key == meta["id"] and meta["split"] == split, "Example mismatch")
                check(
                    encode(tokenizer, row["messages"]) == [boundary, ids],
                    f"Tokenizer differs on {key}",
                )
                dataset.append(example(boundary, ids))

            if split == "train":
                check([item[0] for item in tokens] == train_ids, "Training order changed")
            else:
                order = list(balanced_order(metadata))
                check([tokens[i][0] for i in order[:80]] == baseline, "Baseline subset changed")
                dataset = [dataset[i] for i in order]
            result.append(dataset)
            print(f"{split}: {len(dataset)} examples matched, width {WIDTH}", flush=True)
    return result
