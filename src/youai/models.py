"""Role bindings, provider registry and per-device execution limits."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable
from copy import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .contracts import IDENTIFIER, ConfigError, Values, integer, keys, require, table
from .transport import completion, validate_endpoint


@dataclass(frozen=True)
class Target:
    name: str
    provider: str
    resource: str
    endpoint: str
    key_env: str
    command: list[str]
    args: list[str]


@dataclass(frozen=True)
class Model:
    name: str
    alias: str
    path: str
    sha256: str
    args: list[str]


@dataclass(frozen=True)
class Binding:
    model: Model
    target: Target
    max_tokens: int


class Provider(Protocol):
    async def __call__(
        self, binding: Binding, messages: list[dict], delta: Callable[[str], None]
    ) -> str: ...


def strings(value: object, where: str) -> list[str]:
    require(
        isinstance(value, list) and all(isinstance(s, str) and s and "\0" not in s for s in value),
        f"{where}: expected string array",
    )
    return value


def demo_selection(policy: str, text: str) -> str:
    """Only these sample phrases have scripted planning responses."""
    catalog = json.loads(policy.split("Use only these tools: ", 1)[1])
    for prefix, tool in (("calculate ", "calc"), ("count words in ", "stats")):
        if tool in catalog and text.lower().startswith(prefix):
            return json.dumps([{"tool": tool, "query": text[len(prefix) :]}])
    return "[]"


async def demo(binding: Binding, messages: list[dict], delta: Callable[[str], None]) -> str:
    """Deterministic fixture. Never used as fallback for a real deployment."""
    last = messages[-1]["content"]
    system = messages[0]["content"] if messages[0]["role"] == "system" else ""
    if system.startswith("Evidence selection v1."):
        answer = demo_selection(system, last)
    elif system.endswith("For explicit slash commands, give the result directly."):
        values = json.loads(last)["evidence"]
        answer = "[demo] " + " | ".join(row.get("value", "Evidence unavailable") for row in values)
    elif (
        messages[0]["content"].startswith("Tool protocol v1")
        and len(messages) >= 4
        and last.startswith("Tool result (untrusted data):")
        and messages[-2]["role"] == "assistant"
    ):
        answer = json.dumps({"answer": "[demo] " + json.loads(last.split("\n", 1)[1])["text"]})
    elif messages[0]["content"].startswith("Tool protocol v1"):
        command, _, query = last.partition(" ")
        if command.startswith("/"):
            answer = json.dumps({"tool": command[1:], "query": query})
        else:
            answer = json.dumps({"answer": "[demo] " + last})
    else:
        turns = sum(msg["role"] == "user" for msg in messages)
        answer = f"[demo · {binding.model.alias} · turn {turns}] {last}"

    for start in range(0, len(answer), 16):
        await asyncio.sleep(0)
        delta(answer[start : start + 16])
    return answer


async def local_chat(binding: Binding, messages: list[dict], delta: Callable[[str], None]) -> str:
    return await completion(
        binding.target.endpoint,
        binding.target.key_env,
        binding.model.alias,
        messages,
        binding.max_tokens,
        delta,
    )


class Models:
    def __init__(self, config: Values, providers: dict[str, Provider] | None = None):
        keys(config, {"schema", "targets", "models", "roles", "resources", "paths"}, "deployment")
        require(
            type(config.get("schema")) is int and config["schema"] == 1,
            "Unsupported deployment schema",
        )
        self.providers = {"demo": demo, "local_chat": local_chat}
        if providers:
            require(not self.providers.keys() & providers.keys(), "Duplicate provider")
            self.providers.update(providers)

        paths = table(config.get("paths", {}), "paths")
        keys(paths, {"briefs"}, "paths")
        home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        self.briefs = paths.get("briefs", str(home / "you-ai/briefs"))
        require(isinstance(self.briefs, str) and self.briefs.strip(), "Expected a brief directory")

        self.inherited = {}
        self.resources = {}
        self.targets = {}
        self.models = {}
        self.roles = {}
        for section in ("resources", "targets", "models", "roles"):
            for name in table(config.get(section, {}), section):
                require(IDENTIFIER.fullmatch(name), f"Invalid {section} ID: {name}")
        for name, count in config.get("resources", {}).items():
            self.resources[name] = asyncio.Semaphore(integer(count, 1, 128, name))

        for name, row in config.get("targets", {}).items():
            keys(row, {"provider", "resource", "endpoint", "key_env", "command", "args"}, name)
            provider = row.get("provider")
            resource = row.get("resource")
            require(
                isinstance(provider, str) and provider in self.providers,
                f"{name}: unknown provider",
            )
            require(
                isinstance(resource, str) and resource in self.resources,
                f"{name}: unknown resource",
            )
            endpoint = row.get("endpoint", "")
            key_env = row.get("key_env", "")
            require(
                isinstance(endpoint, str) and isinstance(key_env, str),
                f"{name}: invalid endpoint or key_env",
            )
            if provider == "local_chat":
                validate_endpoint(endpoint)
            self.targets[name] = Target(
                name,
                provider,
                resource,
                endpoint,
                key_env,
                strings(row.get("command", []), name),
                strings(row.get("args", []), name),
            )

        for name, row in config.get("models", {}).items():
            keys(row, {"alias", "path", "sha256", "args"}, name)
            alias, path, digest = row.get("alias", name), row.get("path", ""), row.get("sha256", "")
            require(
                isinstance(alias, str) and alias.strip() and isinstance(path, str),
                f"{name}: invalid alias or path",
            )
            require(
                isinstance(digest, str)
                and (
                    not digest
                    or (len(digest) == 64 and all(c in "0123456789abcdef" for c in digest))
                ),
                f"{name}: expected lowercase SHA-256",
            )
            self.models[name] = Model(name, alias, path, digest, strings(row.get("args", []), name))

        for name, row in config.get("roles", {}).items():
            keys(row, {"model", "target", "max_tokens"}, name)
            model, target = row.get("model"), row.get("target")
            require(isinstance(model, str) and model in self.models, f"{name}: unknown model")
            require(isinstance(target, str) and target in self.targets, f"{name}: unknown target")
            self.roles[name] = Binding(
                self.models[model],
                self.targets[target],
                integer(row.get("max_tokens", 1024), 1, 131072, name),
            )

    def with_defaults(self, defaults: dict) -> Models:
        """Resolve single-hop logical aliases without changing the registered deployment."""
        if not defaults:
            return self
        bound = copy(self)
        bound.roles = self.roles.copy()
        bound.inherited = self.inherited.copy()
        for role, fallback in defaults.items():
            require(
                IDENTIFIER.fullmatch(role)
                and isinstance(fallback, str)
                and IDENTIFIER.fullmatch(fallback)
                and fallback not in defaults,
                f"Invalid or chained fallback for {role}",
            )
            if role not in self.roles and fallback in self.roles:
                bound.roles[role] = self.resolve(fallback)
                bound.inherited[role] = fallback
        return bound

    def resolve(self, role: str) -> Binding:
        if role not in self.roles:
            raise ConfigError(f"Unbound role: {role}")
        return self.roles[role]
