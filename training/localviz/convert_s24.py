"""Expose the saved Qwen tokenization pipeline to b13700's Transformers 4 converter."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path


def stage_model(source, stage):
    for entry in source.iterdir():
        if entry.name != "tokenizer_config.json":
            (stage / entry.name).symlink_to(entry.resolve())

    config = json.loads((source / "tokenizer_config.json").read_text())
    if config.get("tokenizer_class") == "Qwen3_5Tokenizer":
        if not (source / "tokenizer.json").is_file():
            raise ValueError("Missing serialized Qwen tokenizer")
        # Transformers 4 uses a different key for an ordered list of special tokens.
        config["tokenizer_class"] = "PreTrainedTokenizerFast"
        if isinstance(config.get("extra_special_tokens"), list):
            config["additional_special_tokens"] = config.pop("extra_special_tokens")
    (stage / "tokenizer_config.json").write_text(json.dumps(config, ensure_ascii=False))


def check_tokenizer(stage):
    from tokenizers import Tokenizer
    from transformers import AutoTokenizer

    backend = Tokenizer.from_file(str(stage / "tokenizer.json"))
    tokenizer = AutoTokenizer.from_pretrained(stage, local_files_only=True)
    if tokenizer.get_vocab() != backend.get_vocab():
        raise ValueError("Conversion changed the tokenizer vocabulary")
    if tokenizer.eos_token_id != 248046 or tokenizer.pad_token_id != 248044:
        raise ValueError("Unexpected Qwen EOS or padding ID")
    for sample in ("<|im_start|>assistant\n", '{"panels":[]}<|im_end|>', "π × 10⁻⁶\nДелфт"):
        if (
            tokenizer.encode(sample, add_special_tokens=False)
            != backend.encode(sample, add_special_tokens=False).ids
        ):
            raise ValueError("Converter token IDs differ from the saved tokenizer")
    print("Verified Qwen vocabulary, EOS, padding and sample token IDs.", flush=True)


def convert(out):
    script = out / "llama.cpp/convert_hf_to_gguf.py"
    with tempfile.TemporaryDirectory(dir=out, prefix="convert-") as tmp:
        stage = Path(tmp) / "merged"
        stage.mkdir()
        stage_model(out / "merged", stage)
        check_tokenizer(stage)
        output = Path(tmp) / "model.gguf"
        subprocess.run(
            [sys.executable, str(script), str(stage), "--outfile", str(output), "--outtype", "f16"],
            check=True,
        )
        with output.open("rb") as stream:
            if stream.read(4) != b"GGUF":
                raise ValueError("Missing GGUF header")
        output.replace(out / "f16.gguf")


if __name__ == "__main__":
    convert(Path(sys.argv[1]).resolve())
