"""Construct native llama-server launch plans independently of graph execution."""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from .contracts import ConfigError, require
from .models import Binding
from .transport import validate_endpoint


def expanded(path: str) -> str:
    return os.path.expanduser(os.path.expandvars(path))


def verify(binding: Binding) -> str:
    model = binding.model
    path = Path(expanded(model.path))
    require(path.is_file(), f"Missing model: {path}")
    with path.open("rb") as file:
        require(file.read(4) == b"GGUF", f"Invalid GGUF magic: {path}")
        file.seek(0)
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    require(not model.sha256 or digest == model.sha256, f"Checksum mismatch: {path}")
    return digest


def native_command(binding: Binding, check: bool = False) -> list[str]:
    target, model = binding.target, binding.model
    require(target.provider == "local_chat" and target.command, "Deployment has no native launcher")
    require(model.path, f"Missing model path for {model.name}")
    host, port = validate_endpoint(target.endpoint)
    args = target.args + model.args

    # Restrict native options to inference settings. Command arrays themselves
    # are trusted local configuration and never derived from model output.
    valued = {
        "--device",
        "-ngl",
        "-ctk",
        "-ctv",
        "-b",
        "-ub",
        "-t",
        "-tb",
        "-c",
        "--parallel",
        "--reasoning",
        "--reasoning-budget",
        "-n",
    }
    i = 0
    while i < len(args):
        flag = args[i]
        if flag == "--jinja":
            i += 1
        elif flag in valued and i + 1 < len(args) and not args[i + 1].startswith("-"):
            i += 2
        else:
            raise ConfigError(f"Unsupported or incomplete inference option: {flag}")
    command = [expanded(x) for x in target.command]
    path = Path(expanded(model.path))
    if check:
        require(shutil.which(command[0]), f"Executable missing: {command[0]}")
        require(path.is_file(), f"Missing model: {path}")
        with path.open("rb") as file:
            require(file.read(4) == b"GGUF", f"Expected GGUF file: {path}")
        if model.sha256:
            verify(binding)
    return [
        *command,
        "--host",
        host,
        "--port",
        str(port),
        "-m",
        str(path),
        "--alias",
        model.alias,
        *args,
    ]
