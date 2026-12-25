"""Independent corpus audit: split isolation, recomputation, basic numerical invariants.
No claim of comprehensive factual or visual-quality verification.
"""

import json
import math
import re

from youai.localviz.legacy_compiler import expr


def require(c, m):
    if not c:
        raise AssertionError(m)


def close(a, b, tol=1e-5):
    return math.isclose(a, b, abs_tol=tol, rel_tol=tol)


def invariants(c):
    f = c["family"]
    views = c["brief"]["views"]
    q = c["brief"]["request"]
    k = 0
    # Independently recompute from user-supplied values, not from compiler layout.
    if f == "electrical/rc-transient":
        m = re.search(r"for a ([\d.]+) V supply and a time constant of ([\d.]+) s", q)
        v, t = map(float, m.groups())
        curves = views["main"]["curves"]
        fn = {n: expr(e) for n, e in curves}
        for x in (0, t, 3 * t, 5 * t):
            require(close(fn["Charging"](x=x), v * (1 - math.exp(-x / t))), "Charging equation")
            require(close(fn["Discharging"](x=x), v * math.exp(-x / t)), "Discharging equation")
            k += 2
    if f == "electrical/rc-interactive":
        m = re.search(r"with ([\d.]+) kΩ, ([\d.]+) µF and ([\d.]+) V", q)
        r, cap, v = map(float, m.groups())
        s = views["interactive"]
        require([r, cap, v] == [s["r_kohm"], s["c_uf"], s["voltage"]], "RC input mismatch")
        k += 3
    if f == "math/sine-cosine":
        m = re.search(
            r"amplitude ([\d.]+), angular frequency ([\d.]+) rad/s and phase ([\d.]+) rad", q
        )
        a, w, phase = map(float, m.groups())
        v = views["main"]
        require(close(v["domain"][1], 2 * math.pi / w), "Period")
        k += 1
        for n, e in v["curves"]:
            func = math.sin if n == "Sine" else math.cos
            for t in (0, 0.25, 0.5, 0.75, 1):
                x = t * 2 * math.pi / w
                require(close(expr(e)(x=x), a * func(w * x + phase)), "Trig curve")
                k += 1
    if f == "math/derivative":
        curves = views["main"]["curves"]
        F = expr(curves[0][1])
        D = expr(curves[1][1])
        h = 1e-5
        for x in [-2, -1, 0, 1, 2]:
            require(close((F(x=x + h) - F(x=x - h)) / (2 * h), D(x=x)), "Derivative mismatch")
            k += 1
    if f == "physics/projectile-path":
        m = re.search(r"at ([\d.]+) m/s and ([\d.]+)°", q)
        u, a = map(float, m.groups())
        theta = math.radians(a)
        R = u * u * math.sin(2 * theta) / 9.81
        v = views["main"]
        require(close(v["domain"][1], R), "Projectile range")
        fn = expr(v["curves"][0][1])
        require(close(fn(x=0), 0) and close(fn(x=R), 0), "Projectile ends")
        require(close(fn(x=R / 2), u * u * math.sin(theta) ** 2 / (2 * 9.81)), "Projectile maximum")
        k += 3
    if f == "mechanical/spring-energy":
        v = views["main"]
        fns = [expr(e) for n, e in v["curves"]]
        for x in (0, v["domain"][1] / 8, v["domain"][1] / 4):
            require(close(fns[0](x=x) + fns[1](x=x), fns[2](x=x)), "Energy not conserved")
            k += 1
    if f == "chemistry/acid-speciation":
        pka, total = map(
            float, re.search(r"pKa ([\d.]+) and total concentration ([\d.]+)", q).groups()
        )
        a, b = [expr(e) for n, e in views["main"]["curves"]]
        require(close(a(x=pka), total / 2) and close(b(x=pka), total / 2), "Acid equivalence")
        for x in (pka - 1, pka, pka + 1):
            require(close(a(x=x) + b(x=x), total), "Mass balance")
            k += 1
    if f == "statistics/binomial":
        n, p = re.search(r"in (\d+) independent trials with probability ([\d.]+)", q).groups()
        n = int(n)
        p = float(p.rstrip("."))
        data = views["distribution"]["data"]
        require(len(data) == n + 1, "Binomial support")
        require(close(sum(v for _, v in data), 1), "PMF total")
        for label, value in data:
            require(
                close(
                    value, math.comb(n, int(label)) * p ** int(label) * (1 - p) ** (n - int(label))
                ),
                "PMF value",
            )
            k += 1
    if f == "algorithms/knapsack-table":
        weights, values, cap = re.search(
            r"weights (\[.*?\]), values (\[.*?\]), capacity (\d+)", q
        ).groups()
        weights = json.loads(weights)
        values = json.loads(values)
        cap = int(cap)
        table = views["table"]["values"]
        for i, row in enumerate(table):
            for j, v in enumerate(row):
                best = max(
                    (
                        sum(values[t] for t in range(i) if mask >> t & 1)
                        for mask in range(1 << i)
                        if sum(weights[t] for t in range(i) if mask >> t & 1) <= j
                    ),
                    default=0,
                )
                require(v == best, "Knapsack DP value")
                k += 1
    if f == "statistics/confusion-matrix":
        tp, tn, fp, fn = map(int, re.search(r"TP=(\d+), TN=(\d+), FP=(\d+), FN=(\d+)", q).groups())
        require(views["matrix"]["values"] == [[tp, fn], [fp, tn]], "Confusion matrix orientation")
        met = dict(views["metrics"]["data"])
        require(
            close(met["Precision"], 100 * tp / (tp + fp), 0.001)
            and close(met["Recall"], 100 * tp / (tp + fn), 0.001),
            "Precision/recall",
        )
        k += 3
    if f in ("algorithms/insertion-sort-trace", "algorithms/selection-sort-trace"):
        arr = json.loads(re.search(r"on (\[.*?\])", q).group(1))
        fs = views["trace"]["frames"]
        require(fs[0]["values"] == arr and fs[-1]["values"] == sorted(arr), "Sort initial/final")
        for j, fr in enumerate(fs):
            require(sorted(fr["values"]) == sorted(arr), "Sorting lost value")
            require(fr["values"][: j + 1] == sorted(fr["values"][: j + 1]), "Sorted prefix")
            k += 2
    if f == "algorithms/binary-search-trace":
        t, a = re.search(r"for (\d+) in (\[.*?\])", q).groups()
        t = int(t)
        a = json.loads(a)
        fs = views["trace"]["frames"]
        require(fs[-1]["label"] == ("Found" if t in a else "Not found"), "Search result")
        left = 0
        r = len(a) - 1
        for fr in fs[:-1]:
            m = (left + r) // 2
            require(fr["active"] == [m] and fr["values"] == a, "Search step")
            k += 1
            if a[m] == t:
                break
            if a[m] < t:
                left = m + 1
            else:
                r = m - 1
    if f == "mechanical/external-gears":
        a, b, rpm = map(
            float, re.search(r"with (\d+) and (\d+) teeth, input speed (\d+)", q).groups()
        )
        tracks = views["motion"]["tracks"]
        da = expr(tracks[0]["angle"], ("t",))
        db = expr(tracks[1]["angle"], ("t",))
        require(close(da(t=1), rpm * 6) and close(db(t=1), -rpm * 6 * a / b), "Gear relation")
        k += 2
    if f == "physics/elastic-bounce":
        v = views["motion"]
        f = expr(v["tracks"][0]["dy"], ("t",))
        dur = v["duration"]
        require(
            abs(f(t=0)) < 1e-5 and abs(f(t=dur)) < 0.001 and f(t=dur / 2) < -124,
            "Bounce contact and height",
        )
        k += 3
    if f == "space/circular-orbit":
        v = views["motion"]
        d = v["duration"]
        fx = expr(v["tracks"][0]["dx"], ("t",))
        fy = expr(v["tracks"][0]["dy"], ("t",))
        for i in range(9):
            t = d * i / 8
            require(close(math.hypot(fx(t=t) + 96, fy(t=t)), 96), "Circular path radius")
            k += 1
    if f == "networking/bandwidth-delay":
        mbps, ms = map(float, re.search(r"of a ([\d.]+) Mbit/s link with ([\d.]+) ms", q).groups())
        value = float(
            next(
                o["text"]
                for o in views["visual"]["primitives"]
                if o.get("text", "").endswith("kB in flight")
            ).split()[0]
        )
        require(close(value, mbps * ms / 8, 0.01), "Bandwidth delay units")
        k += 1
    if f == "electrical/voltage-divider-circuit":
        r1, r2, v = map(
            float, re.search(r"with (\d+) Ω and (\d+) Ω resistors and ([\d.]+) V", q).groups()
        )
        output = [
            o["text"]
            for o in views["visual"]["primitives"]
            if o["type"] == "text" and o["text"].startswith("Vout")
        ][0]
        z = float(output.split("=")[1].split()[0])
        require(close(z, v * r2 / (r1 + r2), 0.015), "Divider output")
        k += 1
    return k
