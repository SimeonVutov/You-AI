# Visuals in General

[Overview](../README.md) · [General profile](../config/profiles/general.toml) · [Audit and research](visual-quality.md) · [WebUI](webui.md)

## Try a visual

Run from the checkout. The demo needs no weights. Open the printed HTML file locally, or build the entire preview.

```bash
bash bin/you-ai run '/visual rc 10 100 5' --artifact-dir ./local
bash bin/you-ai run '/visual plot x^2; 2*x from -3 to 3' --artifact-dir ./local
bash bin/you-ai run '/visual surface x^2-y^2' --artifact-dir ./local
bash bin/you-ai run '/map Delft=52.01,4.36; Sofia=42.70,23.32' --artifact-dir ./local
PYTHONPATH=src .venv/bin/python tools/showcase.py ./local/visual-lab.html
```

The showcase refuses to overwrite an existing file. RC arguments are kΩ, µF and volts. Pin the initial time axis before doubling resistance. The charge at the cursor drops because less current flows during the same interval. With an automatic axis, the chart always spans five time constants and conceals this effect.

For a real model, use `bash bin/you-ai --deployment s24 webui` on the configured phone. Try the same commands in chat. Then try “Draw a diagram of the client and server exchanging SYN, SYN-ACK and ACK.” Matching terms offer the tool to the speaker. It can decline. Prefixing a request with `/visual` bypasses this first decision. The model still has to produce a supported brief for free-form text.

## How a turn works

```mermaid
flowchart TD
    Q[Question] --> R{Dispatch}
    R -->|No tool| T[Stream answer]
    R -->|Visual| A{Input}
    R -->|Map command| M[Validate coordinates]
    A -->|Formula or data| V[Build candidates]
    A -->|Natural language| B[Brief author]
    B --> V
    A -->|Reference ID| V
    V --> D[Design from compact brief]
    D -->|Valid design| C[Compile geometry]
    D -->|Invalid or unavailable| F[Reference layout]
    F --> C
    D -->|Abstain| T
    C --> S[Save artifact]
    M --> S
    S --> T
    T --> U[Native chat with inline links]
```

- `localviz.brief@2` accepts explicit commands, [compact JSON candidates](../examples/visuals.json), trusted full v2 references, or a request for the configured author. Its small input language supports each of the 16 kinds. Send an array of one or two examples after `/visual`. A malformed brief costs the visual. Text can still proceed.
- `localviz.design@2` sends the original v2 system prompt and compact brief to one optional role. Only the compiled selection can determine what appears. It may return zero, one or two panels. Invalid designs, timeouts and missing weights use a prechecked layout when possible. A valid empty design is respected.
- `localviz.compile@2` uses the full brief, including facts omitted from the designer's input. It emits a short text summary plus typed artifacts. Model-authored candidates carry an explicit warning. Validation checks structure, bounds and expressions. It cannot certify facts.
- `atlas.points@1` draws supplied geographic coordinates directly. The map uses a generalized offline coastline. It has no geocoder, tile service or routing engine. Long connecting lines can be misleading across the date line.

Set `enabled = false` under the profile's visual and/or map tool to disable it. Remove terms to require explicit commands. With `original_input = true` a planner cannot substitute its own query for the user's text. The author sees only the latest request. Repeat needed context, especially for follow-ups. A bounded evidence stage runs before the first answer token. On the phone, worker switches can therefore delay the first token.

## Choose a designer

**You-AI → Visual designer** has its own assignment. Choose an installed model or reference layout, apply and reload. The choice lives in this browser. Reset returns to the deployment. The S24 profile still points to a **base** Q8 model. The adapter checkpoints need separate training, evaluation, merge and GGUF export.

Once the exported file is on the phone, stop the managed session, then run the following in Termux.

```bash
bash bin/you-ai --deployment s24 model-add vizv2 \
  "$HOME/ai/models/localviz-v2-0.8b-q4_k_m.gguf" --like specialist
bash bin/you-ai --deployment s24 --bind specialist=vizv2 webui
```

The template copies launch settings. Verify the architecture, context, tokenizer and accelerator independently. On Linux, register a local GGUF with `--like assistant` and select it from the designer menu. For a permanent assignment, define a dedicated `[roles.specialist]` in a local deployment with its own model and target. The author is selected in the profile's prepare node. Use separate roles even if they resolve to the same model. A different engine needs a provider supporting the chat contract. The WebUI picker lists managed local GGUF bindings. A model trained for another output grammar also needs a translation processor.

## Replay archived examples

Use a trusted extracted archive. This optional command copies only brief and design data, leaving source files, Python code, checkpoints and held-out examples alone.

```bash
PYTHONPATH=src .venv/bin/python tools/import_briefs.py "$HOME/ai/localviz_v2" --id bcc70f932fa95108
bash bin/you-ai run '/visual @bcc70f932fa95108' --artifact-dir ./local
```

Use `--all-training` instead of `--id …` to install all 5,967 training references. This is explicit ID replay. There is no hidden retrieval over the test set. Only publish reviewed data to the configured library directory. A full reference is trusted data with richer layouts, primitive geometry and tracks than the author can emit directly.

## Storage and extension

Evidence tools may return `{text: text, artifacts: list}`. At most two artifacts per tool call are allowed. The JSON Lines interface exposes `artifact.ready` with `{type, spec}` using `run --events`. Traces omit the body. The WebUI gateway saves private JSON under `$YOU_AI_ARTIFACTS` or `$XDG_DATA_HOME/you-ai/artifacts` (normally `~/.local/share/you-ai/artifacts`). CLI writes standalone HTML only when asked. Treat both as private chat data.

The gateway inserts an opaque local link at successive blank lines outside fenced code, or at the end. Links survive native history when the UI preserves Markdown. The browser replaces the presentation with a sandboxed frame and keeps an open link. Reload restores the original specification, not transient slider positions. Deleting a conversation does not remove its JSON. Back up or remove these files separately. The gateway assumes a trusted local user.

New artifact types need an allowlisted envelope, a bounded data validator, a trusted renderer and tests. The shipped document permits the bundled script by digest. It blocks other scripts, network fetches and form submissions. The gateway also applies a sandbox. Never accept generated JavaScript or raw HTML as a visual.

The v2 compiler, drawing routines and numerical checks derive from the project's LocalViz v2 archive. The offline land layer uses [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) via QGIS world_map.gpkg. Country polygons were dissolved, simplified to 0.32° and reduced to exterior rings larger than 0.02 square degrees with coordinates rounded to two decimals. Small islands and inland water may be missing.
