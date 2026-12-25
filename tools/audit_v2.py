"""Read the extracted LocalViz v2 archive without importing or modifying its code."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from numerics import invariants, require

from youai.contracts import unique_fields
from youai.localviz.compiler import SYSTEM, compact_brief, compile_design, j


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique_fields)


def fingerprint(value):
    return hashlib.sha256(j(value).encode()).hexdigest()


def audit(root, training=None):
    data = root / "data"
    gallery = root / "gallery"
    seen = {}
    groups = {}
    stats = Counter()
    families = Counter()
    kinds = Counter()
    decisions = Counter()
    issues = []
    review = []
    flags = Counter()
    repeated = defaultdict(set)
    splits = Counter()
    targets = Counter()
    hashes = {}

    for split in ("train", "validation", "test"):
        source = data / f"{split}_metadata.jsonl"
        chat = data / f"{split}.jsonl"
        for path in (source, chat):
            hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            if training:
                require(
                    path.read_bytes() == (training / path.name).read_bytes(), path.name + " differs"
                )

        with source.open() as meta, chat.open() as prompts:
            for index, (line, target) in enumerate(zip(meta, prompts, strict=True), 1):
                try:
                    row = parse(line)
                    messages = parse(target)["messages"]
                    key = row["id"]
                    require(key not in seen and row["split"] == split, "identity")
                    for field in ("split_group", "family"):
                        require(
                            groups.setdefault((field, row[field]), split) == split,
                            field + " leakage",
                        )
                    brief = row["brief"]
                    design = row["design"]
                    require(
                        [m["role"] for m in messages] == ["system", "user", "assistant"], "roles"
                    )
                    require(messages[0]["content"] == SYSTEM, "system")
                    require(parse(messages[1]["content"]) == compact_brief(brief), "brief")
                    require(parse(messages[2]["content"]) == design, "design")

                    panels = compile_design(brief, design)
                    digest = fingerprint(panels)
                    seen[key] = digest
                    if compile_design(brief, {"panels": []}) == []:
                        stats["empty_design_compiles"] += 1
                    targets[j(design)] += 1
                    if panels:
                        require(
                            groups.setdefault(("compiled", digest), split) == split,
                            "duplicate panel set",
                        )
                    repeated[" ".join(brief["request"].casefold().split())].add(split)
                    decisions[f"{len(brief['views'])} views / {len(panels)} selected"] += 1
                    splits[split] += 1
                    for p, s in zip(design["panels"], panels, strict=True):
                        v = brief["views"][p["view"]]
                        kinds[v["kind"]] += 1
                        if p["annotation"] == "none" and v.get("note"):
                            flags["none with visible source note"] += 1
                        if p["focus"] != "none" and v["kind"] in {"plot", "scatter"}:
                            flags["plot or scatter focus requested"] += 1
                        require(len(j(s).encode()) <= 600000, "size")
                        require(v.get("note", "") in s.get("caption", ""), "missing note")
                        if "story" in s:
                            require(
                                2 <= len(s["story"]) <= 30
                                and all(f["objects"] and f["label"] for f in s["story"]),
                                "story",
                            )
                        if s["viz"] == "scene":
                            for frame in s.get("story", [s]):
                                texts = [o for o in frame["objects"] if o["type"] == "text"]
                                positions = defaultdict(list)
                                for t in texts:
                                    positions[round(t["x"], 2), round(t["y"], 2)].append(t["text"])
                                for pos, labels in positions.items():
                                    if len(labels) > 1:
                                        review.append(
                                            (
                                                split,
                                                index,
                                                key,
                                                row["family"],
                                                "coincident text",
                                                pos,
                                                labels,
                                            )
                                        )
                                if any(
                                    not (0 <= o["x"] <= s["width"] and 0 <= o["y"] <= s["height"])
                                    for o in texts
                                ):
                                    issues.append(
                                        (
                                            split,
                                            index,
                                            key,
                                            row["family"],
                                            "text anchor outside scene",
                                        )
                                    )
                                    break
                    count = invariants(row)
                    if count:
                        stats["numeric_units"] += count
                        families[row["family"]] += 1
                except Exception as exc:
                    issues.append((split, index, str(exc)))
    archived = set()
    for family in parse((gallery / "manifest.json").read_text()):
        rows = parse((gallery / family["file"]).read_text())
        require(len(rows) == family["count"], "family count")
        for record in rows:
            key = record["id"]
            require(
                key not in archived and seen[key] == fingerprint(record["compiled"]),
                "gallery " + key,
            )
            archived.add(key)
    require(archived == seen.keys(), "gallery coverage")
    index = parse((gallery / "all-index.json").read_text())
    require(len(index) == len(seen) and {r["id"] for r in index} == archived, "gallery index")
    quarantine = [
        parse(line)["id"] for line in (data / "quarantine.jsonl").read_text().splitlines()
    ]
    require(
        len(set(quarantine)) == len(quarantine) and not set(quarantine) & archived, "quarantine IDs"
    )
    summary = parse((root / "summary.json").read_text())
    require(
        len(seen) + len(quarantine) == summary["source_examples"]
        and kinds == summary["representations"]
        and splits == summary["splits"],
        "summary",
    )
    return dict(
        splits=splits,
        panels=sum(kinds.values()),
        kinds=kinds,
        quarantine=len(quarantine),
        decisions=decisions,
        distinct_designs=len(targets),
        most_common_design_count=targets.most_common(1)[0][1],
        cross_split_requests=sum(len(v) > 1 for v in repeated.values()),
        stats=stats,
        numeric_records=sum(families.values()),
        numeric_families=families,
        sha256=hashes,
        review=review,
        flags=flags,
        issues=issues,
    )


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("root", type=Path)
    args.add_argument("--training-data", type=Path)
    options = args.parse_args()
    result = audit(options.root, options.training_data)
    print(json.dumps(result, indent=2))
    raise SystemExit(bool(result["issues"]))
