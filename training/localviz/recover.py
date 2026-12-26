"""Import the verified v2 Drive snapshot once, without extracting executable code."""

import argparse
import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

RUN_ID = "localviz-v2-08b-r16-v1"
SOURCE = "LocalViz-training-20261225T183813Z-1-001.zip"
SOURCE_SHA = "84da3c41dd0cfba98a94e4b70ea0e4f95ab83080868e52d8005db6727508b48a"
DATA = "LocalViz-v2-Prepared.zip"
DATA_SHA = "a66f6ea0e673412f16e93ded7b60d25d97fafb902313fc185c3a25992c0542af"
STEPS = (400, 500, 600, 700)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(path, digest):
    with path.open("rb") as f:
        check(
            hashlib.file_digest(f, "sha256").hexdigest() == digest, f"Unexpected contents: {path}"
        )


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2))
    temp.replace(path)


def checkpoint_state(folder, marker=True):
    step = int(folder.name.split("-")[-1])
    state = read(folder / "trainer_state.json")
    check(
        state["global_step"] == step and state["max_steps"] == 1119,
        f"Unexpected schedule at {folder}",
    )
    if marker:
        check(read(folder / "localviz-complete.json")["step"] == step, "Wrong completion marker")
    adapter = read(folder / "adapter_config.json")
    check(adapter["r"] == 16 and adapter["lora_alpha"] == 32, "Incompatible adapter")
    check((folder / "adapter_model.safetensors").stat().st_size > 0, "Empty adapter")
    for name in ("optimizer.pt", "scheduler.pt", "rng_state.pth"):
        with zipfile.ZipFile(folder / name) as archive:
            check(archive.testzip() is None, f"Corrupt {name}")
    return state


def latest(run):
    root = run / "checkpoints"
    paths = sorted(root.glob("checkpoint-[0-9]*"), key=lambda p: int(p.name.split("-")[-1]))
    check(paths, "No saved state. Fresh training is disabled.")
    folder = paths[-1]
    check(
        (folder / "localviz-complete.json").is_file(),
        f"Inspect incomplete checkpoint before proceeding: {folder}",
    )
    state = checkpoint_state(folder)
    check(state["global_step"] >= 700, "Refusing to rewind before the imported checkpoint")
    best = root / Path(state["best_model_checkpoint"]).name
    check(
        str(best) == state["best_model_checkpoint"],
        "Run moved. Rebase the working copy before continuing.",
    )
    checkpoint_state(best)
    return folder, state


def install(source, run):
    run = run.resolve()
    if not run.exists():
        verify(source / SOURCE, SOURCE_SHA)
        verify(source / DATA, DATA_SHA)
        run.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=run.parent) as tmp:
            stage = Path(tmp) / "run"
            prefix = f"LocalViz-training/{RUN_ID}/"
            with zipfile.ZipFile(source / SOURCE) as archive:
                for entry in archive.infolist():
                    name = entry.filename
                    if entry.is_dir():
                        continue
                    check(name.startswith(prefix), "Unexpected archive root")
                    local = Path(name[len(prefix) :])
                    check(not local.is_absolute() and ".." not in local.parts, "Invalid path")
                    dest = stage / local
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as src, dest.open("xb") as dst:
                        shutil.copyfileobj(src, dst)

            root = stage / "checkpoints"
            for step in STEPS:
                folder = root / f"checkpoint-{step}"
                state = checkpoint_state(folder)
                best = Path(state["best_model_checkpoint"]).name
                if not (root / best).is_dir():
                    # Drive rotated out step 200. Preserve the older historical pointer.
                    check(step == 400 and best == "checkpoint-200", "Best checkpoint missing")
                    continue
                state["best_model_checkpoint"] = str(run / "checkpoints" / best)
                save(folder / "trainer_state.json", state)
            shutil.copyfile(source / DATA, stage / DATA)
            save(stage / "import.json", dict(source=SOURCE_SHA, dataset=DATA_SHA))
            stage.rename(run)

    check(
        read(run / "import.json") == dict(source=SOURCE_SHA, dataset=DATA_SHA),
        "Unrelated run folder",
    )
    verify(run / DATA, DATA_SHA)
    folder, state = latest(run)
    print(
        f"Resume {folder.name} of 1119 · best {Path(state['best_model_checkpoint']).name} · loss {state['best_metric']:.6f}"
    )
    print("Working copy:", run)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("downloads", type=Path)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    install(args.downloads, args.run)
