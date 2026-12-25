"""Private, per-deployment GGUF registrations with explicit launch templates."""

import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path

from .contracts import IDENTIFIER, ConfigError, keys, require
from .launch import native_command, verify
from .models import Model, Models


def directory(deployment: Path) -> Path:
    return deployment.with_name(deployment.name + ".models")


def registration(models: Models, name: str, record: dict):
    keys(record, {"path", "like", "sha256"}, name)
    require(
        IDENTIFIER.fullmatch(name) and name not in models.roles and name not in models.models,
        f"Choose a unique model identifier: {name}",
    )
    require(isinstance(record.get("like"), str), "Missing template role")
    base = models.resolve(record["like"])
    require(
        base.target.command and base.target.provider == "local_chat", "Use a native model template"
    )
    path = record.get("path")
    require(isinstance(path, str) and Path(path).is_absolute(), "Expected absolute GGUF path")
    digest = record.get("sha256", "")
    require(
        isinstance(digest, str)
        and (not digest or (len(digest) == 64 and all(c in "0123456789abcdef" for c in digest))),
        "Invalid SHA-256 digest",
    )
    return replace(base, model=Model(name, name, path, digest, base.model.args))


def load_registered(models: Models, deployment: Path) -> None:
    for file in sorted(directory(deployment).glob("*.json")):
        try:
            record = json.loads(file.read_text())
        except (ValueError, OSError) as exc:
            raise ConfigError(f"Cannot read model registration {file}") from exc
        require(isinstance(record, dict) and record.get("sha256"), f"Missing checksum in {file}")
        binding = registration(models, file.stem, record)
        models.roles[file.stem] = binding
        models.models[file.stem] = binding.model


def add_model(models: Models, deployment: Path, name: str, file: Path, like: str, digest: str):
    record = {"path": str(file.expanduser().resolve()), "like": like, "sha256": digest.lower()}
    binding = registration(models, name, record)
    native_command(binding)
    record["sha256"] = verify(binding)
    root = directory(deployment)
    root.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as tmp:
        try:
            json.dump(record, tmp, indent=2)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.link(tmp.name, root / (name + ".json"))
        except FileExistsError as exc:
            raise ConfigError(f"Model {name} already registered") from exc
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return record["sha256"]
