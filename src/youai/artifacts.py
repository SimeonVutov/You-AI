"""Versioned outputs travel outside model messages. Only trusted renderers produce HTML."""

import base64
import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path

from .contracts import RunError

LIMIT = 650_000
PREFIX = "/you-ai/artifacts/"
LINK = re.compile(r"\[Open interactive visual\]\(/you-ai/artifacts/[0-9a-f]{32}\)")
ASSETS = Path(__file__).with_name("localviz")
RENDERERS = {
    "localviz@2": ("scene", "plot", "mesh", "bars", "points", "rc"),
    "atlas@1": ("map",),
}


def serialize(item):
    if not isinstance(item, dict) or set(item) != {"type", "spec"}:
        raise RunError("Invalid artifact")
    kind, spec = item["type"], item["spec"]
    if (
        not isinstance(kind, str)
        or not isinstance(spec, dict)
        or spec.get("viz") not in RENDERERS.get(kind, ())
        or not isinstance(spec.get("title"), str)
    ):
        raise RunError("Unsupported artifact")
    raw = json.dumps(item, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(raw) > LIMIT:
        raise RunError("Artifact exceeds size budget")
    return raw


class Store:
    def __init__(self, directory=None):
        data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        self.root = Path(
            directory or os.environ.get("YOU_AI_ARTIFACTS") or data / "you-ai/artifacts"
        ).expanduser()

    def save(self, item, *, html=False):
        raw = page(item) if html else serialize(item)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.root / (uuid.uuid4().hex + (".html" if html else ".json"))
        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as out:
            try:
                out.write(raw)
                out.close()
                os.replace(out.name, path)
            finally:
                Path(out.name).unlink(missing_ok=True)
        return path

    def load(self, key):
        if not re.fullmatch("[0-9a-f]{32}", key):
            raise RunError("Invalid artifact ID")
        path = self.root / (key + ".json")
        if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
            raise RunError("Missing or oversized artifact")
        return page(json.loads(path.read_bytes()))


def page(item):
    # Only the bundled script is executable. Treat even local saved JSON as data.
    raw = (
        serialize(item)
        .decode()
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    script = (ASSETS / "renderer.js").read_text()
    if item["type"] == "atlas@1":
        script = "const land=" + (ASSETS / "land.json").read_text() + ";\n" + script
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    return f"""<!doctype html>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>You-AI · Interactive visual</title>
<style>
:root{{color-scheme:light dark;font:14px/1.45 system-ui,sans-serif}}
body{{margin:0 auto;max-width:900px;color:CanvasText;background:Canvas}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere}}
button,input{{font:inherit;accent-color:#008779}}
button{{cursor:pointer;min-height:34px}}
.localviz svg{{border-radius:8px}}
</style>
<body><main></main><script type="application/json" id="artifact">{raw}</script>
<script>{script}</script></body>""".encode()


class Anchors:
    """Insert one link per paragraph, including when delimiters span SSE chunks."""

    def __init__(self):
        self.pending = []
        self.line = ""
        self.fence = None

    def add(self, key):
        self.pending.append(f"[Open interactive visual]({PREFIX}{key})")

    def feed(self, text):
        if not self.pending:
            return text
        pieces = []
        for part in text.splitlines(keepends=True):
            pieces.append(part)
            self.line += part
            if not part.endswith("\n"):
                continue
            line = self.line.strip()
            self.line = ""
            fence = re.match(r"^(~~~+|" + chr(96) + "{3,})", line)
            if self.fence:
                if line.startswith(self.fence) and not line.strip(self.fence[0]):
                    self.fence = None
            elif fence:
                self.fence = fence[1]
            elif not line and self.pending:
                pieces.append(self.pending.pop(0) + "\n\n")
        return "".join(pieces)

    def finish(self):
        return "".join("\n\n" + link for link in self.pending)
