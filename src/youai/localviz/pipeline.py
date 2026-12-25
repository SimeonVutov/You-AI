"""Separate candidate authoring, optional specialist selection and compilation."""

import asyncio
import json
import re
from pathlib import Path

from ..contracts import LimitError, Processor, RunError
from .brief import AUTHOR, atlas, direct, parse, rows, view
from .compiler import SYSTEM, compact_brief, compile_design, j, validate_design, view_layouts

PREFERRED = {
    "matrix": "progress",
    "trace": "animate",
    "surface": "rotate",
    "plot": "cursor",
    "bar": "horizontal",
}


def baseline(brief):
    panels = []
    for key, v in brief["views"].items():
        layouts = view_layouts(v)
        choice = PREFERRED.get(v["kind"])
        panel = dict(
            view=key,
            layout=choice if choice in layouts else layouts[0],
            focus="none",
            palette="technical",
            annotation="note",
        )
        if v["kind"] == "composition":
            panel["placement"] = [[o["id"], o["allowed_slots"][0]] for o in v["objects"]]
        panels.append(panel)
    return {"panels": panels}


def messages(policy, text):
    return [{"role": "system", "content": policy}, {"role": "user", "content": text}]


def catalog(folder, key):
    # Only the operator configures a collection. The chat can select an ID.
    if not folder or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key):
        raise RunError("Unknown reference")
    file = Path(folder).expanduser() / (key + ".json")
    if file.is_symlink() or not file.is_file() or file.stat().st_size > 200000:
        raise RunError("Missing or oversized brief")
    record = json.loads(file.read_bytes())
    return record["brief"], record["design"]


async def prepare(ctx, data, settings):
    request = data["text"].strip()
    if request.startswith("@"):
        brief, design = catalog(settings["library"], request[1:])
        origin = "library"
    else:
        origin = "input"
        candidates = None
        try:
            candidates = direct(request)
            if candidates is not None:
                views = {f"v{i}": view(c) for i, c in enumerate(rows(candidates, 0, 2))}
        except (ValueError, SyntaxError, TypeError):
            if request.startswith("[") or request.startswith("rc "):
                raise
            candidates = None
        if candidates is None:
            role = settings["author"]
            raw = await ctx.chat(role, messages(AUTHOR, request))
            candidates = rows(parse(raw), 0, 2)
            views = {f"v{i}": view(c) for i, c in enumerate(candidates)}
            origin = "model"

        brief = {"request": request, "goal": request, "views": views}
        if origin == "model":
            brief["required_note"] = (
                "Model-generated illustration. Check labels, values and assumptions."
            )
        design = baseline(brief)

    compile_design(brief, design)
    ctx.event("visual.brief", origin=origin, kinds=[v["kind"] for v in brief["views"].values()])
    return {"brief": brief, "fallback": design}


async def design(ctx, data, settings):
    brief = data["brief"]
    role = settings["designer"]
    if not brief["views"] or not role:
        return {"design": data["fallback"]}
    try:
        async with asyncio.timeout(settings["wait"]):
            if await ctx.available(role) and ctx.remaining("model_calls") > 0:
                raw = await ctx.chat(role, messages(SYSTEM, j(compact_brief(brief))))
                result = parse(raw)
                validate_design(brief, result)
                # Compilation also checks placement constraints and geometry budgets.
                compile_design(brief, result)
                ctx.event("visual.designed", role=role, panels=len(result["panels"]))
                return {"design": result}
    except LimitError:
        raise
    except (
        TimeoutError,
        RunError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        OSError,
    ):
        pass
    ctx.event(
        "notice", message="Visual designer unavailable or invalid. Using the reference layout."
    )
    return {"design": data["fallback"]}


async def compile_panels(ctx, data, settings):
    brief, design = data["brief"], data["design"]
    specs = compile_design(brief, design)
    for spec, panel in zip(specs, design["panels"], strict=True):
        if spec["viz"] == "points":
            spec["focus"] = panel["focus"]
    summary = "; ".join(s["title"] for s in specs)
    return {
        "artifacts": [{"type": "localviz@2", "spec": s} for s in specs],
        "text": (
            "Interactive visual attached: "
            + summary
            + ". Explain it in prose. Do not output markup or links."
            if specs
            else "No suitable visual selected."
        ),
    }


async def map_points(ctx, data, settings):
    spec = atlas(data["text"])
    return {
        "text": "Interactive coordinate map attached. No route calculation.",
        "artifacts": [{"type": "atlas@1", "spec": spec}],
    }


def register(registry):
    text = {"text": "text"}
    brief = {"brief": "object"}
    design_port = {"design": "object"}
    output = {"text": "text", "artifacts": "list"}
    registry.add(
        "localviz.brief@2",
        Processor(
            text,
            brief | {"fallback": "object"},
            prepare,
            settings={"author": "text", "library": "text"},
            defaults={"library": ""},
        ),
    )
    registry.add(
        "localviz.design@2",
        Processor(
            brief | {"fallback": "object"},
            design_port,
            design,
            settings={"designer": "text", "wait": "number"},
            defaults={"wait": 35},
        ),
    )
    registry.add(
        "localviz.compile@2",
        Processor(brief | design_port, output, compile_panels, retry_safe=True),
    )
    registry.add("atlas.points@1", Processor(text, output, map_points, retry_safe=True))
