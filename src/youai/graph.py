"""Compile declarative pipelines to validated, reusable execution plans."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from .contracts import (
    IDENTIFIER,
    OPERATION,
    ConfigError,
    Ports,
    Processor,
    Registry,
    RunError,
    Values,
    check_values,
    integer,
    keys,
    ports,
    require,
    table,
)


@dataclass(frozen=True)
class Node:
    name: str
    use: str
    inputs: dict[str, str]
    settings: Values
    needs: frozenset[str]
    when: str | None
    optional_failure: bool
    retries: int
    timeout: int
    resource: str | None

    @property
    def conditional(self) -> bool:
        return bool(self.when or self.optional_failure)


@dataclass(frozen=True)
class Plan:
    name: str
    inputs: Ports
    outputs: Ports
    results: dict[str, str]
    nodes: dict[str, Node]
    order: tuple[str, ...]


class Compiler:
    def __init__(self, registry: Registry, resources: set[str]) -> None:
        self.registry = registry
        self.resources = resources
        self.plans: dict[str, Plan] = {}

    def compile(self, raw: dict) -> dict[str, Plan]:
        table(raw, "pipelines")
        dependencies = {}
        for name, definition in raw.items():
            require(OPERATION.fullmatch(name), f"Invalid pipeline ID: {name}")
            require(name not in self.registry.processors, f"Pipeline shadows processor: {name}")
            keys(definition, {"inputs", "outputs", "nodes"}, name)
            nodes = table(definition.get("nodes"), f"{name}.nodes")
            require(1 <= len(nodes) <= 128, f"{name}: expected 1..128 nodes")
            deps = set()
            for node_id, node in nodes.items():
                use = table(node, node_id).get("use")
                require(isinstance(use, str), f"{node_id}: missing use")
                if use in raw:
                    deps.add(use)
            dependencies[name] = deps
        for name in self._order(dependencies, "pipelines"):
            self.plans[name] = self._plan(name, raw[name])
        return self.plans

    @staticmethod
    def _order(deps: dict, where: str) -> tuple[str, ...]:
        try:
            return tuple(TopologicalSorter(deps).static_order())
        except CycleError as exc:
            raise ConfigError(f"{where}: cycle detected {exc.args[1]}") from exc

    def _plan(self, name: str, definition: dict) -> Plan:
        inputs = ports(definition.get("inputs", {}), f"{name}.inputs")
        source = definition["nodes"]
        operations: dict[str, Processor | Plan] = {}
        for label, item in source.items():
            require(label != "input" and IDENTIFIER.fullmatch(label), f"Invalid node ID: {label}")
            op = self.plans.get(item["use"]) or self.registry.processors.get(item["use"])
            if op is None:
                raise ConfigError(f"{name}.{label}: unknown operation {item['use']}")
            operations[label] = op

        def resolve(ref: str, optional: bool = False) -> str:
            require(isinstance(ref, str) and ref.count(".") == 1, f"{name}: bad reference {ref!r}")
            parent, port = ref.split(".")
            if parent == "input":
                schema = inputs
            else:
                require(parent in operations, f"{name}: unknown source {parent}")
                producer = source[parent]
                can_skip = "when" in producer or producer.get("on_error") == "continue"
                require(
                    optional or not can_skip, f"{name}: {ref} may be absent, use an optional input"
                )
                schema = operations[parent].outputs
            require(port in schema, f"{name}: unknown port {ref}")
            return schema[port]

        nodes = {}
        for label, item in source.items():
            nodes[label] = self._node(name, label, item, operations[label], set(source), resolve)

        order = self._order({key: node.needs for key, node in nodes.items()}, name)
        results = table(definition.get("outputs"), name + ".outputs")
        require(results, f"{name}: no outputs declared")
        outputs = ports({key: resolve(ref) for key, ref in results.items()}, name)
        return Plan(name, inputs, outputs, results, nodes, order)

    def _node(
        self,
        name: str,
        label: str,
        item: dict,
        op: Processor | Plan,
        labels: set[str],
        resolve: Callable[..., str],
    ) -> Node:
        where = f"{name}.{label}"
        keys(
            item,
            {
                "use",
                "in",
                "with",
                "when",
                "after",
                "timeout",
                "retries",
                "on_error",
                "resource",
            },
            where,
        )
        optional = op.optional if isinstance(op, Processor) else {}
        bindings = table(item.get("in", {}), where + ".in")
        keys(bindings, set(op.inputs) | set(optional), where + ".in")
        missing = op.inputs.keys() - bindings.keys()
        require(not missing, f"{where}: missing inputs {sorted(missing)}")
        for port, ref in bindings.items():
            actual = resolve(ref, port in optional)
            expected = (op.inputs | optional)[port]
            require(
                actual == expected,
                f"{where}.{port}: expected {expected}, got {actual} from {ref}",
            )

        refs = list(bindings.values())
        guard = item.get("when")
        if guard is not None:
            require(resolve(guard) == "bool", f"{where}: when needs a bool port")
            refs.append(guard)
        after = item.get("after", [])
        require(
            isinstance(after, list) and all(isinstance(x, str) and x in labels for x in after),
            f"{where}: bad after dependency",
        )
        deps = frozenset(after) | {
            ref.split(".")[0] for ref in refs if not ref.startswith("input.")
        }
        policy = item.get("on_error", "stop")
        require(policy in ("continue", "stop"), f"{where}: invalid on_error")
        retries = integer(item.get("retries", 0), 0, 3, where + ".retries")
        require(
            not retries or (isinstance(op, Processor) and op.retry_safe),
            f"{where}: retry requires retry_safe processor",
        )
        timeout = integer(item.get("timeout", 120), 1, 3600, where + ".timeout")
        resource = item.get("resource")
        require(
            resource is None
            or (
                isinstance(resource, str)
                and resource in self.resources
                and isinstance(op, Processor)
            ),
            f"{where}: invalid resource",
        )
        settings = table(item.get("with", {}), where + ".with")
        if isinstance(op, Processor):
            settings = op.defaults | settings
            try:
                check_values(settings, op.settings, where + ".with")
            except RunError as exc:
                raise ConfigError(str(exc)) from exc
        else:
            require(not settings, f"{where}: pass pipeline parameters through inputs")
        return Node(
            label,
            item["use"],
            bindings,
            settings,
            frozenset(deps),
            guard,
            policy == "continue",
            retries,
            timeout,
            resource,
        )
