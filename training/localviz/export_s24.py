"""Merge a local adapter, compare the GGUF and stage only inference files for Termux."""

import argparse
import hashlib
import json
import re
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from evaluate import compare, print_table, validation_rows
from fresh import DATASET_SHA, checkpoint_step
from recover import check, read, save, verify
from resume import BASE
from verify_state import saved_adapter

from youai.localviz.compiler import SYSTEM, compact_brief, j
from youai.localviz.pipeline import messages

ROOT = Path(__file__).resolve().parents[2]
NAME = "localviz-v2.1-0.8b-step400-q4_k_m.gguf"
PRIMARY = "qwen3.5-2b.gguf"
PRIMARY_SHA = "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223"
ASSET = "llama-b13700-bin-android-arm64-snapdragon.tar.gz"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def merge(run, out):
    import torch
    from peft import PeftModel, get_peft_model_state_dict
    from transformers import AutoModelForImageTextToText, AutoTokenizer

    pin = read(run / "base.json")
    recipe = read(run / "recipe.json")
    folder = run / "checkpoints/checkpoint-400"
    check(checkpoint_step(folder) == 400, "Unexpected checkpoint")
    check(read(folder / "trainer_state.json")["global_step"] == 400, "Step mismatch")
    check(recipe["dataset_sha256"] == DATASET_SHA, "Wrong experiment")
    check(pin["model"] == BASE and re.fullmatch("[0-9a-f]{40}", pin["revision"]), "Wrong base")
    check(recipe["revision"] == pin["revision"], "Base revision changed")
    source = dict(
        pin,
        step=400,
        adapter=digest(folder / "adapter_model.safetensors"),
        config=digest(folder / "adapter_config.json"),
        dataset=DATASET_SHA,
    )
    merged = out / "merged"
    if merged.exists():
        check(
            read(out / "source.json") == source, "Use a new export directory for a changed source"
        )
        return

    base = AutoModelForImageTextToText.from_pretrained(
        BASE,
        revision=pin["revision"],
        local_files_only=True,
        dtype=torch.float32,
        device_map={"": "cpu"},
    )
    model = PeftModel.from_pretrained(base, folder, strict_adapter_check="error")
    weights = get_peft_model_state_dict(model, save_embedding_layers=False)
    reference = saved_adapter(folder)
    check(weights.keys() == reference.keys(), "Adapter keys differ")
    for key, tensor in weights.items():
        check(tensor.detach().cpu().equal(reference[key].float()), f"Weight mismatch: {key}")
    del reference, weights
    standalone = model.merge_and_unload(safe_merge=True).to(dtype=torch.float16)
    check(not any("lora_" in k for k in standalone.state_dict()), "Unmerged tensors")
    tokenizer = AutoTokenizer.from_pretrained(BASE, revision=pin["revision"], local_files_only=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "merged"
        standalone.save_pretrained(stage)
        tokenizer.save_pretrained(stage)
        check((stage / "config.json").exists() and any(stage.glob("*.safetensors")), "Merge failed")
        save(out / "source.json", source)
        stage.rename(merged)
    print("Merged checkpoint 400 into", merged)


def evaluate(run, out):
    rows = validation_rows(run, 40)
    url = "http://127.0.0.1:18084"
    local = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def generate(brief):
        body = dict(
            model="localviz400",
            messages=messages(SYSTEM, j(compact_brief(brief))),
            temperature=0,
            max_tokens=256,
            stream=False,
            chat_template_kwargs={"enable_thinking": False},
        )
        request = urllib.request.Request(
            url + "/v1/chat/completions",
            data=j(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with local.open(request, timeout=180) as reply:
            return json.load(reply)["choices"][0]["message"]["content"] or ""

    command = [
        str(out / "build/bin/llama-server"),
        "-m",
        str(out / NAME),
        "--alias",
        "localviz400",
        "--host",
        "127.0.0.1",
        "--port",
        "18084",
        "-ngl",
        "0",
        "-c",
        "4096",
        "--parallel",
        "1",
        "--jinja",
        "--reasoning",
        "off",
        "-n",
        "1024",
    ]
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", 18084))
    with (out / "llama-server.log").open("w") as log:
        process = subprocess.Popen(command, stdout=log, stderr=log)
        try:
            for _ in range(240):
                check(process.poll() is None, f"Server exited. See {log.name}")
                try:
                    with local.open(url + "/health", timeout=2) as reply:
                        if json.load(reply).get("status") == "ok":
                            break
                except OSError:
                    pass
                time.sleep(0.5)
            else:
                raise TimeoutError(f"Server unavailable. See {log.name}")
            report = Path(tempfile.mkdtemp(dir=out, prefix="q4-eval-"))
            totals = compare("q4", rows, generate, report)
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    summary = dict(sha256=digest(out / NAME), results=totals, report=str(report))
    save(out / "q4-results.json", summary)
    print_table({"q4": totals})
    print("Compare against step 400: 120/120 valid, 40/40 in each slice.")


def fetch(path, url, expected):
    if not path.exists():
        stage = path.with_suffix(".partial")
        subprocess.run(["curl", "-fL", "--retry", "3", "-o", str(stage), url], check=True)
        verify(stage, expected)
        stage.replace(path)
    verify(path, expected)


def package(out):
    result = read(out / "q4-results.json")
    verify(out / NAME, result["sha256"])
    print_table({"q4": result["results"]})
    if any(group["correct_views"] != group["total"] for group in result["results"].values()):
        print("Q4 missed some reference decisions. See", result["report"])
    metadata = "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/b13700"
    with urllib.request.urlopen(metadata, timeout=40) as response:
        asset = next(a for a in json.load(response)["assets"] if a["name"] == ASSET)
    checksum = asset["digest"].removeprefix("sha256:")
    check(re.fullmatch("[0-9a-f]{64}", checksum), "Missing GitHub release digest")
    fetch(
        out / ASSET,
        f"https://github.com/ggml-org/llama.cpp/releases/download/b13700/{ASSET}",
        checksum,
    )
    fetch(
        out / PRIMARY,
        "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf",
        PRIMARY_SHA,
    )
    files = [NAME, PRIMARY, ASSET, "app.tar", "install-phone.sh"]
    subprocess.run(
        [
            "git",
            "archive",
            "--format=tar",
            "-o",
            str(out / "app.tar"),
            "HEAD",
            "src",
            "bin",
            "config/deployments",
            "config/profiles",
            "install.sh",
        ],
        cwd=ROOT,
        check=True,
    )
    shutil.copyfile(Path(__file__).with_name("install-phone.sh"), out / "install-phone.sh")
    (out / "SHA256SUMS").write_text("".join(f"{digest(out / name)}  {name}\n" for name in files))
    target = out / "You-AI-S24.tar"
    with tarfile.open(out / "transfer.tmp", "w") as tar:
        for name in files + ["SHA256SUMS"]:
            tar.add(out / name, arcname=name)
    (out / "transfer.tmp").replace(target)
    print(f"Transfer only {target}")
    print("Compare this SHA-256 on the phone:", digest(target))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["merge", "evaluate", "package"])
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    run = args.run.resolve()
    out = run / "export-400"
    out.mkdir(exist_ok=True)
    if args.action == "merge":
        merge(run, out)
    elif args.action == "evaluate":
        evaluate(run, out)
    else:
        package(out)
