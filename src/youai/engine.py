"""Acyclic value graphs with turn-scoped budgets and cancellable execution."""

from __future__ import annotations

import asyncio
import copy
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from .contracts import Context, Emit, LimitError, Registry, RunError, Values, check_values
from .graph import Node, Plan
from .models import Models
from .transport import advertises_model


@dataclass(frozen=True)
class Limits:
    deadline: int = 180
    model_calls: int = 5
    tool_calls: int = 3
    steps: int = 128
    depth: int = 8


@dataclass
class Turn:
    limits: Limits
    emit: Emit
    speaker: str | None = None
    start: float = field(default_factory=time.monotonic)
    counts: dict[str, int] = field(default_factory=dict)
    sequence: int = 0
    reserved_answers: int = 0

    def remaining(self, key: str) -> int:
        if key not in {"model_calls", "tool_calls", "steps"}:
            raise RunError(f"Unknown budget: {key}")
        reserve = self.reserved_answers if key == "model_calls" else 0
        return getattr(self.limits, key) - self.counts.get(key, 0) - reserve

    def charge(self, key: str) -> None:
        count = self.counts.get(key, 0) + 1
        if self.remaining(key) <= 0:
            if key == "model_calls" and self.reserved_answers:
                raise RunError("Last model call reserved for final answer")
            raise LimitError(f"Turn budget exhausted: {key}")
        self.counts[key] = count

    def event(self, path: str, kind: str, **fields) -> None:
        self.sequence += 1
        self.emit(
            {
                "seq": self.sequence,
                "ms": round(1000 * (time.monotonic() - self.start), 2),
                "node": path,
                "event": kind,
                **fields,
            }
        )


class NodeContext(Context):
    def __init__(self, engine: Engine, turn: Turn, path: str, depth: int, leased: bool):
        self.engine = engine
        self.turn = turn
        self.path = path
        self.depth = depth
        self.leased = leased

    def event(self, kind: str, **fields) -> None:
        self.turn.event(self.path, kind, **fields)

    @property
    def speaker(self) -> str | None:
        return self.turn.speaker

    def remaining(self, key: str) -> int:
        return self.turn.remaining(key)

    @contextmanager
    def reserve_answer(self):
        if self.remaining("model_calls") < 1:
            raise LimitError("No model call available for the final answer")
        self.turn.reserved_answers += 1
        try:
            yield
        finally:
            self.turn.reserved_answers -= 1

    async def available(self, role: str) -> bool:
        binding = self.engine.models.roles.get(role)
        if binding is None:
            return False
        target = binding.target
        probe = getattr(self.engine.models.providers[target.provider], "available", None)
        if probe is not None:
            return await probe(binding)
        if target.provider == "local_chat":
            return await advertises_model(target.endpoint, target.key_env, binding.model.alias)
        return True

    async def chat(self, role: str, messages: list[dict], *, stream: bool = False) -> str:
        if self.leased:
            raise RunError("Cannot request a model from a resource-bound node")
        if not messages:
            raise RunError("No messages for model")
        check_values({"messages": messages}, {"messages": "messages"}, self.path)
        self.turn.charge("model_calls")
        models = self.engine.models
        binding = models.resolve(role)
        target = binding.target
        self.event(
            "model.queued",
            role=role,
            model=binding.model.name,
            target=target.name,
            provider=target.provider,
        )

        def delta(text: str) -> None:
            if stream:
                self.event("text.delta", text=text)

        async with models.resources[target.resource]:
            self.event("model.started", role=role)
            result = await models.providers[target.provider](binding, messages, delta)
        check_values({"text": result}, {"text": "text"}, self.path)
        self.event("model.done", role=role)
        return result

    async def call(self, operation: str, inputs: Values) -> Values:
        if self.leased:
            raise RunError("Cannot nest calls from a resource-bound node")
        if operation not in self.engine.plans:
            raise RunError("Unknown subpipeline")
        self.turn.charge("tool_calls")
        return await self.engine._execute(
            self.engine.plans[operation],
            inputs,
            self.turn,
            f"{self.path}/{operation}",
            self.depth + 1,
        )


class Engine:
    def __init__(self, registry: Registry, plans: dict[str, Plan], models: Models, limits: Limits):
        self.registry = registry
        self.plans = plans
        self.models = models
        self.limits = limits

    async def run(
        self, pipeline: str, inputs: Values, emit: Emit | None = None, *, speaker: str | None = None
    ) -> Values:
        if pipeline not in self.plans:
            raise RunError(f"Unknown pipeline: {pipeline}")
        if speaker is not None:
            if not isinstance(speaker, str) or not any(
                node.use == "model.select@1" for node in self.plans[pipeline].nodes.values()
            ):
                raise RunError("This pipeline requires a configured speaker selector for overrides")
        turn = Turn(self.limits, emit or (lambda event: None), speaker)
        turn.event(pipeline, "turn.started")
        try:
            async with asyncio.timeout(self.limits.deadline):
                result = await self._execute(
                    self.plans[pipeline], copy.deepcopy(inputs), turn, pipeline, 1
                )
        except TimeoutError as exc:
            turn.event(pipeline, "turn.timeout")
            raise LimitError("Turn deadline exceeded") from exc
        except asyncio.CancelledError:
            turn.event(pipeline, "turn.cancelled")
            raise
        except Exception:
            turn.event(pipeline, "turn.failed")
            raise
        turn.event(pipeline, "turn.done", counts=turn.counts.copy())
        return result

    async def _execute(
        self, plan: Plan, inputs: Values, turn: Turn, path: str, depth: int
    ) -> Values:
        if depth > self.limits.depth:
            raise LimitError("Maximum nesting depth exceeded")
        check_values(inputs, plan.inputs, path)
        values = {f"input.{k}": v for k, v in inputs.items()}
        tasks: dict[str, asyncio.Task] = {}

        async def execute(node: Node) -> None:
            for dep in sorted(node.needs):
                await tasks[dep]
            location = path + "/" + node.name
            if node.when and not values[node.when]:
                turn.event(location, "node.skipped", guard=node.when)
                return
            data = {
                port: copy.deepcopy(values[ref])
                for port, ref in node.inputs.items()
                if ref in values
            }
            ctx = NodeContext(self, turn, location, depth, node.resource is not None)
            for attempt in range(node.retries + 1):
                turn.charge("steps")
                ctx.event("node.started", use=node.use, attempt=attempt + 1)
                try:
                    async with asyncio.timeout(node.timeout):
                        output = await self._invoke(node, ctx, copy.deepcopy(data))
                except (LimitError, asyncio.CancelledError):
                    raise
                except Exception as exc:
                    cause = "timeout" if isinstance(exc, TimeoutError) else type(exc).__name__
                    if attempt < node.retries:
                        ctx.event("node.retry", reason=cause)
                        await asyncio.sleep(0.1 * (2**attempt))
                        continue
                    ctx.event("node.failed", reason=cause, optional=node.optional_failure)
                    if node.optional_failure:
                        return
                    detail = str(exc) if isinstance(exc, RunError) else cause
                    raise RunError(f"{location}: {detail}") from exc
                values.update({f"{node.name}.{k}": v for k, v in output.items()})
                ctx.event("node.done")
                break

        # A dependency waits for the producer's final ports. Event callbacks
        # can receive progress or text immediately, without unblocking edges.
        try:
            for label in plan.order:
                tasks[label] = asyncio.create_task(
                    execute(plan.nodes[label]), name=f"{path}/{label}"
                )
            await asyncio.gather(*tasks.values())
        finally:
            for task in tasks.values():
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks.values(), return_exceptions=True)

        result = {key: values[ref] for key, ref in plan.results.items()}
        check_values(result, plan.outputs, path)
        return result

    async def _invoke(self, node: Node, ctx: NodeContext, data: Values) -> Values:
        if node.use in self.plans:
            return await self._execute(
                self.plans[node.use], data, ctx.turn, ctx.path, ctx.depth + 1
            )

        op = self.registry.processors[node.use]
        check_values(data, op.inputs, ctx.path, op.optional)
        settings = copy.deepcopy(node.settings)
        if node.resource:
            async with self.models.resources[node.resource]:
                result = await op.run(ctx, data, settings)
        else:
            result = await op.run(ctx, data, settings)
        check_values(result, op.outputs, ctx.path)
        return result
