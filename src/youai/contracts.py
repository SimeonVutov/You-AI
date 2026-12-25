"""Public plugin API and runtime type checks for the v1 graph format."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any, Protocol

Values = dict[str, Any]
Ports = dict[str, str]
Emit = Callable[[dict[str, Any]], None]
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
OPERATION = re.compile(r"[a-z][a-z0-9_.-]*@[1-9][0-9]*")
MAX_BYTES = 2 * 1024 * 1024


def unique_fields(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate decision key")
    return result


class ConfigError(ValueError):
    """Invalid graph or deployment. Always fix before execution."""


class RunError(Exception):
    """An operation failed during a turn."""


class LimitError(RunError):
    """A shared turn budget is exhausted. Never retry this error."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise ConfigError(message)


def table(value: Any, where: str) -> dict:
    require(isinstance(value, dict), f"{where} must be a table")
    return value


def keys(value: dict, allowed: set[str], where: str) -> None:
    table(value, where)
    extras = set(value) - allowed
    require(not extras, f"{where}: unknown fields {sorted(extras)}")


def integer(value: Any, low: int, high: int, where: str) -> int:
    require(type(value) is int and low <= value <= high, f"{where}: expected integer {low}..{high}")
    return value


def value_matches(value: Any, kind: str) -> bool:
    if kind == "text":
        return isinstance(value, str)
    if kind == "bool":
        return type(value) is bool
    if kind == "number":
        return type(value) is int or (type(value) is float and math.isfinite(value))
    if kind == "object":
        return isinstance(value, dict)
    if kind == "list":
        return isinstance(value, list)
    if kind == "messages":
        return isinstance(value, list) and all(
            isinstance(item, dict)
            and set(item) == {"role", "content"}
            and item["role"] in ("system", "user", "assistant")
            and isinstance(item["content"], str)
            for item in value
        )
    return False


def ports(value: Ports, where: str) -> Ports:
    for name, kind in table(value, where).items():
        require(IDENTIFIER.fullmatch(name), f"{where}: invalid port {name}")
        require(
            kind in ("text", "bool", "number", "object", "list", "messages"),
            f"{where}: unknown type {kind}",
        )
    return value


def check_values(data: Values, spec: Ports, where: str, optional: Ports | None = None) -> None:
    if not isinstance(data, dict):
        raise RunError(f"{where}: expected named values")
    available = spec | (optional or {})
    missing = set(spec) - data.keys()
    extra = set(data) - available.keys()
    if missing or extra:
        raise RunError(f"{where}: missing {sorted(missing)}, unexpected {sorted(extra)}")
    for name, value in data.items():
        if not value_matches(value, available[name]):
            raise RunError(f"{where}.{name}: expected {available[name]}")
    try:
        size = len(json.dumps(data, allow_nan=False, ensure_ascii=False).encode())
    except (ValueError, TypeError, RecursionError) as exc:
        raise RunError(f"{where}: requires JSON-compatible values") from exc
    if size > MAX_BYTES:
        raise LimitError(f"{where}: value size limit exceeded")


class Context(Protocol):
    @property
    def speaker(self) -> str | None: ...
    async def available(self, role: str) -> bool: ...
    def remaining(self, key: str) -> int: ...
    def reserve_answer(self) -> "AbstractContextManager[None]": ...
    async def chat(self, role: str, messages: list[dict], *, stream: bool = False) -> str: ...
    async def call(self, operation: str, inputs: Values) -> Values: ...
    def event(self, kind: str, **fields: Any) -> None: ...


Handler = Callable[[Context, Values, Values], Awaitable[Values]]


@dataclass(frozen=True)
class Processor:
    inputs: Ports
    outputs: Ports
    run: Handler
    optional: Ports = field(default_factory=dict)
    settings: Ports = field(default_factory=dict)
    defaults: Values = field(default_factory=dict)
    retry_safe: bool = False


class Registry:
    def __init__(self) -> None:
        self.processors: dict[str, Processor] = {}

    def add(self, name: str, processor: Processor) -> None:
        require(OPERATION.fullmatch(name), f"Invalid versioned operation: {name}")
        require(name not in self.processors, f"Duplicate operation: {name}")
        for spec in (processor.inputs, processor.outputs, processor.optional, processor.settings):
            ports(spec, name)
        require(
            not processor.inputs.keys() & processor.optional.keys(), f"{name}: overlapping inputs"
        )
        require(set(processor.defaults) <= processor.settings.keys(), f"{name}: unknown defaults")
        self.processors[name] = processor
