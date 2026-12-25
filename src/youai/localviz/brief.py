"""Translate a bounded chat vocabulary into full, typed LocalViz v2 candidates."""

import json
import re

from ..contracts import unique_fields
from .legacy_compiler import T, expr, num, req, string, symbol

AUTHOR = """Visual brief v1. Output only a JSON array with 0 to 2 complementary candidates.
Each is {"kind":"...", "title":"...", "data":...}. No code, no markdown.
Use only supplied facts. Return [] when uncertain. Here are the data shapes per kind.
plot: [[xmin,xmax],["sin(x)","x^2"]] (explicit multiplication, one variable x)
surface: [[xmin,xmax],[ymin,ymax],"x*y"]
bar or stack: ["unit",[["label",number],...]]
scatter: ["x axis","y axis",[[x,y],...]]
sequence or timeline: [["step or date","detail"],...]
graph: [[["id","label",layer],...],[["source id","target id"],...]] (layers from 0, max 3 per layer)
exchange: [[["id","actor"],...],[["from id","to id","message"],...]]
matrix: [["row labels"],["column labels"],[[numbers],...]]
trace: [["step label",[numbers],[active indices]],...]
rc: [resistance_kOhm,capacitance_uF,voltage_V]
composition: [["glyph","label"],...] for a left-to-right chain
scene: [["glyph","label",x,y],...] on 400 by 260
story: [["frame label",scene data],...]
motion: [seconds,scene data,["moving label","dx(t)","dy(t)"]] with t in seconds
Glyphs include sun, earth, satellite, chip, robot, server, database, antenna, battery,
gear, motor, lamp, capacitor, resistor, ball, cloud, factory, mountain, tree, person.
Use short labels. Do not invent coordinates for geography or measurements."""


def parse(raw):
    req(len(raw) <= 16384, "Large reply")
    return json.loads(raw, object_pairs_hook=unique_fields)


def rows(data, low, high):
    req(isinstance(data, list) and low <= len(data) <= high, "Wrong list size")
    return data


def number(x):
    req(num(x), "Invalid number")
    return x


def domain(pair):
    low, high = map(number, rows(pair, 2, 2))
    req(low < high, "Empty domain")
    return [low, high]


def formula(value, variables):
    # Reject syntax Python accepts but the browser does not understand.
    req(re.fullmatch(r"[a-z0-9+*/^(). \-]+", string(value, 150)), "Unsupported formula")
    req(not re.search(r"\b0[xob][0-9a-f]", value), "Use decimal literals")
    expr(value, variables)
    return value


def shapes(data):
    result = []
    for i, (glyph, label, x, y) in enumerate(rows(data, 1, 8)):
        req(28 <= number(x) <= 372 and 28 <= number(y) <= 214, "Glyph outside scene")
        shape = dict(
            id=f"g{i}", glyph=string(glyph, 20), label=string(label, 30), at=[x, y], size=22
        )
        symbol(shape)
        result.append(shape)
    return result


def view(item):
    req(isinstance(item, dict) and set(item) == {"kind", "title", "data"}, "Candidate fields")
    kind, d = item["kind"], item["data"]
    v = dict(kind=kind, title=string(item["title"], 90))
    if kind == "plot":
        extent, curves = rows(d, 2, 2)
        v.update(
            domain=domain(extent),
            curves=[[f, formula(f, ("x",))] for f in rows(curves, 1, 5)],
            axes=["x", "y"],
        )
    elif kind == "surface":
        xs, ys, f = rows(d, 3, 3)
        v.update(x_domain=domain(xs), y_domain=domain(ys), formula=formula(f, ("x", "y")))
    elif kind in ("bar", "stack"):
        unit, items = rows(d, 2, 2)
        v.update(
            unit=string(unit, 35), data=[[string(n, 35), number(x)] for n, x in rows(items, 1, 12)]
        )
    elif kind == "scatter":
        x, y, points = rows(d, 3, 3)
        pts = [[number(a), number(b)] for a, b in rows(points, 2, 100)]
        xs = [q[0] for q in pts]
        v.update(
            axes=[string(x, 30), string(y, 30)],
            series=[["Data", pts]],
            domain=domain([min(xs), max(xs)]),
        )
    elif kind in ("timeline", "sequence"):
        v["items"] = [[string(label, 24), string(value, 75)] for label, value in rows(d, 2, 8)]
    elif kind == "rc":
        r, c, u = map(number, rows(d, 3, 3))
        v.update(r_kohm=r, c_uf=c, voltage=u)
    elif kind == "graph":
        nodes, edges = rows(d, 2, 2)
        v["nodes"] = [
            [string(i, 15), string(name, 28), level] for i, name, level in rows(nodes, 2, 12)
        ]
        req(all(type(n[2]) is int and 0 <= n[2] < 12 for n in v["nodes"]), "Invalid layer")
        v["edges"] = [[string(a, 15), string(b, 15)] for a, b in rows(edges, 1, 24)]
    elif kind == "exchange":
        people, messages = rows(d, 2, 2)
        v["actors"] = [[string(i, 15), string(n, 20)] for i, n in rows(people, 2, 4)]
        v["messages"] = [
            [string(a, 15), string(b, 15), string(t, 45)] for a, b, t in rows(messages, 2, 14)
        ]
    elif kind == "matrix":
        names, cols, values = rows(d, 3, 3)
        v.update(
            rows=[string(s, 12) for s in rows(names, 1, 9)],
            columns=[string(s, 10) for s in rows(cols, 1, 9)],
            values=[[number(x) for x in rows(row, 1, 9)] for row in rows(values, 1, 9)],
            progress=True,
        )
    elif kind == "trace":
        frames = []
        for label, values, active in rows(d, 2, 16):
            vals = [number(x) for x in rows(values, 2, 10)]
            req(not frames or len(vals) == len(frames[0]["values"]), "Trace width")
            req(
                all(type(i) is int and 0 <= i < len(vals) for i in rows(active, 0, 10)),
                "Invalid index",
            )
            frames.append(dict(label=string(label, 45), values=vals, active=active))
        v["frames"] = frames
    elif kind == "composition":
        items = rows(d, 2, 3)
        slots = [dict(id=str(i), column=i, row=0) for i in range(len(items))]
        objects = [
            dict(
                id=str(i),
                glyph=string(g, 20),
                label=string(n, 22),
                scale="small",
                allowed_slots=[str(i)],
            )
            for i, (g, n) in enumerate(items)
        ]
        v.update(
            slots=slots,
            objects=objects,
            allowed_layouts=["row"],
            connections=[[str(i - 1), str(i)] for i in range(1, len(items))],
        )
    elif kind == "scene":
        v["shapes"] = shapes(d)
    elif kind == "story":
        v["frames"] = []
        for name, scene in rows(d, 2, 10):
            objects = []
            for shape in shapes(scene):
                x, y = shape["at"]
                objects.extend(symbol(shape))
                objects.append(T(x, y + 36, shape["label"], 11))
            v["frames"].append(dict(label=string(name, 55), objects=objects))
    elif kind == "motion":
        seconds, scene, track = rows(d, 3, 3)
        name, dx, dy = rows(track, 3, 3)
        objects = shapes(scene)
        targets = [s for s in objects if s["label"] == name]
        req(len(targets) == 1, "Ambiguous motion target")
        moving = targets[0]
        x, y = moving["at"]
        fx, fy = (expr(formula(f, ("t",)), ("t",)) for f in (dx, dy))
        req(0.2 <= number(seconds) <= 60, "Invalid duration")
        for i in range(61):
            t = seconds * i / 60
            req(22 <= x + fx(t=t) <= 378 and 22 <= y + fy(t=t) <= 238, "Motion leaves scene")
        moving.pop("label")
        v.update(
            shapes=objects,
            duration=seconds,
            description=name,
            tracks=[dict(target=moving["id"], kind="translate", dx=dx, dy=dy)],
        )
    else:
        raise ValueError("Unsupported view")
    return v


def direct(text):
    """Explicit requests bypass model transcription."""
    if text.startswith("["):
        return parse(text)
    head, _, tail = text.partition(" ")
    if head == "rc":
        return [
            dict(
                kind="rc",
                title="RC transient",
                data=list(map(float, tail.split())) if tail else [10, 100, 5],
            )
        ]
    if head in ("plot", "surface") and tail:
        formula_text, sep, limits = tail.rpartition(" from ")
        if not sep:
            formula_text, limits = tail, "-5 to 5"
        span = list(map(float, limits.split(" to ")))
        data = (
            [span, [c.strip() for c in formula_text.split(";")]]
            if head == "plot"
            else [span, span, formula_text]
        )
        return [dict(kind=head, title=formula_text, data=data)]
    return None


def atlas(text):
    points = []
    for pair in text.split(";"):
        label, coords = pair.strip().split("=")
        lat, lon = map(float, coords.split(","))
        req(-90 <= lat <= 90 and -180 <= lon <= 180, "Coordinate outside Earth")
        points.append([string(label.strip(), 32), lat, lon])
    rows(points, 1, 32)
    return dict(
        viz="map",
        title="Geographic points",
        points=points,
        caption="Plate carrée · simplified Natural Earth coastline. Lines follow input order and do not represent travel routes. Approximate, for illustration.",
    )
