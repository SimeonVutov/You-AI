"""Generate a standalone visual preview through the actual demo profile."""

import argparse
import asyncio
import json
from pathlib import Path

from youai.artifacts import page
from youai.config import build, read
from youai.models import Models

ROOT = Path(__file__).resolve().parents[1]
GUIDE = {
    "rc": "Pin the time axis, then increase resistance. Compare the voltage and charging current at the same instant.",
    "map": "Drag the coastline or zoom out to the world. Toggle the line to compare the two coordinates.",
    "matrix": "Advance one row at a time. At capacity 3, which combination gives the highest value?",
    "motion": "Start playback and slow it down. Scrub to the quarter orbit and watch the satellite’s position.",
    "surface": "Rotate the saddle. The two perpendicular cross sections bend in opposite directions.",
    "plot": "Hide a curve, zoom in and move the cursor. Where do the derivative and the function intersect?",
    "exchange": "Step through the three messages. Watch which endpoint sends each acknowledgment.",
    "trace": "Drag the step control. The highlighted midpoint moves as the search interval narrows.",
}
HEADER = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>You-AI · Visual lab</title>
<style>
*{box-sizing:border-box}
body{margin:0;color:#163548;background:#f2f6f7;font:16px/1.5 system-ui,sans-serif}
main{width:min(980px,96%);margin:3vh auto;padding:clamp(10px,2vw,24px)}
header{padding:clamp(21px,4vw,36px);background:#102e3c;color:#f1fffb;border-radius:20px}
small{font-size:12px;letter-spacing:2px;color:#8ce4c1;font-weight:700}
h1{font-size:clamp(28px,5vw,39px);line-height:1.1;margin:12px 0;letter-spacing:-1px}
header p{max-width:620px;margin:0;color:#c6dbe2}
section{display:grid;grid-template-columns: minmax(0,1fr) minmax(0,2fr);gap:22px;margin-top:22px}
aside{padding:10px 0}label{font-weight:700}
select{font:inherit;padding:12px;border:1px solid #97b1b8;border-radius:10px;width:100%;margin-top:8px;color:#163548;background:white}
iframe{width:100%;border:0;background:white;min-height:820px;border-radius:14px}
p#hint{font-size:16px;color:#18554f}
footer{color:#526a77;font-size:13px;border-top:1px solid #cad9dd;padding:12px 0}
@media(max-width:670px){section{display:block}iframe{min-height:900px}aside{padding:0}}
</style>
<main><header><small>YOU-AI &nbsp; / &nbsp; LOCALVIZ</small>
<h1>Explore the explanation</h1>
<p>Try 16 LocalViz v2 examples and an offline map. Every control runs locally. These examples use reference layouts and need no model.</p></header>
<section><aside><label>Choose an experiment<select id="choose"></select></label>
<p id="hint"></p><footer>Change the view as often as you like. Switching examples resets the controls.</footer></aside>
<iframe sandbox="allow-scripts" title="Interactive example"></iframe></section></main>
"""
FOOTER = """<script>
const examples=JSON.parse(document.getElementById('examples').textContent);
const select=document.getElementById('choose');
for(const row of examples) select.add(new Option(row.name,row.name));
select.onchange=()=>{
    const row=examples[select.selectedIndex];
    document.getElementById('hint').textContent=row.guide;
    document.querySelector('iframe').srcdoc=row.content;
};
select.onchange();
</script></html>
"""


async def generate():
    app = build(
        read(ROOT / "config/profiles/general.toml"),
        Models(read(ROOT / "config/deployments/demo.toml")),
    )
    cases = json.loads((ROOT / "examples/visuals.json").read_text())
    queries = {case["kind"]: "/visual " + json.dumps([case]) for case in cases}
    queries["map"] = "/map Delft=52.01,4.36; Sofia=42.70,23.32"
    cards = []
    for kind in dict.fromkeys([*GUIDE, *queries]):
        events = []
        await app.engine.run(app.entry, {"text": queries[kind], "history": []}, events.append)
        (item,) = [e["artifact"] for e in events if e["event"] == "artifact.ready"]
        cards.append(
            dict(
                name="RC circuit" if kind == "rc" else kind.title(),
                guide=GUIDE.get(
                    kind,
                    "Inspect the values or magnify the diagram. Restore defaults to start over.",
                ),
                content=page(item).decode(),
            )
        )
    payload = json.dumps(cards, ensure_ascii=False).replace("<", r"\u003c")
    return (
        HEADER + '<script type="application/json" id="examples">' + payload + "</script>" + FOOTER
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8") as file:
        file.write(asyncio.run(generate()))
