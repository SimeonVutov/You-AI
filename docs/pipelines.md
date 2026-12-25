# Configure a pipeline

[Home](../README.md) · [Architecture](architecture.md) · [Processors](processors.md)

See [speaker selection and tool configuration](general.md) for a guided example. Start with [general.toml](../config/profiles/general.toml) for chat or copy this complete no-model example into `config/local/count.toml`. Create the directory with `mkdir -p config/local`. Local overrides live outside Git.

```toml
schema = 1
entry = "count@1"

[pipelines."count@1"]
inputs = { text = "text" }
outputs = { text = "count.text" }

[pipelines."count@1".nodes.clean]
use = "text.normalize@1"
in = { text = "input.text" }

[pipelines."count@1".nodes.count]
use = "text.stats@1"
in = { text = "clean.text" }
```

```bash
bash bin/you-ai --profile config/local/count.toml validate
bash bin/you-ai --profile config/local/count.toml graph
bash bin/you-ai --profile config/local/count.toml run "hello world" --trace
```

`graph` prints the entry graph as Mermaid. The CLI accepts the profile, deployment, binding and plugin options **before** the command. `run --input '{"text":"hello"}'` supplies all input ports explicitly. `run --input -` reads JSON from stdin. With the default profile, supply `history` as an array when using JSON. A plain positional message supplies empty history automatically.

## Wiring rules

| Field | Meaning |
|---|---|
| `use` | A registered processor or another pipeline ID, including its major version |
| `in` | Named edges from `input.port` or `node.port`. Each edge must match the declared type. |
| `with` | Static processor settings. Pass dynamic data to subpipelines via `in`. |
| `when` | Boolean reference. False skips the node and removes its outputs. |
| `after` | List of additional node IDs to wait for, including skipped nodes |
| `resource` | A named concurrency limit for leaf work. Model calls take their own permit. |
| `timeout` | Seconds per attempt, including queue time. Default 120. |
| `retries` | Extra attempts from 0 to 3, only for processors marked retry-safe |
| `on_error` | `"stop"` by default. `"continue"` makes a failed node's outputs absent. |

The supported port types are `text`, `bool`, `number`, `list`, `object` and `messages`. Messages have exactly two keys, `role` and `content`. Allowed roles are system, user and assistant. The chat processor rejects system turns passed through user history. Values must be JSON-compatible and fit the 2 MiB limit per checked object.

All declared nodes execute when eligible, even if a final output ignores them. Use a guard to avoid unnecessary work. Guarded and optional-failure outputs must feed optional ports. Use `text.choose@1` with exactly one present branch or `text.join@1` with an optional extra. See the [review example](../examples/routing.toml).

## Limits and events

Optional top-level settings apply across nested calls. Defaults are shown below.

```toml
[limits]
deadline = 180
steps = 128
depth = 8
model_calls = 5
tool_calls = 3
```

`steps` counts node attempts, including subpipeline nodes. `tool_calls` counts dynamic `ctx.call` invocations. Each decision and final reply consumes a model call. Budget for the reply. A hard limit ends the turn.

`--trace` prints metadata to stderr. `run --events` prints newline-delimited JSON on stdout, including streamed text and a final `output` record. Treat event files as private. Plugins choose their own event fields. The CLI never saves them by default.

## Make a tool available

The [tool fixture](../examples/tools.toml) lets `assistant.tools@1` call a text-to-text subpipeline. Add an entry like this under that node and define the referenced pipeline in the same file.

```toml
[pipelines."tool_example@1".nodes.decide.with.tools.summarize]
pipeline = "summarize@1"
description = "Summarize supplied text in one paragraph."
```

The decision processor asks for either `{"answer":"..."}` or `{"tool":"summarize","query":"..."}`. It buffers and validates JSON, checks the allowlist, rejects repeated requests and sends results back as data. A real model must follow this protocol. The demo uses slash commands to exercise it deterministically. This is a prompt-based protocol, separate from a backend's native tool API. Expose only trusted operations safe for model-initiated use. There is no interactive permission broker.
