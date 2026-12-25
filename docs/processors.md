# Add a processor

[Home](../README.md) · [Pipeline syntax](pipelines.md) · [Runnable plugin](../examples/extension/custom.py)

A processor transforms named values. It gets a context for progress events and bounded calls. It returns a dictionary matching its output ports. You can add one without changing the engine.

## 1. Register a versioned operation

Here is the complete idea behind the example plugin.

```python
from youai.contracts import Context, Processor, Registry, Values

API_VERSION = 1


async def annotate(ctx: Context, data: Values, settings: Values) -> Values:
    ctx.event("annotation.ready")
    return {"text": settings["label"] + " · " + data["text"]}


def register(registry: Registry) -> None:
    registry.add(
        "example.label@1",
        Processor(
            inputs={"text": "text"},
            outputs={"text": "text"},
            settings={"label": "text"},
            run=annotate,
            retry_safe=True,
        ),
    )
```

Keep the operation ID stable while its contract is compatible. Register a new major ID when changing required ports or their meaning. `optional` declares inputs that may be missing. `defaults` supplies default settings. A setting without a default is required. All ports and settings are checked.

## 2. Connect it

The [example profile](../examples/extension/profile.toml) feeds the request to two independent nodes. The conditional summary uses a nested pipeline.

```mermaid
flowchart TD
    A["Text"] --> L["Custom label"]
    A --> G{"Contains stats?"}
    G -->|Yes| P["Count words and characters"]
    G -->|No| S["Skip summary"]
    L --> J["Join"]
    P --> J
    S -.-> J
```

Run the following from the repository root.

```bash
bash bin/you-ai --plugin examples/extension/custom.py --profile examples/extension/profile.toml run "hello"
bash bin/you-ai --plugin examples/extension/custom.py --profile examples/extension/profile.toml run "hello stats" --trace
```

The first prints `You-AI · hello`. The second adds `2 words, 11 characters`. Remove the plugin option and validation rejects the unknown operation. Profiles cannot load Python by themselves.

## 3. Choose how to do the work

- `ctx.event("stage.ready", count=3)` records progress. Avoid secrets and user content in event fields.
- `await ctx.chat("assistant", messages)` uses a declared role, consumes a model call and acquires its resource permit.
- `await ctx.call("summary@1", {"text": value})` executes an existing subpipeline with the same turn limits. Use fixed IDs or a reviewed allowlist. Prefer a static edge when the pipeline is already known.
- A processor with a `resource` setting holds its permit for the operation. It cannot call a model or subpipeline while holding that permit. This avoids waiting on a resource it already holds.

Only set `retry_safe=True` if repeating the operation is safe. Avoid blocking the event loop, clean up acquired resources in `finally` and let cancellation propagate. Processor plugins execute as **trusted local Python**. Run reviewed code only.

Use `bash bin/you-ai processors` to inspect built-ins. The [engine tests](../tests/test_engine.py) show how to inject a processor and check its behavior without a model.
