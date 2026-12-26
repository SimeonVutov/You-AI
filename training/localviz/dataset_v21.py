"""Build the LocalViz v2.1 selection corpus from the audited v2 train and validation files."""

import argparse
import hashlib
import json
import random
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from prepare import COUNTS, ROOT, encode, records
from recover import check, read

from youai.localviz.compiler import SYSTEM, compact_brief, compile_design, j

ARCHIVE = "LocalViz-v2.1-Dataset.zip"
WIDTH = 768
EXCLUDED = {"eb6e58a37d02ef26"}  # DNA strand labels overlap in the source geometry.


def messages(brief, design):
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": j(compact_brief(brief))},
        {"role": "assistant", "content": j(design)},
    ]


def variant(meta, pool, rng, abstain):
    original = list(meta["brief"]["views"].items())
    tag, correct = original[0]
    viable = [
        other
        for other in pool
        if other["split_group"] != meta["split_group"] and other["family"] != meta["family"]
    ]
    matched = [other for other in viable if other["domain"] == meta["domain"]]
    first = rng.choice(matched or viable)
    other_views = [next(iter(first["brief"]["views"].values()))]
    if abstain:
        remaining = [
            other
            for other in viable
            if other["family"] != first["family"] and other["split_group"] != first["split_group"]
        ]
        matched = [other for other in remaining if other["domain"] == meta["domain"]]
        second = rng.choice(matched or remaining)
        other_views.append(next(iter(second["brief"]["views"].values())))
    candidates = [(None, view) for view in other_views]
    if not abstain:
        candidates.append((tag, correct))
    rng.shuffle(candidates)
    brief = dict(meta["brief"], views={})
    design = {"panels": []}
    for key, (old_key, view) in zip(("a", "b"), candidates, strict=True):
        brief["views"][key] = {k: v for k, v in view.items() if k != "design_hint"}
        if old_key is not None:
            design["panels"].append(dict(meta["design"]["panels"][0], view=key))
    return dict(
        meta,
        id=meta["id"] + ("-decline" if abstain else "-choose"),
        brief=brief,
        design=design,
        slice="decline" if abstain else "choose",
    )


def build(source, tokenizer, output):
    hashes = read(ROOT / "docs/localviz-audit.json")["sha256"]
    manifest = {"version": "2.1", "width": WIDTH, "source_sha256": hashes, "splits": {}}
    chunks = {}
    groups, families = {}, {}
    for split, limit in (("train", 1536), ("validation", 384)):
        source_rows = list(records(source, split, hashes))
        check(len(source_rows) == COUNTS[split], "Unexpected source size")
        rows = []
        by_domain = defaultdict(list)
        for chat, meta in source_rows:
            check(meta["split"] == split, "Invalid source split")
            for key, seen in (("split_group", groups), ("family", families)):
                check(seen.setdefault(meta[key], split) == split, f"{key} crosses partitions")
            if meta["id"] in EXCLUDED:
                continue
            check(
                [json.loads(m["content"]) for m in chat["messages"][1:]]
                == [compact_brief(meta["brief"]), meta["design"]],
                "Source supervision differs",
            )
            core = {
                key: meta[key]
                for key in ("id", "domain", "family", "split_group", "brief", "design")
            }
            rows.append(dict(core, slice="original"))
            if len(meta["brief"]["views"]) == 1 and len(meta["design"]["panels"]) == 1:
                by_domain[meta["domain"]].append(core)

        rng = random.Random(211 if split == "train" else 212)
        eligible = [meta for pool in by_domain.values() for meta in pool]
        check(len({m["split_group"] for m in eligible}) >= 4, "Too few independent concepts")
        rng.shuffle(eligible)
        # One variation per source. Replacements and choices share the same candidate ID scheme.
        for meta in eligible[:limit]:
            rows.append(variant(meta, eligible, rng, len(rows) % 4 == 0))

        stats = Counter()
        baseline = Counter()
        maximum = 0
        kept = []
        for row in rows:
            compile_design(row["brief"], row["design"])
            _, ids = encode(tokenizer, messages(row["brief"], row["design"]), width=WIDTH)
            maximum = max(maximum, len(ids))
            kind = row["slice"]
            stats[kind] += 1
            targets = [p["view"] for p in row["design"]["panels"]]
            baseline[kind] += list(row["brief"]["views"])[:1] == targets
            kept.append(j(row))
        data = ("\n".join(kept) + "\n").encode()
        chunks[f"{split}.jsonl"] = data
        manifest["splits"][split] = dict(
            count=len(kept),
            maximum_tokens=maximum,
            slices=stats,
            first_view_matches=baseline,
            sha256=hashlib.sha256(data).hexdigest(),
        )
    with zipfile.ZipFile(output, "x") as archive:
        for name, data in chunks.items():
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr(zipfile.ZipInfo("manifest.json"), j(manifest))
    print(json.dumps(manifest["splits"], indent=2))


if __name__ == "__main__":
    from transformers import AutoTokenizer

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("tokenizer", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(
        args.source,
        AutoTokenizer.from_pretrained(args.tokenizer, local_files_only=True),
        args.output,
    )
