"""Install trusted v2 training examples for explicit replay. Leave evaluation sets out."""

import argparse
import json
import re
from pathlib import Path

from youai.localviz.compiler import compile_design, j


def install(root, directory, selected):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    found = set()
    with (root / "data/train_metadata.jsonl").open(encoding="utf-8") as source:
        for line in source:
            entry = json.loads(line)
            key = entry["id"]
            if selected and key not in selected:
                continue
            if entry["split"] != "train" or not re.fullmatch("[a-f0-9]{16}", key):
                raise ValueError("Invalid training entry")
            record = {k: entry[k] for k in ("brief", "design")}
            compile_design(**record)
            raw = j(record).encode()
            if len(raw) > 200000:
                raise ValueError("Brief too large: " + key)
            path = directory / (key + ".json")
            try:
                with path.open("xb") as file:
                    file.write(raw)
            except FileExistsError:
                if path.is_symlink() or path.read_bytes() != raw:
                    raise ValueError(f"Different brief already present at {path}") from None
            found.add(key)
    if selected - found:
        raise ValueError("Missing training IDs: " + ", ".join(sorted(selected - found)))
    print(f"{len(found)} verified references in {directory}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--directory", type=Path, default=Path.home() / ".local/share/you-ai/briefs"
    )
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument("--id", action="append", default=[])
    choices.add_argument("--all-training", action="store_true")
    args = parser.parse_args()
    install(args.root, args.directory, set(args.id))
