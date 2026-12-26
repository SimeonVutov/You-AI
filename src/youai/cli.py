"""Terminal entry points for inspection, local chat and graph execution."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shlex
import shutil
import sys
import tomllib
from pathlib import Path

from . import __version__
from .artifacts import Store
from .catalog import add_model, load_registered
from .config import Application, build, load_plugins, read
from .contracts import ConfigError, RunError, require, table
from .gateway import serve
from .launch import expanded, native_command, verify
from .models import Models
from .processors import builtins
from .worker import Worker

ROOT = Path(__file__).resolve().parents[2]


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        prog="you-ai", description="Run local, configurable processor pipelines."
    )
    cli.add_argument("--version", action="version", version=__version__)
    cli.add_argument("--profile", default="general", help="Bundled profile name or TOML path")
    cli.add_argument(
        "--deployment",
        "--implementation",
        default="demo",
        help="demo (default), linux, cuda, s24 or TOML path",
    )
    cli.add_argument(
        "--plugin",
        action="append",
        default=[],
        type=Path,
        help="Execute trusted plugin file. Repeatable.",
    )
    cli.add_argument(
        "--bind",
        action="append",
        default=[],
        metavar="ROLE=ROLE",
        help="Temporarily use another declared role's binding",
    )
    commands = cli.add_subparsers(dest="action", required=True)
    for name, description in (
        ("validate", "Check the graph without inference"),
        ("graph", "Print the entry graph as Mermaid"),
        ("processors", "List operation contracts"),
        ("models", "Show configured role bindings"),
        ("doctor", "Inspect configuration, launchers and local model files"),
    ):
        commands.add_parser(name, help=description)
    for name, description in (
        ("plan", "Preview the native server command"),
        ("serve", "Replace this process with the native model server and WebUI"),
        ("verify", "Check model file and print its SHA-256"),
    ):
        command = commands.add_parser(name, help=description)
        command.add_argument("--role", default="assistant")
    web = commands.add_parser("webui", help="Run the managed native WebUI with model controls")
    web.add_argument("--port", type=int, default=8079)
    add = commands.add_parser("model-add", help="Register an existing GGUF in place")
    add.add_argument("name")
    add.add_argument("file", type=Path)
    add.add_argument(
        "--like", default="assistant", help="Copy launch settings from a deployment role"
    )
    add.add_argument("--sha256", default="", help="Expected file checksum")
    run = commands.add_parser("run", help="Run one turn")
    inputs = run.add_mutually_exclusive_group(required=True)
    inputs.add_argument("message", nargs="?", help="Message text")
    inputs.add_argument("--input", help="JSON object of entry ports, or - for stdin")
    run.add_argument(
        "--events", action="store_true", help="Write JSON Lines events and final output to stdout"
    )
    run.add_argument("--trace", action="store_true", help="Write execution metadata to stderr")
    chat = commands.add_parser("chat", help="Interactive chat with in-memory history")
    chat.add_argument("--trace", action="store_true")
    for command in (run, chat):
        command.add_argument(
            "--artifact-dir", type=Path, help="Export offline interactive HTML here"
        )
        command.add_argument(
            "--managed", action="store_true", help="Launch and switch native workers automatically"
        )
        command.add_argument(
            "--speaker", help="Select a configured speaker instead of auto routing"
        )
    return cli


def locate(value: str, group: str) -> Path:
    return (
        Path(value).expanduser()
        if value.endswith(".toml")
        else ROOT / "config" / group / (value + ".toml")
    )


def graph(app: Application) -> str:
    plan = app.plan
    names = {name: f"n{i}" for i, name in enumerate(plan.order)}
    names["input"] = "source"
    lines = ["flowchart TD", '  source["Input"]', '  sink["Output"]']
    for label in plan.order:
        node = plan.nodes[label]
        dest = names[label]
        lines.append(f'  {dest}["{label} · {node.use}"]')
        for port, ref in node.inputs.items():
            parent, output = ref.split(".")
            lines.append(f'  {names[parent]} -->|"{output} to {port}"| {dest}')
        if node.when:
            parent, output = node.when.split(".")
            lines.append(f'  {names[parent]} -.->|"when {output}"| {dest}')
        bound = {ref.split(".")[0] for ref in node.inputs.values()}
        if node.when:
            bound.add(node.when.split(".")[0])
        for dep in sorted(node.needs - bound):
            lines.append(f"  {names[dep]} -.->|after| {dest}")
    for key, ref in plan.results.items():
        parent, port = ref.split(".")
        lines.append(f'  {names[parent]} -->|"{port} to {key}"| sink')
    return "\n".join(lines)


def inspect_models(models: Models, doctor: bool = False) -> int:
    missing = False
    for role, binding in models.roles.items():
        model, target = binding.model, binding.target
        print(
            f"{role:<16} {model.alias:<24} {target.provider} {target.endpoint} [{target.resource}]"
        )
        if doctor and target.command:
            for label, ok, value in (
                ("executable", shutil.which(expanded(target.command[0])), target.command[0]),
                ("model", Path(expanded(model.path)).is_file(), model.path),
            ):
                print(f"  {label} {'found' if ok else 'MISSING'}: {value}")
                missing |= not bool(ok)
        if doctor and target.key_env and not os.getenv(target.key_env):
            print("  MISSING environment variable:", target.key_env)
            missing = True
    if doctor:
        print("Static checks only. Server availability and hardware offload are unverified.")
    return 3 if missing else 0


def terminal_text(text: str) -> str:
    """Never pass terminal escape controls from a model to the user's shell."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", text)


def inputs_for(app: Application, message: str, history: list[dict]) -> dict:
    inputs = {"text": message}
    if "history" in app.plan.inputs:
        inputs["history"] = history
    return inputs


async def run_turn(
    app: Application, args: argparse.Namespace, data: dict, speaker: str | None = None
) -> dict:
    events = getattr(args, "events", False)
    streamed = False

    def emit(event: dict) -> None:
        nonlocal streamed
        if events:
            print(json.dumps(event, ensure_ascii=False), flush=True)
        if event["event"] == "artifact.ready":
            item = event["artifact"]
            event = {**event, "artifact": item["type"]}
            if args.artifact_dir:
                try:
                    path = Store(args.artifact_dir).save(item, html=True)
                    print(terminal_text(str(path)), file=sys.stderr)
                except (OSError, RunError) as exc:
                    print(terminal_text(f"Cannot save visual: {exc}"), file=sys.stderr)
            elif not events:
                print(
                    terminal_text(
                        f"Visual: {item['spec']['title']} · use --artifact-dir to export"
                    ),
                    file=sys.stderr,
                )
        if event["event"] == "text.delta" and not events:
            streamed = True
            print(terminal_text(event["text"]), end="", flush=True)
        elif event["event"] == "notice" and not events and not args.trace:
            print(terminal_text(event["message"]), file=sys.stderr)
        elif args.trace and event["event"] != "text.delta":
            print(json.dumps(event, ensure_ascii=False), file=sys.stderr)

    try:
        result = await app.engine.run(app.entry, data, emit, speaker=speaker)
    finally:
        if streamed:
            print()
    if events:
        print(json.dumps({"event": "output", "values": result}, ensure_ascii=False))
    elif not streamed:
        print(
            terminal_text(result["text"])
            if set(result) == {"text"} and isinstance(result["text"], str)
            else json.dumps(result, ensure_ascii=False)
        )
    return result


async def interact(app: Application, args: argparse.Namespace) -> None:
    selectors = [node for node in app.plan.nodes.values() if node.use == "model.select@1"]
    speakers = selectors[0].settings["speakers"] if selectors else {}
    pin = args.speaker
    require(
        pin is None or pin in speakers, f"Unknown speaker. Choices: {', '.join(speakers) or 'none'}"
    )

    if args.action == "run":
        if args.input is not None:
            raw = sys.stdin.read(2_097_153) if args.input == "-" else args.input
            try:
                data = json.loads(raw)
            except (ValueError, RecursionError) as exc:
                raise ConfigError("Invalid JSON input") from exc
        else:
            data = inputs_for(app, args.message, [])
        await run_turn(app, args, data, pin)
        return

    require(
        app.plan.inputs in ({"text": "text"}, {"text": "text", "history": "messages"})
        and app.plan.outputs == {"text": "text"},
        "chat requires text input, optional history and one text output",
    )
    print("Session history lives in memory. Commands: /clear, /quit")
    if speakers:
        print(f"Speakers: {', '.join(speakers)}. Use /pin NAME, /pin auto or /as NAME MESSAGE")
    history = []
    while True:
        try:
            message = input("you > ").strip()
        except EOFError:
            return
        if message == "/quit":
            return
        if message == "/clear":
            history.clear()
            continue
        if not message:
            continue
        speaker = pin
        command, _, rest = message.partition(" ")
        if speakers and command == "/pin":
            choice = rest.strip()
            if choice != "auto" and choice not in speakers:
                print(f"Usage: /pin NAME. Choices: auto, {', '.join(speakers)}")
                continue
            pin = None if choice == "auto" else choice
            print(f"Pinned speaker: {pin or 'auto'}")
            continue
        if speakers and command == "/as":
            speaker, _, message = rest.strip().partition(" ")
            if speaker not in speakers or not message.strip():
                print(f"Usage: /as NAME MESSAGE. Choices: {', '.join(speakers)}")
                continue
        try:
            result = await run_turn(app, args, inputs_for(app, message, history), speaker)
        except RunError as exc:
            print(f"Turn failed: {exc}", file=sys.stderr)
            continue
        history.extend(
            [{"role": "user", "content": message}, {"role": "assistant", "content": result["text"]}]
        )
        history = history[-16:]


async def session(app: Application, args: argparse.Namespace):
    if not args.managed:
        return await interact(app, args)
    async with Worker() as worker:
        app.engine.models.providers["local_chat"] = worker
        await interact(app, args)


def execute(args: argparse.Namespace) -> int:
    deployment = locate(args.deployment, "deployments")
    models = Models(read(deployment))
    if args.action == "model-add":
        print(add_model(models, deployment, args.name, args.file, args.like, args.sha256))
        return 0
    load_registered(models, deployment)
    profile = read(locate(args.profile, "profiles"))
    defaults = table(profile.get("role_defaults", {}), "role_defaults")
    available = models.with_defaults(defaults)
    original = available.roles.copy()
    for binding in args.bind:
        left, sep, right = binding.partition("=")
        require(sep and left in original and right in original, f"Unknown binding: {binding}")
        models.roles[left] = original[right]
    models = models.with_defaults(defaults)
    if args.action == "models":
        return inspect_models(models)
    if args.action == "verify":
        print(verify(models.resolve(args.role)))
        return 0
    if args.action in ("plan", "serve"):
        cmd = native_command(models.resolve(args.role), check=args.action == "serve")
        print(shlex.join(cmd), flush=True)
        if args.action == "serve":
            os.execvp(cmd[0], cmd)
        return 0

    registry = builtins()
    load_plugins(args.plugin, registry)
    if args.action == "processors":
        for name, op in sorted(registry.processors.items()):
            print(
                f"{name}: {op.inputs} + optional {op.optional} -> {op.outputs} settings={op.settings}"
            )
        return 0
    app = build(profile, models, registry)
    if args.action == "webui":
        asyncio.run(serve(app, args.port))
    elif args.action == "graph":
        print(graph(app))
    elif args.action in ("validate", "doctor"):
        print(
            f"Valid: {app.entry} · {len(app.plan.nodes)} nodes · {len(app.engine.plans)} pipelines"
        )
        if args.action == "doctor":
            return inspect_models(models, True)
    else:
        if any(b.target.provider == "demo" for b in models.roles.values()):
            print("Demo binding present · demo roles use deterministic fixtures.", file=sys.stderr)
        asyncio.run(session(app, args))
    return 0


def main() -> int:
    try:
        return execute(parser().parse_args())
    except (ConfigError, tomllib.TOMLDecodeError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"System error: {exc}", file=sys.stderr)
        return 3
    except RunError as exc:
        print(f"Execution error: {exc}", file=sys.stderr)
        return 5
    except (KeyboardInterrupt, asyncio.CancelledError):
        return 130
