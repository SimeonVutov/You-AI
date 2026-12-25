"""LocalViz training compiler v1. Standard library only. Outputs existing LocalViz specs.
The model may choose presentation; authoritative data live in the brief.
"""

import ast
import collections
import copy
import json
import math
import textwrap

PALETTES = {
    "technical": ["#386aa5", "#18856f", "#b46d21", "#7955a2", "#b94b60", "#167c96"],
    "natural": ["#287c62", "#a16e36", "#427caa", "#aa526b", "#797c35", "#634da1"],
    "contrast": ["#135ba3", "#be6511", "#007b71", "#8d448b", "#b63c47", "#576b27"],
}
INK = "#182c42"
MUTED = "#53677a"
BG = "#f7f9fc"
GRID = "#dce4ec"
SYSTEM = """You are LocalViz's visual communication specialist. Given an authoritative brief, choose a clear, compact visual design. Never invent or change facts, data, equations, labels or relationships. Choose only provided view IDs and focus IDs. Prefer a single useful panel; use two complementary views only when each adds insight. Layouts: plot normal; bar horizontal or vertical; graph layered or circular; sequence vertical or horizontal; timeline vertical or horizontal; matrix normal; scene normal; motion normal; surface normal; scatter normal; stack normal; comparison columns or rows. Palettes: technical, natural, contrast. Annotation: note or none. Keep important assumptions visible (the compiler always preserves required notes). Return only JSON: {"panels":[{"view":"id","layout":"normal","focus":"none","palette":"technical","annotation":"note"}]}. If no reliable supported visualization exists, return {"panels":[]}. Do not output SVG, HTML, coordinates or prose."""
LAYOUTS = {
    "plot": ["normal"],
    "bar": ["horizontal", "vertical"],
    "graph": ["layered", "circular"],
    "sequence": ["vertical", "horizontal"],
    "timeline": ["vertical", "horizontal"],
    "matrix": ["normal"],
    "scene": ["normal"],
    "motion": ["normal"],
    "surface": ["normal"],
    "scatter": ["normal"],
    "stack": ["normal"],
    "comparison": ["columns", "rows"],
    "none": [],
}
FUN = {
    k: getattr(math, k)
    for k in (
        "sin",
        "cos",
        "tan",
        "exp",
        "sqrt",
        "log",
        "log10",
        "asin",
        "acos",
        "atan",
        "sinh",
        "cosh",
        "tanh",
        "floor",
        "ceil",
    )
}
FUN.update(abs=abs, ln=math.log, log=math.log10)


def req(c, m):
    if not c:
        raise ValueError(m)


def num(x):
    return type(x) in (int, float) and math.isfinite(x) and abs(x) < 1e10


def string(x, n=180):
    req(isinstance(x, str) and 0 < len(x.strip()) <= n, "Invalid label")
    return x


def expr(s, variables=("x", "t", "y")):
    string(s, 180)
    tree = ast.parse(s.replace("^", "**"), mode="eval")
    req(len(list(ast.walk(tree))) < 110, "Expression too complex")

    def walk(n):
        if isinstance(n, ast.Constant) and num(n.value):
            return lambda env: float(n.value)
        if isinstance(n, ast.Name) and n.id in (*variables, "pi", "e"):
            return lambda env: math.pi if n.id == "pi" else math.e if n.id == "e" else env[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            f = walk(n.operand)
            return lambda env: f(env) * (1 if isinstance(n.op, ast.UAdd) else -1)
        if isinstance(n, ast.BinOp) and isinstance(
            n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
        ):
            a, b = walk(n.left), walk(n.right)

            def calc(env):
                x, y = a(env), b(env)
                req(abs(x) < 1e100 and abs(y) < 1e100, "Overflow")
                if isinstance(n.op, ast.Pow):
                    req(abs(y) <= 1000, "Exponent too large")
                    return math.pow(x, y)
                if isinstance(n.op, ast.Add):
                    return x + y
                if isinstance(n.op, ast.Sub):
                    return x - y
                if isinstance(n.op, ast.Mult):
                    return x * y
                return x / y

            return calc
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id in FUN
            and len(n.args) == 1
            and not n.keywords
        ):
            f = walk(n.args[0])
            return lambda env: FUN[n.func.id](f(env))
        raise ValueError("Unsupported expression")

    f = walk(tree.body)

    def evaluate(**env):
        v = f(env)
        req(num(v), "Nonfinite/large value")
        return v

    return evaluate


def R(x, y, w, h, fill="#fff", stroke=GRID, rx=8, **kw):
    return dict(type="rect", x=x, y=y, width=w, height=h, rx=rx, fill=fill, stroke=stroke, **kw)


def C(x, y, r, fill, **kw):
    return dict(type="circle", cx=x, cy=y, r=r, fill=fill, stroke="none", **kw)


def L(x, y, X, Y, stroke=MUTED, arrow=False, **kw):
    return {
        "type": "arrow" if arrow else "line",
        "x1": x,
        "y1": y,
        "x2": X,
        "y2": Y,
        "stroke": stroke,
        "stroke-width": 1.7,
        **kw,
    }


def T(x, y, s, size=13, anchor="middle", fill=INK, **kw):
    return {
        "type": "text",
        "x": x,
        "y": y,
        "text": str(s),
        "font-size": size,
        "text-anchor": anchor,
        "fill": fill,
        **kw,
    }


def P(points, fill="none", stroke=MUTED, closed=False, **kw):
    return {
        "type": "polygon" if closed else "polyline",
        "points": " ".join(f"{x:.2f},{y:.2f}" for x, y in points),
        "fill": fill,
        "stroke": stroke,
        "stroke-width": 1.6,
        **kw,
    }


def fmt(v):
    return f"{v:.4g}"


def wrap(s, n):
    return textwrap.wrap(str(s), width=max(5, n), break_long_words=True, break_on_hyphens=True) or [
        ""
    ]


def txtblock(x, y, s, w, size=13, fill=INK, anchor="middle", spacing=None):
    lines = wrap(s, int(w / (size * 0.56)))
    sp = spacing or size * 1.25
    return [
        T(x, y + (i - (len(lines) - 1) / 2) * sp, l, size, anchor, fill)
        for i, l in enumerate(lines)
    ]


def base(title, w, h, o, note="", **kw):
    req(100 <= w <= 1200 and 80 <= h <= 1400, "Scene bounds")
    return dict(
        viz="scene",
        title=title,
        width=w,
        height=h,
        objects=[R(0, 0, w, h, BG, "none", 10)] + o,
        **({"caption": note} if note else {}),
        **kw,
    )


def box(o, x, y, w, h, label, accent, highlight=False, sub=None):
    o.append(
        R(
            x,
            y,
            w,
            h,
            "#e5eef8" if highlight else "#fff",
            accent if highlight else GRID,
            9,
            **{"stroke-width": 2 if highlight else 1.2},
        )
    )
    o.append(R(x + 1, y + 8, 4, h - 16, accent, "none", 2))
    o.extend(txtblock(x + w / 2 + 2, y + h / 2 + (0 if not sub else -10) + 4, label, w - 22, 13))
    if sub:
        o.extend(txtblock(x + w / 2, y + h * 0.73 + 4, sub, w - 18, 10, MUTED))


def graph(v, p, col, note):
    nodes = v["nodes"]
    edges = v["edges"]
    req(1 <= len(nodes) <= 16, "Graph size")
    ids = [n[0] for n in nodes]
    req(len(set(ids)) == len(ids), "Duplicate node")
    labels = {n[0]: string(n[1], 80) for n in nodes}
    req(
        all(len(e) == 2 and e[0] in ids and e[1] in ids and e[0] != e[1] for e in edges),
        "Invalid edge",
    )
    pos = {}
    o = []
    W = 400
    if p["layout"] == "circular":
        H = 400
        n = len(ids)
        req(n <= 8, "Circular graph max 8 nodes")
        for i, key in enumerate(ids):
            a = 2 * math.pi * i / n - math.pi / 2
            pos[key] = (200 + 137 * math.cos(a) - 52, 200 + 137 * math.sin(a) - 37, 104, 74)
    else:
        rows = collections.defaultdict(list)
        for n in nodes:
            rows[int(n[2])].append(n[0])
        req(
            sorted(rows) == list(range(len(rows))) and max(map(len, rows.values())) <= 3,
            "Invalid layer widths",
        )
        for l, row in sorted(rows.items()):
            w = min(260, (W - 24 - (len(row) - 1) * 12) / len(row))
            h = 70
            total = len(row) * w + (len(row) - 1) * 12
            for i, key in enumerate(row):
                pos[key] = ((W - total) / 2 + i * (w + 12), 15 + l * 111, w, h)
        H = 30 + (len(rows) - 1) * 111 + 70
        # non-adjacent edges can cross nodes; reserve left or right routing lanes for those.

    def endpoint(a, b):
        x, y, w, h = a
        X, Y, W, H = b
        cx, cy = x + w / 2, y + h / 2
        dx, dy = X + W / 2 - cx, Y + H / 2 - cy
        k = min((w / 2 + 2) / abs(dx) if dx else 1e9, (h / 2 + 2) / abs(dy) if dy else 1e9)
        return cx + dx * k, cy + dy * k

    for a, b in edges:
        x, y = endpoint(pos[a], pos[b])
        X, Y = endpoint(pos[b], pos[a])
        if (
            p["layout"] == "layered"
            and abs(
                int(next(n[2] for n in nodes if n[0] == a))
                - int(next(n[2] for n in nodes if n[0] == b))
            )
            > 1
        ):
            ax, ay, aw, ah = pos[a]
            bx, by, bw, bh = pos[b]
            right = (ax + aw / 2 + bx + bw / 2) > W
            lane = W - 5 if right else 5
            down = by > ay
            sy = ay + ah + 12 if down else ay - 12
            ey = by - 12 if down else by + bh + 12
            cx = ax + aw / 2
            dx = bx + bw / 2
            o.append(
                P(
                    [(cx, ay + ah if down else ay), (cx, sy), (lane, sy), (lane, ey), (dx, ey)],
                    stroke=MUTED,
                )
            )
            o.append(L(dx, ey, dx, by - 3 if down else by + bh + 3, arrow=True))
        else:
            o.append(L(x, y, X, Y, arrow=True))
    for i, k in enumerate(ids):
        x, y, w, h = pos[k]
        accent = col[i % len(col)] if p["palette"] == "natural" else col[0]
        if p["layout"] == "circular":
            o.append(
                R(
                    x,
                    y,
                    w,
                    h,
                    "#e5eef8" if p["focus"] == k else "#fff",
                    accent if p["focus"] == k else GRID,
                    8,
                    **{"stroke-width": 1.5},
                )
            )
            size = 11 if len(labels[k]) < 55 else 9.5
            o.extend(txtblock(x + w / 2, y + h / 2 + 3, labels[k], w - 12, size))
        else:
            box(o, x, y, w, h, labels[k], accent, p["focus"] == k)
    return base(v["title"], 400, H, o, note)


def sequence(v, p, col, note, timeline=False):
    items = v["items"]
    req(2 <= len(items) <= 8, "Sequence size")
    horizontal = p["layout"] == "horizontal" and len(items) <= 4
    W = 400
    o = []
    if horizontal:
        w = (W - 22 - 12 * (len(items) - 1)) / len(items)
        H = 180
        for i, it in enumerate(items):
            x = 11 + i * (w + 12)
            label = it[1]
            o.append(C(x + w / 2, 24, 12, col[i % 6]))
            o.append(T(x + w / 2, 28, it[0] if not timeline else "", 10, fill="#fff"))
            if i:
                o.append(L(x - 12, 92, x - 2, 92, arrow=True))
            box(o, x, 48, w, 116, label, col[i % 6], p["focus"] == str(it[0]))
            if timeline:
                o.append(T(x + w / 2, 27, it[0], 11, fill=INK))
    else:
        H = 20 + len(items) * 77
        for i, it in enumerate(items):
            y = 12 + i * 77
            o.append(C(31, y + 27, 15, col[i % 6]))
            o.append(T(31, y + 31, it[0] if not timeline else str(i + 1), 11, fill="#fff"))
            if i:
                o.append(L(31, y - 20, 31, y + 9, arrow=True))
            label = (str(it[0]) + "  •  " if timeline else "") + it[1]
            box(o, 58, y, 328, 57, label, col[i % 6], p["focus"] == str(it[0]))
    return base(v["title"], W, H, o, note)


def comparison(v, p, col, note):
    items = v["items"]
    req(2 <= len(items) <= 4, "Comparison size")
    o = []
    W = 400
    columns = p["layout"] == "columns" and len(items) <= 3
    w = (W - 20 - 10 * (len(items) - 1)) / len(items) if columns else 378
    h = 176 if columns else 86
    for i, it in enumerate(items):
        x = 10 + i * (w + 10) if columns else 11
        y = 12 if columns else 12 + i * (h + 9)
        box(o, x, y, w, h, it[1], col[i % 6], p["focus"] == it[0], it[2])
    return base(v["title"], W, 200 if columns else len(items) * (h + 9) + 14, o, note)


def chart(v, p, col, note):
    data = v["data"]
    req(1 <= len(data) <= 12 and all(len(d) == 2 and num(d[1]) for d in data), "Invalid data")
    req(len({d[0] for d in data}) == len(data), "Duplicate category")
    unit = string(v["unit"], 40)
    W = 400
    o = []
    vals = [d[1] for d in data]
    lo = min(0, *vals)
    hi = max(0, *vals)
    hi = hi if hi > lo else lo + 1
    if p["layout"] == "horizontal":
        H = 44 + len(data) * 37
        left = 115
        right = 357
        scale = lambda x: left + (right - left) * (x - lo) / (hi - lo)
        z = scale(0)
        o.append(L(z, 12, z, H - 22, GRID))
        for i, (name, value) in enumerate(data):
            y = 17 + i * 37
            o.extend(txtblock(left - 9, y + 10, name, 100, 11, MUTED, "end"))
            x = scale(value)
            o.append(
                R(
                    min(z, x),
                    y,
                    max(0.4, abs(x - z)),
                    19,
                    col[i % 6] if p["focus"] == name else col[0],
                    "none",
                    3,
                )
            )
            o.append(
                T(
                    x + (-5 if value < 0 else 5),
                    y + 14,
                    fmt(value),
                    11,
                    "end" if value < 0 else "start",
                )
            )
        o.append(T((left + right) / 2, H - 7, unit, 12, fill=MUTED))
    else:
        H = 285
        l = 54
        r = 386
        t = 18
        b = 226
        yy = lambda x: b - (b - t) * (x - lo) / (hi - lo)
        z = yy(0)
        for i in range(5):
            value = lo + (hi - lo) * i / 4
            y = yy(value)
            o.append(L(l, y, r, y, GRID))
            o.append(T(l - 5, y + 4, fmt(value), 10, "end", MUTED))
        step = (r - l) / len(data)
        for i, (name, value) in enumerate(data):
            x = l + (i + 0.2) * step
            y = yy(value)
            o.append(
                R(
                    x,
                    min(y, z),
                    step * 0.6,
                    max(0.5, abs(y - z)),
                    col[i % 6] if name == p["focus"] else col[0],
                    "none",
                    3,
                )
            )
            o.append(T(x + step * 0.3, y - 5 if value >= 0 else y + 13, fmt(value), 10))
            o.extend(txtblock(x + step * 0.3, b + 20, name, step - 4, 10, MUTED))
        o.append(T(10, 12, unit, 10, "start", MUTED))
    return base(v["title"], W, H, o, note)


def plot(v, p, col, note, scatter=False):
    dom = v["domain"]
    req(len(dom) == 2 and all(num(x) for x in dom) and dom[0] < dom[1], "Invalid x domain")
    a, b = dom
    axes = v["axes"]
    req(len(axes) == 2, "Axes")
    series = []
    if scatter:
        for label, pts in v["series"]:
            req(
                1 <= len(pts) <= 100
                and all(len(q) == 2 and all(num(z) for z in q) and a <= q[0] <= b for q in pts),
                "Invalid scatter points",
            )
            series.append((label, pts))
    else:
        req(1 <= len(v["curves"]) <= 5, "Curve count")
        for label, formula in v["curves"]:
            f = expr(formula)
            pts = []
            for i in range(161):
                x = a + (b - a) * i / 160
                try:
                    y = f(x=x, t=x)
                except (ValueError, OverflowError, ZeroDivisionError):
                    y = None
                pts.append([x, y])
            req(sum(y is not None for x, y in pts) > 10, "No finite curve")
            series.append((label, pts))
    ys = [y for _, pts in series for x, y in pts if y is not None]
    lo, hi = v.get("range", [min(ys), max(ys)])
    req(num(lo) and num(hi) and lo <= hi, "Invalid range")
    if lo == hi:
        lo -= 1
        hi += 1
    if lo >= 0 and lo < 0.15 * hi:
        lo = 0
    pad = (hi - lo) * 0.05
    lo -= pad if lo < 0 else 0
    hi += pad
    W = 400
    H = 300 + (len(series) - 1) // 2 * 17
    l = 60
    r = 386
    t = 24
    bottom = 225
    o = []
    X = lambda x: l + (x - a) / (b - a) * (r - l)
    Y = lambda y: bottom - (y - lo) / (hi - lo) * (bottom - t)
    for i in range(5):
        y = lo + (hi - lo) * i / 4
        py = Y(y)
        o.append(L(l, py, r, py, GRID))
        o.append(T(l - 6, py + 4, fmt(y), 10, "end", MUTED))
        x = a + (b - a) * i / 4
        px = X(x)
        o.append(L(px, t, px, bottom, GRID))
        o.append(T(px, bottom + 16, fmt(x), 10, fill=MUTED))
    o.append(L(l, bottom, r, bottom, MUTED))
    o.append(L(l, t, l, bottom, MUTED))
    o.append(T((l + r) / 2, bottom + 36, axes[0], 11, fill=MUTED))
    o.append(T(l, 13, axes[1], 11, "start", MUTED))
    for j, (label, pts) in enumerate(series):
        color = col[j % 6]
        if scatter:
            for x, y in pts:
                if lo <= y <= hi:
                    o.append(C(X(x), Y(y), 3.2, color))
        else:
            seg = []
            for x, y in pts:
                if y is None or not lo <= y <= hi:
                    if len(seg) > 1:
                        o.append(
                            P(
                                seg,
                                stroke=color,
                                **{"stroke-width": 2.8 if label == p["focus"] else 2.1},
                            )
                        )
                        seg = []
                else:
                    seg.append((X(x), Y(y)))
            if len(seg) > 1:
                o.append(
                    P(seg, stroke=color, **{"stroke-width": 2.8 if label == p["focus"] else 2.1})
                )
        xx = 16 + (j % 2) * 190
        yy = 280 + (j // 2) * 17
        o.append(L(xx, yy - 4, xx + 15, yy - 4, color, **{"stroke-width": 3}))
        o.append(T(xx + 20, yy, label, 11, "start"))
    # This renderer samples fixed numerical curves. A separate native plot option retains the LocalViz cursor.
    if v.get("native_cursor") and not scatter:
        return dict(
            viz="plot",
            title=v["title"],
            functions=[f for _, f in v["curves"]],
            labels=[s for s, _ in v["curves"]],
            domain=dom,
            x_label=axes[0],
            y_label=axes[1],
            **({"range": v["range"]} if "range" in v else {}),
            **({"caption": note} if note else {}),
        )
    return base(v["title"], W, H, o, note)


def matrix(v, p, col, note):
    vals = v["values"]
    rows = v["rows"]
    cols = v["columns"]
    req(
        1 <= len(rows) <= 9
        and 1 <= len(cols) <= 9
        and len(vals) == len(rows)
        and all(len(r) == len(cols) for r in vals),
        "Matrix shape",
    )
    req(all(num(x) for r in vals for x in r), "Matrix values")
    o = []
    W = 400
    l = 80
    size = min(55, 300 / len(cols))
    H = 55 + size * len(rows) + 20
    low = min(x for r in vals for x in r)
    high = max(x for r in vals for x in r)
    for i, name in enumerate(cols):
        o.append(T(l + (i + 0.5) * size, 28, name, 11, fill=MUTED))
    for i, row in enumerate(vals):
        o.append(T(l - 9, 43 + (i + 0.5) * size, rows[i], 11, "end", MUTED))
        for j, x in enumerate(row):
            k = (x - low) / (high - low or 1)
            rgb = tuple(round(a + (b - a) * k) for a, b in zip((235, 243, 250), (50, 103, 166)))
            fill = "#%02x%02x%02x" % rgb
            o.append(R(l + j * size, 36 + i * size, size - 3, size - 3, fill, "none", 4))
            o.append(
                T(
                    l + (j + 0.5) * size - 1,
                    36 + (i + 0.5) * size + 3,
                    fmt(x),
                    11,
                    fill="#fff" if k > 0.58 else INK,
                )
            )
    return base(v["title"], W, H, o, note)


def stack(v, p, col, note):
    items = v["data"]
    req(2 <= len(items) <= 8 and all(num(x) and x >= 0 for _, x in items), "Invalid composition")
    total = sum(x for _, x in items)
    req(total > 0, "Zero total")
    o = []
    left = 16
    for i, (name, x) in enumerate(items):
        w = 368 * x / total
        o.append(R(left, 28, max(0.1, w), 42, col[i % 6], "none", 0))
        left += w
        o.append(R(20, 88 + i * 29, 13, 13, col[i % 6], "none", 3))
        o.append(T(41, 99 + i * 29, name, 12, "start"))
        o.append(
            T(382, 99 + i * 29, f"{fmt(x)} {v['unit']}  ({x / total * 100:.1f}%)", 11, "end", MUTED)
        )
    return base(v["title"], 400, 100 + len(items) * 29, o, note)


def symbol(shape):
    """Semantic reusable glyphs. Coordinates specified by the trusted brief, not guessed by specialist."""
    kind = shape["glyph"]
    x, y = shape["at"]
    s = shape.get("size", 36)
    c = shape.get("color", "#386aa5")
    req(all(num(q) for q in (x, y, s)) and 2 <= s <= 160, "Glyph bounds")
    o = []
    if kind == "ball":
        o = [C(x, y, s, c), C(x - s * 0.25, y - s * 0.28, s * 0.19, "#ffffff", opacity=0.65)]
    elif kind == "sun":
        o = [C(x, y, s * 0.68, "#edb744")] + [
            L(
                x + s * 0.82 * math.cos(a),
                y + s * 0.82 * math.sin(a),
                x + s * math.cos(a),
                y + s * math.sin(a),
                "#bd841e",
            )
            for a in [i * math.pi / 4 for i in range(8)]
        ]
    elif kind == "tree":
        o = [
            R(x - s * 0.09, y - s * 0.05, s * 0.18, s * 0.83, "#8e6245", "none", 2),
            C(x - s * 0.28, y - s * 0.26, s * 0.48, c),
            C(x + s * 0.24, y - s * 0.32, s * 0.49, c),
            C(x, y - s * 0.58, s * 0.54, c),
        ]
    elif kind == "house":
        o = [
            R(x - s * 0.72, y - s * 0.2, s * 1.44, s * 0.95, "#f0d7b4", "#b49776", 2),
            P(
                [(x - s * 0.87, y - s * 0.2), (x, y - s * 0.95), (x + s * 0.87, y - s * 0.2)],
                "#b55447",
                "#8d4137",
                True,
            ),
            R(x - s * 0.16, y + s * 0.27, s * 0.32, s * 0.48, "#875f44", "none", 2),
        ] + [
            R(x + d * s - s * 0.16, y + s * 0.01, s * 0.32, s * 0.27, "#88bddd", "#fff", 1)
            for d in (-0.43, 0.43)
        ]
    elif kind == "battery":
        o = [
            R(x - s * 0.43, y - s * 0.65, s * 0.86, s * 1.4, "#fff", c, 4),
            R(x - s * 0.16, y - s * 0.78, s * 0.32, s * 0.13, c, "none", 1),
            R(
                x - s * 0.32,
                y + s * 0.64 - s * 1.16 * shape.get("level", 0.65),
                s * 0.64,
                s * 1.16 * shape.get("level", 0.65),
                c,
                "none",
                2,
            ),
        ]
    elif kind == "chip":
        o = [
            R(x - s * 0.65, y - s * 0.65, s * 1.3, s * 1.3, c, "#284760", 5),
            R(x - s * 0.35, y - s * 0.35, s * 0.7, s * 0.7, "#e2edf7", "none", 3),
        ]
        for i in range(5):
            a = (i - 2) * s * 0.23
            o.extend(
                [
                    L(x - s * 0.85, y + a, x - s * 0.65, y + a),
                    L(x + s * 0.65, y + a, x + s * 0.85, y + a),
                    L(x + a, y - s * 0.85, x + a, y - s * 0.65),
                    L(x + a, y + s * 0.65, x + a, y + s * 0.85),
                ]
            )
    elif kind == "gear":
        teeth = shape.get("teeth", 12)
        req(type(teeth) == int and 6 <= teeth <= 64, "Gear teeth")
        pts = []
        for i in range(teeth * 4):
            a = 2 * math.pi * i / (teeth * 4)
            r = s * (1.09 if i % 4 in (1, 2) else 0.91)
            pts.append((x + r * math.cos(a), y + r * math.sin(a)))
        o = [
            P(pts, c, "#36516b", True),
            C(x, y, s * 0.23, "#eaf0f6"),
            C(x + s * 0.46, y, s * 0.07, "#fff"),
        ]
    elif kind == "earth":
        o = [
            C(x, y, s, "#3982ba"),
            P(
                [
                    (x - s * 0.6, y - s * 0.45),
                    (x - s * 0.2, y - s * 0.67),
                    (x + s * 0.07, y - s * 0.18),
                    (x - s * 0.18, y + s * 0.13),
                    (x - s * 0.62, y - s * 0.12),
                ],
                "#64ac76",
                "none",
                True,
            ),
            P(
                [
                    (x + s * 0.3, y + s * 0.1),
                    (x + s * 0.7, y + s * 0.25),
                    (x + s * 0.4, y + s * 0.7),
                    (x + s * 0.1, y + s * 0.47),
                ],
                "#64ac76",
                "none",
                True,
            ),
        ]
    elif kind == "flower":
        o = (
            [L(x, y, x, y + s * 0.8, "#287c62")]
            + [
                C(x + s * 0.34 * math.cos(a), y + s * 0.34 * math.sin(a), s * 0.31, c)
                for a in [i * math.pi / 3 for i in range(6)]
            ]
            + [C(x, y, s * 0.2, "#efc85c")]
        )
    elif kind == "resistor":
        o = [
            L(x - s, y, x - s * 0.6, y),
            P(
                [(x - s * 0.6, y)]
                + [(x - s * 0.5 + i * s * 0.2, y + (-1) ** i * s * 0.28) for i in range(6)]
                + [(x + s * 0.6, y)],
                stroke=c,
            ),
            L(x + s * 0.6, y, x + s, y),
        ]
    elif kind == "capacitor":
        o = [
            L(x - s, y, x - s * 0.16, y),
            L(x - s * 0.16, y - s * 0.52, x - s * 0.16, y + s * 0.52, c),
            L(x + s * 0.16, y - s * 0.52, x + s * 0.16, y + s * 0.52, c),
            L(x + s * 0.16, y, x + s, y),
        ]
    elif kind == "lamp":
        o = [
            C(x, y, s, "#ffe7a0"),
            L(x - s * 0.45, y + s * 0.8, x + s * 0.45, y + s * 0.8),
            L(x - s * 0.3, y + s, x + s * 0.3, y + s),
        ]
    elif kind == "cloud":
        o = [
            C(x - s * 0.4, y, s * 0.48, "#e1eaf2"),
            C(x, y - s * 0.25, s * 0.62, "#e1eaf2"),
            C(x + s * 0.45, y, s * 0.45, "#e1eaf2"),
            R(x - s * 0.55, y - s * 0.1, s * 1.1, s * 0.45, "#e1eaf2", "none", 4),
        ]
    elif kind == "atom":
        o = [C(x, y, s, c), C(x - s * 0.23, y - s * 0.25, s * 0.2, "#fff", opacity=0.5)]
    elif kind == "person":
        o = [
            C(x, y - s * 0.65, s * 0.23, c),
            L(x, y - s * 0.4, x, y + s * 0.2, c, **{"stroke-width": 5}),
            L(x - s * 0.4, y - s * 0.13, x + s * 0.4, y - s * 0.13, c, **{"stroke-width": 4}),
            L(x, y + s * 0.2, x - s * 0.3, y + s * 0.72, c, **{"stroke-width": 4}),
            L(x, y + s * 0.2, x + s * 0.3, y + s * 0.72, c, **{"stroke-width": 4}),
        ]
    elif kind == "tank":
        o = [
            R(x - s * 0.65, y - s * 0.75, s * 1.3, s * 1.5, "#fff", c, 3),
            R(
                x - s * 0.58,
                y + s * 0.67 - s * 1.25 * shape.get("level", 0.6),
                s * 1.16,
                s * 1.25 * shape.get("level", 0.6),
                "#86c7e4",
                "none",
                1,
            ),
        ]
    elif kind == "magnet":
        o = [
            R(x - s, y - s * 0.32, s, s * 0.64, "#bd5158", "none", 2),
            R(x, y - s * 0.32, s, s * 0.64, "#386aa5", "none", 2),
            T(x - s * 0.5, y + 4, "N", 12, fill="#fff"),
            T(x + s * 0.5, y + 4, "S", 12, fill="#fff"),
        ]
    elif kind == "pendulum":
        o = [
            L(x, y, x, y + s, "#687f94", **{"stroke-width": 3}),
            C(x, y + s, 14, c),
            C(x - 4, y + s - 4, 4, "#fff", opacity=0.5),
            C(x, y, 4, "#53677a"),
        ]
    elif kind == "satellite":
        o = [
            R(x - s * 0.8, y - s * 0.65, s * 1.6, s * 1.3, "#b0c1d0", "#647b8d", 2),
            R(x - s * 2.7, y - s * 0.6, s * 1.6, s * 1.2, "#386aa5", "#fff", 1),
            R(x + s * 1.1, y - s * 0.6, s * 1.6, s * 1.2, "#386aa5", "#fff", 1),
            L(x, y - s * 0.65, x, y - s * 1.2),
        ]
    elif kind == "server":
        for i in range(3):
            o.extend(
                [
                    R(
                        x - s * 0.72,
                        y - s * 0.72 + i * s * 0.5,
                        s * 1.44,
                        s * 0.43,
                        c,
                        "#27445b",
                        3,
                    ),
                    C(x + s * 0.5, y - s * 0.505 + i * s * 0.5, s * 0.06, "#d7f0db"),
                ]
            )
    elif kind == "database":
        o = [
            R(x - s * 0.65, y - s * 0.48, s * 1.3, s * 0.95, c, "#27445b", 0),
            dict(
                type="ellipse",
                cx=x,
                cy=y - s * 0.48,
                rx=s * 0.65,
                ry=s * 0.23,
                fill="#dce8f3",
                stroke="#27445b",
            ),
            dict(
                type="ellipse",
                cx=x,
                cy=y + s * 0.47,
                rx=s * 0.65,
                ry=s * 0.23,
                fill=c,
                stroke="#27445b",
            ),
        ]
    elif kind == "solar":
        o = [R(x - s * 0.95, y - s * 0.64, s * 1.9, s * 1.28, "#386aa5", "#203f62", 2)]
        for i in (-0.48, 0, 0.48):
            o.append(L(x + i * s, y - s * 0.63, x + i * s, y + s * 0.63, "#a8c8ed"))
        for i in (-0.21, 0.21):
            o.append(L(x - s * 0.94, y + i * s, x + s * 0.94, y + i * s, "#a8c8ed"))
    elif kind == "antenna":
        o = [
            L(x, y + s * 0.72, x, y - s * 0.25, c, **{"stroke-width": 3}),
            P(
                [(x - s * 0.8, y - s * 0.65), (x, y + s * 0.08), (x + s * 0.8, y - s * 0.65)],
                "#dce8f3",
                c,
                True,
            ),
            L(x, y - s * 0.2, x + s * 0.38, y - s * 0.8, c),
            C(x + s * 0.38, y - s * 0.8, s * 0.08, c),
            L(x - s * 0.4, y + s * 0.72, x + s * 0.4, y + s * 0.72, c),
        ]
    elif kind == "robot":
        o = [
            R(x - s * 0.72, y - s * 0.65, s * 1.44, s * 1.28, c, "#315269", 5),
            C(x - s * 0.3, y - s * 0.15, s * 0.1, "#fff"),
            C(x + s * 0.3, y - s * 0.15, s * 0.1, "#fff"),
            R(x - s * 0.9, y + s * 0.18, s * 0.24, s * 0.66, "#53677a", "none", 3),
            R(x + s * 0.66, y + s * 0.18, s * 0.24, s * 0.66, "#53677a", "none", 3),
            L(x, y - s * 0.65, x, y - s * 0.93, c),
            C(x, y - s * 0.93, s * 0.09, c),
        ]
    elif kind == "drop":
        o = [
            {
                "type": "path",
                "d": f"M{x} {y - s} Q{x + s} {y + 0.2 * s} {x + 0.45 * s} {y + 0.68 * s} Q{x} {y + s} {x - 0.45 * s} {y + 0.68 * s} Q{x - s} {y + 0.2 * s} {x} {y - s}Z",
                "fill": c,
                "stroke": "none",
            },
            C(x - s * 0.19, y + s * 0.22, s * 0.12, "#fff", opacity=0.5),
        ]
    elif kind == "leaf":
        o = [
            {
                "type": "path",
                "d": f"M{x - s * 0.7} {y + s * 0.65} Q{x - s * 0.6} {y - s} {x + s * 0.75} {y - s * 0.6} Q{x + s * 0.6} {y + s * 0.8} {x - s * 0.7} {y + s * 0.65}Z",
                "fill": c,
                "stroke": "none",
            },
            L(x - s * 0.7, y + s * 0.65, x + s * 0.55, y - s * 0.45, "#e2efe2"),
        ]
    elif kind == "mountain":
        o = [
            P([(x - s, y + s * 0.7), (x, y - s * 0.8), (x + s, y + s * 0.7)], c, "#667d87", True),
            P(
                [
                    (x - s * 0.28, y - s * 0.38),
                    (x, y - s * 0.8),
                    (x + s * 0.28, y - s * 0.38),
                    (x, y - s * 0.5),
                ],
                "#fff",
                "none",
                True,
            ),
        ]
    elif kind == "factory":
        o = [
            R(x - s * 0.9, y - s * 0.15, s * 1.8, s * 0.92, c, "#526d7e", 2),
            P(
                [
                    (x - s * 0.9, y - s * 0.15),
                    (x - s * 0.46, y - s * 0.62),
                    (x - s * 0.46, y - s * 0.15),
                    (x, y - s * 0.62),
                    (x, y - s * 0.15),
                    (x + s * 0.45, y - s * 0.62),
                    (x + s * 0.45, y - s * 0.15),
                ],
                c,
                "#526d7e",
                True,
            ),
            R(x + s * 0.55, y - s * 0.9, s * 0.25, s * 0.76, "#8799a6", "none", 1),
        ]
    elif kind == "motor":
        o = [
            R(x - s * 0.76, y - s * 0.58, s * 1.52, s * 1.16, c, "#27445b", 6),
            C(x, y, s * 0.39, "#dce8f3"),
            L(x + s * 0.76, y, x + s * 1.05, y, "#53677a", **{"stroke-width": 5}),
            T(x, y + 5, "M", 13),
        ]
    elif kind == "flask":
        o = [
            {
                "type": "path",
                "d": f"M{x - s * 0.24} {y - s * 0.85} H{x + s * 0.24} V{y - s * 0.15} L{x + s * 0.68} {y + s * 0.65} Q{x + s * 0.7} {y + s * 0.8} {x + s * 0.45} {y + s * 0.8} H{x - s * 0.45} Q{x - s * 0.7} {y + s * 0.8} {x - s * 0.68} {y + s * 0.65} L{x - s * 0.24} {y - s * 0.15}Z",
                "fill": "#fff",
                "stroke": "#547489",
                "stroke-width": 2,
            },
            P(
                [
                    (x - s * 0.5, y + s * 0.32),
                    (x + s * 0.5, y + s * 0.32),
                    (x + s * 0.62, y + s * 0.65),
                    (x - s * 0.62, y + s * 0.65),
                ],
                c,
                "none",
                True,
            ),
        ]
    elif kind == "testtube":
        o = [
            R(x - s * 0.24, y - s * 0.85, s * 0.48, s * 1.65, "#fff", "#547489", 10),
            R(x - s * 0.18, y + s * 0.1, s * 0.36, s * 0.61, c, "none", 8),
        ]
    elif kind == "clock":
        o = [
            C(x, y, s, c),
            C(x, y, s * 0.84, "#fff"),
            L(x, y, x, y - s * 0.53, c, **{"stroke-width": 3}),
            L(x, y, x + s * 0.42, y + s * 0.14, c, **{"stroke-width": 2}),
            C(x, y, 3, c),
        ]
    elif kind == "book":
        o = [
            R(x - s * 0.75, y - s * 0.58, s * 1.5, s * 1.16, c, "none", 3),
            R(x - s * 0.65, y - s * 0.49, s * 0.62, s * 0.98, "#fff", "none", 1),
            R(x + s * 0.03, y - s * 0.49, s * 0.62, s * 0.98, "#fff", "none", 1),
            L(x, y - s * 0.5, x, y + s * 0.5),
        ]
    else:
        raise ValueError("Unknown glyph " + kind)
    return o


def scene(v, p, col, note):
    W, H = v.get("size", [400, 260])
    o = []
    ids = set()
    shapes = v.get("shapes", [])
    req(len(shapes) <= 24, "Too many glyphs")
    for prim in v.get("primitives", []):
        typ = prim["type"]
        req(
            typ
            in [
                "rect",
                "circle",
                "line",
                "arrow",
                "ellipse",
                "polygon",
                "polyline",
                "text",
                "path",
                "group",
            ],
            "Unsupported primitive",
        )
        o.append(copy.deepcopy(prim))
    for i, s in enumerate(shapes):
        key = s["id"]
        req(key not in ids, "Duplicate glyph")
        ids.add(key)
        x, y = s["at"]
        req(0 < x < W and 0 < y < H, "Glyph out of scene")
        glyph = copy.deepcopy(s)
        glyph.setdefault("color", col[i % 6])
        obj = symbol(glyph)
        if p["focus"] == key:
            o.append(C(x, y, s.get("size", 36) * 1.15, "#e2ecf8"))
        o.append({"type": "group", "id": key, "children": obj})
        if s.get("label"):
            o.append(T(x, y + s.get("size", 36) * 1.18 + 13, s["label"], 11))
    tracks = []
    for tr in v.get("tracks", []):
        target = tr["target"]
        req(target in ids, "Unknown moving glyph")
        kind = tr["kind"]
        duration = v["duration"]
        req(num(duration) and 0.2 <= duration <= 60, "Animation duration")
        s = next(s for s in shapes if s["id"] == target)
        x, y = s["at"]
        frames = []
        if kind == "rotate":
            f = expr(tr["angle"], ("t",))
            frames = [
                [duration * i / 60, f"rotate({f(t=duration * i / 60):.4f} {x} {y})"]
                for i in range(61)
            ]
        elif kind == "translate":
            fx = expr(tr["dx"], ("t",))
            fy = expr(tr["dy"], ("t",))
            frames = [
                [
                    duration * i / 60,
                    f"translate({fx(t=duration * i / 60):.4f} {fy(t=duration * i / 60):.4f})",
                ]
                for i in range(61)
            ]
        else:
            raise ValueError("Unknown motion")
        tracks.append(dict(target=target, attr="transform", frames=frames))
    kwargs = (
        dict(duration=v["duration"], loop=v.get("loop", True), animations=tracks) if tracks else {}
    )
    return base(v["title"], W, H, o, note, **kwargs)


def surface(v, p, col, note):
    f = expr(v["formula"])
    a, b = v["x_domain"]
    c, d = v["y_domain"]
    req(a < b and c < d, "Surface domain")
    samples = []
    for i in range(13):
        for j in range(13):
            x = a + (b - a) * i / 12
            y = c + (d - c) * j / 12
            samples.append(f(x=x, y=y))
    lo = min(samples)
    hi = max(samples)
    mid = (lo + hi) / 2
    span = max(hi - lo, 0.001)
    o = []

    def point(i, j):
        x = a + (b - a) * i / 12
        y = c + (d - c) * j / 12
        z = f(x=x, y=y)
        return (200 + (i - j) * 12, 157 + (i + j - 12) * 5 - (z - mid) / span * 120)

    for i in range(13):
        o.append(P([point(i, j) for j in range(13)], stroke=col[0], **{"stroke-width": 1.2}))
    for j in range(13):
        o.append(P([point(i, j) for i in range(13)], stroke=col[1], **{"stroke-width": 1.1}))
    o.extend(
        [
            T(28, 253, f"x: {fmt(a)} to {fmt(b)}", 11, "start"),
            T(372, 253, f"y: {fmt(c)} to {fmt(d)}", 11, "end"),
            T(200, 20, "z = " + v["formula"], 12),
        ]
    )
    return base(
        v["title"],
        400,
        268,
        o,
        note + " • Isometric projection; fixed camera."
        if note
        else "Isometric projection; fixed camera.",
    )


def focus_ids(view):
    k = view["kind"]
    a = ["none"]
    if k == "graph":
        a += [x[0] for x in view["nodes"]]
    elif k in ("sequence", "timeline", "comparison"):
        a += [str(x[0]) for x in view["items"]]
    elif k in ("bar", "stack"):
        a += [str(x[0]) for x in view["data"]]
    elif k == "plot":
        a += [x[0] for x in view["curves"]]
    elif k == "scatter":
        a += [x[0] for x in view["series"]]
    elif k in ("scene", "motion"):
        a += [s["id"] for s in view.get("shapes", [])]
    return a


def validate_design(brief, design):
    req(isinstance(design, dict) and set(design) == {"panels"}, "Bad design keys")
    panels = design["panels"]
    req(isinstance(panels, list) and len(panels) <= 2, "Panel count")
    req(bool(panels) == bool(brief["views"]) or not panels, "Invalid panels")
    seen = set()
    for p in panels:
        req(
            isinstance(p, dict) and set(p) == {"view", "layout", "focus", "palette", "annotation"},
            "Panel keys",
        )
        key = p["view"]
        req(key in brief["views"] and key not in seen, "Unknown/repeated view")
        seen.add(key)
        v = brief["views"][key]
        req(p["layout"] in LAYOUTS[v["kind"]], "Invalid layout")
        req(p["focus"] in focus_ids(v), "Unknown focus")
        req(p["palette"] in PALETTES, "Invalid palette")
        req(p["annotation"] in ("note", "none"), "Invalid annotation")
    return True


def compile_design(brief, design):
    validate_design(brief, design)
    out = []
    for p in design["panels"]:
        v = brief["views"][p["view"]]
        k = v["kind"]
        col = PALETTES[p["palette"]]
        note = " • ".join(
            x
            for x in [
                brief.get("required_note", ""),
                v.get("required_note", ""),
                v.get("note", "") if p["annotation"] == "note" else "",
            ]
            if x
        )
        string(v["title"], 100)
        fun = {
            "graph": graph,
            "sequence": sequence,
            "timeline": lambda *a: sequence(*a, timeline=True),
            "comparison": comparison,
            "bar": chart,
            "plot": plot,
            "scatter": lambda *a: plot(*a, scatter=True),
            "matrix": matrix,
            "stack": stack,
            "scene": scene,
            "motion": scene,
            "surface": surface,
        }[k]
        spec = fun(v, p, col, note)

        # Rendering budget of the existing LocalViz engine.
        def count(o):
            return sum(1 + count(q.get("children", [])) for q in o)

        req(count(spec.get("objects", [])) <= 240, "Scene object budget")
        json.dumps(spec, allow_nan=False)
        out.append(spec)
    return out


# Additional reusable capabilities: semantic composition, algorithm traces, interactive RC.
LAYOUTS.update(composition=["landscape", "grid", "row"], trace=["steps", "animate"], rc=["normal"])
SYSTEM = SYSTEM.replace(
    "comparison columns or rows.",
    'comparison columns or rows; composition landscape, grid or row; trace steps or animate; rc normal. For composition, add "placement":[["object_id","slot_id"],...] to the panel, assigning every object once to an allowed unique slot while honoring relations. For non-composition panels do not add placement.',
)


def composition(v, p, col, note):
    W, H = 400, 270
    layout = p["layout"]
    objs = v["objects"]
    slots = v["slots"]
    placement = dict(p["placement"])
    o = []
    req(1 <= len(objs) <= 8 and len(placement) == len(objs), "Invalid composition size")
    ids = [a["id"] for a in objs]
    req(
        set(placement) == set(ids) and len(set(placement.values())) == len(ids),
        "Composition requires distinct slots",
    )
    req(all(placement[o["id"]] in o["allowed_slots"] for o in objs), "Disallowed slot")
    # Slots are abstract row/column addresses, not SVG coordinates.
    slotmap = {s["id"]: (s["column"], s["row"]) for s in slots}
    req(all(k in slotmap for k in placement.values()), "Unknown slot")
    for a, relation, b in v.get("relations", []):
        x, y = slotmap[placement[a]]
        X, Y = slotmap[placement[b]]
        req(
            {"left": x < X, "right": x > X, "above": y < Y, "below": y > Y}[relation],
            "Placement violates relationship",
        )
    if layout == "landscape":
        o.extend([R(0, 0, W, 185, "#d7eaf6", "none", 0), R(0, 185, W, 85, "#91ba80", "none", 0)])
        X = lambda c: 65 + c * 135
        Y = lambda r: [45, 140, 225][r]
    elif layout == "row":
        X = lambda c: 65 + c * 135
        Y = lambda r: 112
    else:
        X = lambda c: 65 + c * 135
        Y = lambda r: 47 + r * 85
    if layout == "row":
        req(len({slotmap[x][1] for x in placement.values()}) == 1, "Row layout requires same row")
    for a, b in v.get("connections", []):
        req(a in placement and b in placement and a != b, "Invalid composition connection")
        ac, ar = slotmap[placement[a]]
        bc, br = slotmap[placement[b]]
        x, y = X(ac), Y(ar)
        xx, yy = X(bc), Y(br)
        dist = math.hypot(xx - x, yy - y)
        pad = 37
        req(dist > 2 * pad, "Objects too close for connection")
        dx, dy = (xx - x) / dist, (yy - y) / dist
        o.append(L(x + pad * dx, y + pad * dy, xx - pad * dx, yy - pad * dy, arrow=True))
    for i, obj in enumerate(objs):
        c, r = slotmap[placement[obj["id"]]]
        x, y = X(c), Y(r)
        scale = obj.get("scale", "medium")
        s = {"small": 21, "medium": 32, "large": 48}[scale]
        g = dict(
            glyph=obj["glyph"], id=obj["id"], at=[x, y], size=s, color=obj.get("color", col[i % 6])
        )
        if obj["glyph"] == "house" and layout == "landscape":
            g["size"] = 56
            g["at"][1] = 143
        if obj["glyph"] == "tree" and layout == "landscape":
            g["size"] = 54
            g["at"][1] = 142
        if obj["glyph"] == "flower" and layout == "landscape":
            g["size"] = 13
        if p["focus"] == obj["id"]:
            o.append(C(x, y, s * 1.22, "#d5e5f4"))
        o.extend(symbol(g))
        if obj.get("label") and layout != "landscape":
            o.extend(txtblock(x, y + s * 1.1 + 16, obj["label"], 115, 11))
    return base(v["title"], W, H, o, note)


def trace(v, p, col, note):
    frames = v["frames"]
    req(2 <= len(frames) <= 9, "Trace length")
    n = len(frames[0]["values"])
    req(2 <= n <= 8 and all(len(f["values"]) == n for f in frames), "Trace width")
    o = []
    W = 400
    w = min(48, 344 / n)
    l = (W - n * w) / 2
    h = 72
    animated = p["layout"] == "animate"
    tracks = []

    def row(f, i, y):
        z = []
        z.append(T(12, y + 11, f["label"], 11, "start", MUTED))
        for j, value in enumerate(f["values"]):
            x = l + j * w
            high = j in f.get("active", [])
            z.append(
                R(
                    x + 1,
                    y + 18,
                    w - 3,
                    35,
                    "#dcebf7" if high else "#fff",
                    col[1] if high else GRID,
                    5,
                )
            )
            z.append(T(x + w / 2, y + 41, value, 13))
        return z

    if not animated:
        for i, f in enumerate(frames):
            o.extend(row(f, i, 10 + i * h))
        return base(v["title"], W, 20 + len(frames) * h, o, note)
    duration = len(frames) * 1.05
    for i, f in enumerate(frames):
        gid = "frame" + str(i)
        o.append(dict(type="group", id=gid, opacity=1 if i == 0 else 0, children=row(f, i, 38)))
        start = i * 1.05
        end = (i + 1) * 1.05
        keys = []
        if i > 0:
            keys.extend([[0, 0], [max(0, start - 0.001), 0], [start, 1]])
        else:
            keys.append([0, 1])
        if i < len(frames) - 1:
            keys.extend([[end - 0.001, 1], [end, 0], [duration, 0]])
        else:
            keys.append([duration, 1])
        tracks.append(dict(target=gid, attr="opacity", frames=keys))
    o.append(T(200, 143, "Play or scrub through states", 12, fill=MUTED))
    return base(v["title"], W, 168, o, note, duration=duration, loop=False, animations=tracks)


# Wrap the earlier functions to retain backwards compatibility.
_old_validate = validate_design
_old_compile = compile_design
_old_focus = focus_ids


def focus_ids(view):
    if view["kind"] == "composition":
        return ["none"] + [x["id"] for x in view["objects"]]
    return _old_focus(view)


def validate_design(brief, design):
    req(isinstance(design, dict) and set(design) == {"panels"}, "Bad design keys")
    panels = design["panels"]
    req(isinstance(panels, list) and len(panels) <= 2, "Panel count")
    seen = set()
    for p in panels:
        req(
            isinstance(p, dict) and p.get("view") in brief["views"] and p["view"] not in seen,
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
        req(p["layout"] in LAYOUTS[v["kind"]], "Invalid layout")
        req(p["focus"] in focus_ids(v), "Unknown focus")
        req(p["palette"] in PALETTES and p["annotation"] in ("note", "none"), "Design options")
        if iscomp:
            req(
                isinstance(p["placement"], list)
                and all(
                    isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x)
                    for x in p["placement"]
                )
                and len(p["placement"]) == len(dict(p["placement"])),
                "Invalid placement",
            )
    return True


def compile_design(brief, design):
    validate_design(brief, design)
    out = []
    for p in design["panels"]:
        v = brief["views"][p["view"]]
        k = v["kind"]
        col = PALETTES[p["palette"]]
        note = " • ".join(
            x
            for x in [
                brief.get("required_note", ""),
                v.get("required_note", ""),
                v.get("note", "") if p["annotation"] == "note" else "",
            ]
            if x
        )
        if k == "composition":
            spec = composition(v, p, col, note)
        elif k == "trace":
            spec = trace(v, p, col, note)
        elif k == "rc":
            req(
                0.1 <= v["r_kohm"] <= 1000
                and 0.1 <= v["c_uf"] <= 10000
                and 0.1 <= v["voltage"] <= 48,
                "RC control range",
            )
            spec = dict(
                viz="rc",
                title=v["title"],
                r_kohm=v["r_kohm"],
                c_uf=v["c_uf"],
                voltage=v["voltage"],
                caption=note,
            )
        else:
            spec = _old_compile(brief, {"panels": [p]})[0]

        def count(o):
            return sum(1 + count(q.get("children", [])) for q in o)

        req(count(spec.get("objects", [])) <= 240, "Scene object budget")
        json.dumps(spec, allow_nan=False)
        out.append(spec)
    return out
