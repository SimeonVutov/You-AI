# How a turn runs

[Home](../README.md) · [Pipeline syntax](pipelines.md) · [Models](models.md)

A profile defines the work. A deployment decides which models and resources perform it. The two can evolve independently. The [general profile](general.md) selects `quick`, `assistant` or `advanced`. They share the same history and tool policy.

```mermaid
flowchart TD
    P["Profile and plugins"] --> V["Validate and bind ports"]
    M["Deployment and roles"] --> V
    V --> D["Execution plan"]
    D --> R["Run ready nodes"]
    R --> T["Python processor"]
    R --> N["Nested pipeline"]
    R --> L["Model resource permit"]
    L --> B["Provider"]
    B --> O["Validate output"]
    T --> O
    N --> O
    O -->|More work| R
    O -->|Complete| F["Final named values"]
```

## Five decisions

1. **Compile before execution.** Missing ports, incompatible types, unsafe retries, invalid roles and cycles are configuration errors. Validate once and reuse the plan with a fresh turn state.
2. **Use values for dependencies and events for progress.** Downstream processors wait for complete, validated values. A final writer may emit text deltas early. Keep drafts buffered if they require review.
3. **Keep the graph acyclic.** A nested pipeline behaves like one processor. The bounded tool processor can ask a model for another decision after a tool result. It cannot introduce arbitrary edges or recursively invoke another tool loop.
4. **Separate concurrency from residency.** Independent nodes run as asyncio tasks. Model calls acquire a semaphore for a named deployment resource, release it after each call and wait outside the resource while a tool runs. The limit covers one engine in one process. It cannot control other apps, native WebUI requests or loaded weights.
5. **Keep trust explicit.** Only load reviewed profiles, deployments and Python plugins. A plugin runs with your OS permissions. A deployment can choose a local executable. Model output selects only a named tool from the current node's catalog. Never register arbitrary command execution as a tool.

## What happens on failure?

```mermaid
flowchart TD
    A["Ready node"] --> B{"Guard true?"}
    B -->|No| C["Skip and omit outputs"]
    B -->|Yes| D["Run with timeout"]
    D -->|Success| E["Validate ports"]
    D -->|Failure| F{"Safe retry left?"}
    F -->|Yes| D
    F -->|No| G{"Optional failure?"}
    G -->|Yes| C
    G -->|No| H["Cancel siblings and report"]
```

An absent value can flow only into an optional port. A bad output fails validation. Turn budgets and cancellation propagate even through optional nodes. Socket cancellation interrupts a local HTTP stream. The remote process may still be unwinding. Synchronous work inside trusted plugins must cooperate with cancellation.

## Where the code lives

| Module | Responsibility |
|---|---|
| [contracts](../src/youai/contracts.py) | Public processor API and value checks |
| [config](../src/youai/config.py) and [graph](../src/youai/graph.py) | Plugin loading, plans, links and cycle checks |
| [engine](../src/youai/engine.py) | Per-turn tasks, budgets and events |
| [processors](../src/youai/processors.py) | Built-ins and tool protocol |
| [routing](../src/youai/routing.py) and [evidence](../src/youai/evidence.py) | Speaker selection and optional tool requests |
| [models](../src/youai/models.py), [transport](../src/youai/transport.py), [launch](../src/youai/launch.py) | Roles, local HTTP and native server plans |

The [gateway](../src/youai/gateway.py) adapts native chat requests through [webchat](../src/youai/webchat.py). Each turn uses a private copy of the role map. The [worker](../src/youai/worker.py) keeps a single process across turns. A switch stops the previous child before launching the replacement. See [managed WebUI](webui.md).
