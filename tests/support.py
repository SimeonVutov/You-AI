from pathlib import Path

from youai.config import build, read
from youai.models import Models

ROOT = Path(__file__).resolve().parents[1]


def fixture():
    return Models(read(ROOT / "config/deployments/demo.toml"))


def profile(name="general"):
    path = (
        ROOT / "config/profiles/general.toml"
        if name == "general"
        else ROOT / f"examples/{name}.toml"
    )
    return read(path)


def graph(nodes, output, *, registry=None, limits=None):
    spec = {
        "schema": 1,
        "entry": "main@1",
        "limits": limits or {},
        "pipelines": {
            "main@1": {"inputs": {"text": "text"}, "nodes": nodes, "outputs": {"text": output}}
        },
    }
    return build(spec, fixture(), registry).engine


def step(op="text.normalize@1", ref="input.text", **options):
    return {"use": op, "in": {"text": ref}, **options}
