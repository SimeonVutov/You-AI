"""LocalViz v2: safe grounded visual compiler. The model selects design, not facts.
All geometry is computed or authored in the trusted full brief. No generated JS.
"""

import copy
import json
import re

from . import legacy_compiler as old
from .legacy_compiler import (
    BG,
    GRID,
    INK,
    MUTED,
    PALETTES,
    C,
    L,
    R,
    T,
    base,
    num,
    req,
    string,
    txtblock,
)

LAYOUTS = dict(
    old.LAYOUTS,
    story=["scrub", "small-multiples"],
    exchange=["scrub", "overview"],
    timeline=["vertical", "horizontal"],
    plot=["normal", "cursor"],
    matrix=["normal", "progress"],
    surface=["normal", "rotate"],
    trace=["steps", "animate"],
)
LAYOUTS.pop("comparison", None)
SYSTEM = """You are LocalViz, a visual communication designer. The user message contains an authoritative compact brief and available views. Choose one useful view, or two only if they explain different things. Do not invent facts, values, view IDs, layouts, focus IDs or properties. Each view lists its permitted layouts and focus IDs. Prefer a concrete diagram, state progression or motion over text cards. Use cursor for exploring functions, scrub for inspecting successive states, overview for a short message exchange, rotate for spatial surfaces, and simple layouts when enough. Use contrast to distinguish categories, natural for natural systems, technical for engineering. annotation is exactly "note" or "none" (never prose). For composition only, add "placement":[["object_id","slot_id"],...] satisfying allowed slots and relations. Output only {"panels":[{"view":"<provided id>","layout":"<allowed layout>","focus":"none","palette":"technical","annotation":"note"}]}. Return {"panels":[]} if no reliable useful view exists. Never emit prose or raw geometry."""


def j(o):
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def focus_ids(v):
    return ["none"] if v["kind"] in ("story", "exchange", "timeline") else old.focus_ids(v)


def view_layouts(v):
    k = v["kind"]
    ls = LAYOUTS[k][:]
    if k == "story" and len(v["frames"]) > 4:
        ls = ["scrub"]
    if k == "exchange" and len(v["messages"]) > 6:
        ls = ["scrub"]
    if k == "matrix" and not v.get("progress"):
        ls = ["normal"]
    if k == "timeline" and len(v["items"]) > 5:
        ls = ["vertical"]
    if k == "graph" and len(v["nodes"]) > 8:
        ls = ["layered"]
    if k == "bar" and len(v["data"]) > 7:
        ls = ["vertical"]
    if k == "composition" and v.get("allowed_layouts"):
        ls = v["allowed_layouts"]
    return ls


def compact_brief(brief):
    views = {}
    for key, v in brief["views"].items():
        k = v["kind"]
        q = {"kind": k, "title": v["title"], "layouts": view_layouts(v), "focus": focus_ids(v)}
        if k == "plot":
            q.update(curves=[n for n, _ in v["curves"]], domain=v["domain"], axes=v["axes"])
        elif k in ("bar", "stack"):
            q.update(data=v["data"], unit=v["unit"])
        elif k == "graph":
            q.update(nodes=[[a, b] for a, b, *_ in v["nodes"]], edges=v["edges"])
        elif k in ("sequence", "timeline"):
            q["items"] = v["items"]
        elif k == "matrix":
            q.update(rows=v["rows"], columns=v["columns"])
        elif k == "story":
            q["states"] = [f["label"] for f in v["frames"]]
        elif k == "exchange":
            q.update(actors=v["actors"], messages=v["messages"])
        elif k == "trace":
            q.update(
                states=len(v["frames"]),
                first=v["frames"][0]["values"],
                last=v["frames"][-1]["values"],
            )
        elif k == "surface":
            q.update(formula=v["formula"], domain=[v["x_domain"], v["y_domain"]])
        elif k == "scatter":
            q.update(series=[n for n, _ in v["series"]], axes=v["axes"])
        elif k == "rc":
            q.update(r_kohm=v["r_kohm"], c_uf=v["c_uf"], voltage=v["voltage"])
        elif k == "composition":
            q.update(
                objects=[
                    {"id": o["id"], "glyph": o["glyph"], "allowed_slots": o["allowed_slots"]}
                    for o in v["objects"]
                ],
                slots=[s["id"] for s in v["slots"]],
                relations=v.get("relations", []),
            )
        elif k in ("scene", "motion"):
            q.update(
                objects=[[s["id"], s["glyph"]] for s in v.get("shapes", [])],
                description=v.get("description", v.get("note", ""))[:180],
            )
        if v.get("design_hint"):
            q["hint"] = v["design_hint"]
        views[key] = q
    return {"request": brief["request"], "goal": brief["goal"], "views": views}


def validate_design(brief, design):
    req(type(design) == dict and set(design) == {"panels"}, "Bad design keys")
    panels = design["panels"]
    req(type(panels) == list and len(panels) <= 2, "Panel count")
    seen = set()
    for p in panels:
        req(
            type(p) == dict and p.get("view") in brief["views"] and p["view"] not in seen,
            "Unknown/repeated view",
        )
        v = brief["views"][p["view"]]
        seen.add(p["view"])
        iscomp = v["kind"] == "composition"
        req(
            set(p)
            == {"view", "layout", "focus", "palette", "annotation"}
            | ({"placement"} if iscomp else set()),
            "Panel keys",
        )
        req(p["layout"] in view_layouts(v), "Invalid layout")
        req(p["focus"] in focus_ids(v), "Unknown focus")
        req(p["palette"] in PALETTES and p["annotation"] in ("note", "none"), "Design options")
        if iscomp:
            req(
                type(p["placement"]) == list
                and all(
                    type(x) == list and len(x) == 2 and all(type(y) == str for y in x)
                    for x in p["placement"]
                )
                and len(p["placement"]) == len(dict(p["placement"])),
                "Invalid placement",
            )
    return True


def design_schema(brief):
    variants = []
    for key, v in brief["views"].items():
        props = {
            k: {"type": "string", "enum": opts}
            for k, opts in {
                "view": [key],
                "layout": view_layouts(v),
                "focus": focus_ids(v),
                "palette": list(PALETTES),
                "annotation": ["none", "note"],
            }.items()
        }
        if v["kind"] == "composition":
            props["placement"] = {
                "type": "array",
                "minItems": len(v["objects"]),
                "maxItems": len(v["objects"]),
                "items": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 2,
                    "items": {"type": "string"},
                },
            }
        variants.append(
            {
                "type": "object",
                "properties": props,
                "required": list(props),
                "additionalProperties": False,
            }
        )
    return {
        "type": "object",
        "properties": {
            "panels": {
                "type": "array",
                "minItems": 0,
                "maxItems": min(2, len(variants)),
                "items": ({"oneOf": variants} if len(variants) > 1 else variants[0])
                if variants
                else {"type": "object"},
            }
        },
        "required": ["panels"],
        "additionalProperties": False,
    }


def make_story(title, w, h, frames, note, step_label="Step"):
    req(2 <= len(frames) <= 30, "Story length")
    req(all(len(f["objects"]) <= 235 for f in frames), "Frame budget")
    return dict(
        viz="scene",
        title=title,
        width=w,
        height=h,
        objects=[R(0, 0, w, h, BG, "none", 10)] + frames[0]["objects"],
        story=[
            {"label": f["label"], "objects": [R(0, 0, w, h, BG, "none", 10)] + f["objects"]}
            for f in frames
        ],
        step_label=step_label,
        caption=note,
    )


def story(v, p, col, note):
    frames = v["frames"]
    w, h = v.get("size", [400, 260])
    req(100 <= w <= 1200 and 80 <= h <= 1000, "Story bounds")
    if p["layout"] == "small-multiples":
        # Stack compact, equal-scale panels. The mobile UI can also use scrub.
        o = []
        scale = min(1, (400 - 20) / w)
        fh = h * scale + 30
        for i, f in enumerate(frames):
            o.append(T(12, i * fh + 19, f["label"], 11, "start"))
            o.append(
                {
                    "type": "group",
                    "transform": f"translate(10 {i * fh + 25}) scale({scale})",
                    "children": f["objects"],
                }
            )
        if len(frames) * fh <= 1400 and count(o) <= 239:
            return base(v["title"], 400, len(frames) * fh, o, note)
    return make_story(v["title"], w, h, frames, note, v.get("step_label", "Step"))


def count(o):
    return sum(1 + count(q.get("children", [])) for q in o)


def exchange(v, p, col, note):
    actors = v["actors"]
    messages = v["messages"]
    req(2 <= len(actors) <= 4 and 1 <= len(messages) <= 14, "Exchange size")
    names = dict(actors)
    req(len(names) == len(actors), "Duplicate actor")
    W = 400
    xs = {a: 45 + i * 310 / (len(actors) - 1) for i, (a, _) in enumerate(actors)}
    req(all(m[0] in xs and m[1] in xs and m[0] != m[1] for m in messages), "Bad message")

    def frame(active=None):
        H = 76 + len(messages) * 54
        o = []
        for i, (a, n) in enumerate(actors):
            x = xs[a]
            o.extend(
                [
                    R(x - 39, 10, 78, 40, "#e5eef8", col[i % 6], 5),
                    *txtblock(x, 33, n, 71, 11),
                    L(x, 51, x, H - 9, "#b4c3d1", **{"stroke-dasharray": "4 4"}),
                ]
            )
        for i, (a, b, label, *rest) in enumerate(messages):
            y = 74 + i * 54
            c = col[0] if active is None or i == active else "#b3c2d0"
            x, X = xs[a], xs[b]
            s = 1 if X > x else -1
            if active is not None and i > active:
                continue
            o.append(
                L(
                    x + s * 3,
                    y + 15,
                    X - s * 3,
                    y + 15,
                    c,
                    True,
                    **{"stroke-width": 2.8 if i == active else 1.8},
                )
            )
            o.extend(
                txtblock(
                    (x + X) / 2,
                    y,
                    label,
                    abs(X - x) + 36,
                    11,
                    INK if active is None or i == active else MUTED,
                )
            )
        return o, H

    if p["layout"] == "overview":
        o, H = frame()
        return base(v["title"], W, H, o, note)
    fs = []
    for i, m in enumerate(messages):
        o, H = frame(i)
        fs.append({"label": f"{names[m[0]]} → {names[m[1]]}: {m[2]}", "objects": o})
    if len(fs) == 1:
        return base(v["title"], W, H, fs[0]["objects"], note)
    return make_story(v["title"], W, H, fs, note, "Message")


def trace(v, p, col, note):
    frames = v["frames"]
    n = len(frames[0]["values"])
    req(2 <= len(frames) <= 30 and 2 <= n <= 12, "Trace size")
    W = 400
    fs = []
    kind = v.get("trace_kind", "array")
    data = [x for f in frames for x in f["values"] if num(x)]
    maxv = max([abs(x) for x in data] + [1])
    for i, f in enumerate(frames):
        vals = f["values"]
        active = f.get("active", [])
        o = [T(16, 21, f"{i + 1} / {len(frames)}", 11, "start", MUTED)]
        o.extend(txtblock(200, 40, f["label"], 360, 13))
        if kind == "stack":
            for idx, val in enumerate(vals):
                y = 208 - idx * 32
                o.append(
                    R(
                        120,
                        y,
                        160,
                        29,
                        "#c9e6d9" if idx in active else "#fff",
                        col[1] if idx in active else GRID,
                        4,
                    )
                )
                o.append(T(200, y + 20, val, 14))
                o.append(T(108, y + 20, str(idx), 11, "end", MUTED))
            o.append(T(200, 252, "Bottom of stack", 11, fill=MUTED))
            H = 270
        elif kind == "search":
            w = min(48, 350 / n)
            l = (W - n * w) / 2
            interval = f.get("interval", [0, n - 1])
            lo, hi = interval
            for idx, val in enumerate(vals):
                x = l + idx * w
                fill = "#e8f0fc" if lo <= idx <= hi else "#e6e9ed"
                stroke = col[2] if idx in active else GRID
                o.append(
                    R(
                        x,
                        86,
                        w - 3,
                        42,
                        fill,
                        stroke,
                        4,
                        **{"stroke-width": 3 if idx in active else 1},
                    )
                )
                o.append(T(x + (w - 3) / 2, 112, val, 13, fill=INK if lo <= idx <= hi else MUTED))
                o.append(T(x + (w - 3) / 2, 144, idx, 10, fill=MUTED))
            if lo <= hi and 0 <= lo <= hi < n:
                o.extend(
                    [
                        L(
                            l + lo * w,
                            160,
                            l + (hi + 1) * w - 3,
                            160,
                            col[0],
                            **{"stroke-width": 3},
                        ),
                        T(
                            (l + lo * w + l + (hi + 1) * w - 3) / 2,
                            181,
                            "Active interval",
                            12,
                            fill=col[0],
                        ),
                    ]
                )
            H = 200
        elif kind == "sort" and all(num(x) and x >= 0 for x in vals):
            w = 346 / n
            l = 27
            o.append(L(l, 210, 373, 210, GRID))
            for idx, val in enumerate(vals):
                x = l + idx * w
                h = val / maxv * 120
                fill = col[1] if idx in active else col[0]
                o.append(R(x + 4, 210 - h, w - 8, max(0.1, h), fill, "none", 3))
                o.append(T(x + w / 2, 202 - h, val, 12))
                o.append(T(x + w / 2, 226, idx, 10, fill=MUTED))
            H = 245
        else:
            w = min(48, 350 / n)
            l = (W - n * w) / 2
            for idx, val in enumerate(vals):
                x = l + idx * w
                o.extend(
                    [
                        R(x, 84, w - 3, 44, "#c9e6d9" if idx in active else "#fff", GRID, 4),
                        T(x + (w - 3) / 2, 111, val, 13),
                        T(x + (w - 3) / 2, 143, idx, 10, fill=MUTED),
                    ]
                )
            H = 166
        fs.append({"label": f["label"], "objects": o})
    # Static steps as an overview remain available for short traces; animation always supports exact stepping.
    if (
        p["layout"] == "steps"
        and len(fs) <= 4
        and H * len(fs) <= 1000
        and sum(count(f["objects"]) for f in fs) < 225
    ):
        o = []
        for i, f in enumerate(fs):
            o.append(
                {"type": "group", "transform": f"translate(0 {H * i})", "children": f["objects"]}
            )
        return base(v["title"], W, H * len(fs), o, note)
    return make_story(v["title"], W, H, fs, note, "State")


def matrix(v, p, col, note):
    out = old.matrix(v, p, col, note)
    if p["layout"] != "progress":
        return out
    rows = v["rows"]
    cols = v["columns"]
    fs = []
    size = min(55, 300 / len(cols))
    W = out["width"]
    H = out["height"]
    for i, name in enumerate(rows):
        o = copy.deepcopy(out["objects"][1:])
        o.append(R(80, 36 + (i + 1) * size, 300, max(0, (len(rows) - i - 1) * size), BG, "none", 0))
        o.append(
            R(
                80,
                36 + i * size,
                size * len(cols) - 3,
                size - 3,
                "none",
                col[2],
                4,
                **{"stroke-width": 2.5},
            )
        )
        fs.append({"label": f"Row {name}: values through this state", "objects": o})
    return make_story(v["title"], W, H, fs, note, "Row") if len(fs) > 1 else out


def timeline(v, p, col, note):
    items = v["items"]
    dates = []
    for date, _ in items:
        m = re.match(r"^(\d+)(?:\s+(BCE|CE))?", str(date))
        if not m:
            return old.sequence(v, p, col, note, True)
        dates.append(int(m[1]) * (-1 if m[2] == "BCE" else 1))
    if len(set(dates)) < 2 or dates != sorted(dates):
        return old.sequence(v, p, col, note, True)
    o = []
    W = 400
    span = dates[-1] - dates[0]
    X = lambda a: 28 + (a - dates[0]) / span * 344
    o.append(L(28, 66, 372, 66, MUTED))
    # True proportional dates on one axis; separately indexed detail rows avoid label collisions.
    for i, (d, (name, label)) in enumerate(zip(dates, items)):
        x = X(d)
        o.append(L(x, 59, x, 73, col[i % 6], **{"stroke-width": 2}))
        o.append(C(x, 66, 4, col[i % 6]))
        # Only endpoint dates at the axis; exact dates for every event in the list below.
        if i in (0, len(items) - 1):
            o.append(T(x, 46, str(name).split(" (")[0], 11, "start" if i == 0 else "end", MUTED))
        y = 96 + i * 50
        o.extend(
            [
                C(22, y + 13, 5, col[i % 6]),
                T(37, y + 7, name, 11, "start", MUTED),
                *txtblock(37, y + 26, label, 350, 13, INK, "start"),
            ]
        )
    return base(
        v["title"],
        W,
        110 + len(items) * 50,
        o,
        note + " • Axis spacing reflects the stated years (approximate at year precision).",
    )


def compile_design(brief, design):
    validate_design(brief, design)
    out = []
    for p in design["panels"]:
        v = brief["views"][p["view"]]
        k = v["kind"]
        col = PALETTES[p["palette"]]
        note = " • ".join(
            dict.fromkeys(
                x
                for x in [
                    brief.get("required_note", ""),
                    v.get("required_note", ""),
                    v.get("note", ""),
                ]
                if x
            )
        )
        title = string(v["title"], 120)
        if k == "story":
            spec = story(v, p, col, note)
        elif k == "exchange":
            spec = exchange(v, p, col, note)
        elif k == "trace":
            spec = trace(v, p, col, note)
        elif k == "matrix":
            spec = matrix(v, p, col, note)
        elif k == "timeline":
            spec = timeline(v, p, col, note)
        elif k == "plot":
            # Validate and sample using independent Python parser before native rendering.
            old.plot(v, p, col, note)
            spec = {
                "viz": "plot",
                "title": title,
                "functions": [f for _, f in v["curves"]],
                "labels": [n for n, _ in v["curves"]],
                "domain": v["domain"],
                "x_label": v["axes"][0],
                "y_label": v["axes"][1],
                "palette": col,
                "caption": note,
                "cursor": p["layout"] == "cursor",
                "focus": p["focus"],
            }
            if v.get("range"):
                spec["range"] = v["range"]
            if v.get("zoom_domain"):
                spec["zoom_domain"] = v["zoom_domain"]
        elif k == "surface":
            old.surface(v, p, col, note)
            spec = {
                "viz": "mesh",
                "title": title,
                "formula": v["formula"],
                "x_domain": v["x_domain"],
                "y_domain": v["y_domain"],
                "caption": note,
                "palette": col,
                "rotate": p["layout"] == "rotate",
            }
        elif k == "bar":
            old.chart(v, p, col, note)
            spec = {
                "viz": "bars",
                "title": title,
                "data": v["data"],
                "unit": v["unit"],
                "layout": p["layout"],
                "palette": col,
                "focus": p["focus"],
                "caption": note,
            }
        elif k == "scatter":
            old.plot(v, p, col, note, True)
            spec = {
                "viz": "points",
                "title": title,
                "series": v["series"],
                "domain": v["domain"],
                "axes": v["axes"],
                "palette": col,
                "caption": note,
            }
            if v.get("range"):
                spec["range"] = v["range"]
            if v.get("overlay"):
                spec["overlay"] = v["overlay"]
        else:
            q = dict(p)
            q["annotation"] = "note"
            spec = old.compile_design(brief, {"panels": [q]})[0]
            spec["caption"] = note
        req(count(spec.get("objects", [])) <= 240, "Scene object budget")
        for f in spec.get("story", []):
            req(count(f["objects"]) <= 240, "Story object budget")
        json.dumps(spec, allow_nan=False)
        out.append(spec)
    return out
