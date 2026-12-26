"""Read trusted local configuration and bind the graph to a deployment."""

from __future__ import annotations

import importlib.util
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .contracts import IDENTIFIER, ConfigError, Registry, integer, keys, require, table
from .engine import Engine, Limits
from .graph import Compiler, Node, Plan
from .models import Models
from .processors import builtins
from .routing import validate_selector


@dataclass(frozen=True)
class Application:
    entry: str
    engine: Engine

    @property
    def plan(self) -> Plan:
        return self.engine.plans[self.entry]


def read(path: Path) -> dict:
    try:
        with path.open("rb") as file:
            return tomllib.load(file)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc


def load_plugins(paths: list[Path], registry: Registry) -> None:
    # Only CLI-supplied, trusted source files. A profile cannot select Python files.
    for index, path in enumerate(paths):
        path = path.resolve()
        require(path.is_file() and path.suffix == ".py", f"Expected a Python plugin: {path}")
        spec = importlib.util.spec_from_file_location(f"_youai_plugin_{index}", path)
        if spec is None or spec.loader is None:
            raise ConfigError(f"Unable to load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
            require(getattr(module, "API_VERSION", None) == 1, f"{path}: requires API_VERSION = 1")
            module.register(registry)
        except Exception as exc:
            raise ConfigError(f"Plugin {path.name}: {exc}") from exc


def validate_tool_target(name: str, sub: Plan, plans: dict[str, Plan]) -> None:
    # A nested tool loop could recursively call itself. Static
    # subgraphs are acyclic, so a visited set suffices here.
    pending = [sub.name]
    visited = set()
    while pending:
        child = pending.pop()
        if child in visited:
            continue
        visited.add(child)
        for step in plans[child].nodes.values():
            require(
                step.use not in ("assistant.tools@1", "assistant.evidence@1"),
                f"{name}: nested tool loops forbidden",
            )
            if step.use in plans:
                pending.append(step.use)


def validate_catalog(node: Node, plans: dict[str, Plan]) -> None:
    for name, tool in node.settings["tools"].items():
        require(IDENTIFIER.fullmatch(name), f"Invalid tool name {name}")
        fields = {"pipeline", "description"}
        if node.use == "assistant.evidence@1":
            fields.update({"terms", "enabled", "original_input"})
            table(tool, name)
            require(type(tool.get("enabled", True)) is bool, f"{name}: expected enabled flag")
            require(
                type(tool.get("original_input", False)) is bool,
                f"{name}: expected original_input flag",
            )
            terms = tool.get("terms", [])
            require(
                isinstance(terms, list) and all(isinstance(t, str) and t.strip() for t in terms),
                f"{name}: invalid terms",
            )
        keys(tool, fields, name)
        description = tool.get("description")
        require(
            isinstance(description, str) and description.strip(),
            f"{name}: missing description",
        )
        target = tool.get("pipeline")
        require(isinstance(target, str) and target in plans, f"{name}: unknown tool pipeline")
        sub = plans[target]
        require(
            sub.inputs == {"text": "text"}
            and (
                sub.outputs == {"text": "text"}
                or (
                    node.use == "assistant.evidence@1"
                    and sub.outputs == {"text": "text", "artifacts": "list"}
                )
            ),
            f"{name}: tools require text -> text",
        )
        validate_tool_target(name, sub, plans)


def validate_builtins(plans: dict[str, Plan], entry: str, models: Models) -> None:
    for plan in plans.values():
        for node in plan.nodes.values():
            options = node.settings
            if node.use == "localviz.brief@2":
                models.resolve(options["author"])
                if not options["library"]:
                    options["library"] = models.briefs
                require(node.resource is None, "Brief authors lease the deployment resource")
            if node.use == "localviz.design@2":
                require(node.resource is None, "Designers lease the deployment resource")
                integer(options["wait"], 1, node.timeout, node.name + ".wait")
                role = options["designer"]
                require(not role or IDENTIFIER.fullmatch(role), "Invalid designer role")
            if node.use == "model.select@1":
                validate_selector(options, models)
            if node.use in ("model.chat@1", "assistant.evidence@1") and "role" in node.inputs:
                parent = plan.nodes.get(node.inputs["role"].split(".")[0])
                require(
                    parent and parent.use == "model.select@1" and not parent.conditional,
                    f"{node.name}: dynamic role requires an unconditional model.select@1",
                )
            if node.use in ("model.chat@1", "assistant.tools@1"):
                models.resolve(options["role"])
                require(node.resource is None, f"{node.name}: model leases come from deployment")
                if options.get("stream"):
                    require(
                        plan.name == entry and plan.results == {"text": node.name + ".text"},
                        "Stream only the final text output of the entry pipeline",
                    )
            if node.use == "text.contains@1":
                terms = options["terms"]
                require(
                    terms and all(isinstance(t, str) and t.strip() for t in terms),
                    f"{node.name}: invalid terms",
                )
            if node.use == "chat.prompt@1":
                integer(options["history_pairs"], 0, 100, node.name + ".history_pairs")
            if node.use == "assistant.evidence@1":
                require(node.resource is None, "Evidence nodes acquire resources per call")
                integer(options["max_query"], 1, 16384, node.name + ".max_query")
                integer(options["timeout"], 1, node.timeout - 1, node.name + ".timeout")
            elif node.use == "assistant.tools@1":
                integer(options["rounds"], 1, 4, node.name + ".rounds")
                require(options["tools"], f"{node.name}: empty tool catalog")
            else:
                continue
            validate_catalog(node, plans)


def build(profile: dict, models: Models, registry: Registry | None = None) -> Application:
    keys(profile, {"schema", "entry", "limits", "pipelines", "role_defaults"}, "profile")
    models = models.with_defaults(table(profile.get("role_defaults", {}), "role_defaults"))
    require(
        type(profile.get("schema")) is int and profile["schema"] == 1, "Unsupported profile schema"
    )
    raw = table(profile.get("limits", {}), "limits")
    allowed = {"model_calls": 64, "tool_calls": 32, "depth": 16, "steps": 1024, "deadline": 3600}
    keys(raw, set(allowed), "limits")
    for key, value in raw.items():
        integer(value, 0 if key in ("model_calls", "tool_calls") else 1, allowed[key], key)
    limits = Limits(**raw)

    registry = registry or builtins()
    compiler = Compiler(registry, set(models.resources))
    plans = compiler.compile(profile.get("pipelines"))
    entry = profile.get("entry")
    require(isinstance(entry, str) and entry in plans, "Unknown entry pipeline")
    validate_builtins(plans, entry, models)
    return Application(entry, Engine(registry, plans, models, limits))
