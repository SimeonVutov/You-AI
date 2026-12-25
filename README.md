<h1 align="center">You-AI</h1>

![A draft can go straight to the reply or pass through a reviewer](docs/cover.svg)

<p align="center">
  <strong>Local-first · Python 3.11+ · Zero runtime dependencies</strong>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/pipelines.md">Build a pipeline</a> ·
  <a href="docs/processors.md">Write a processor</a> ·
  <a href="docs/models.md">Connect a model</a>
</p>

**Decide what happens between a question and its answer.** Connect models, tools and your own Python functions in a TOML file. Route one question straight to a writer, send another through a reviewer, and inspect every step from your terminal.

## Quick start

From the repository root on Linux or Termux, run the offline demo.

```bash
bash install.sh
bash bin/you-ai run "/stats make it yours"
```

```text
[demo] 3 words, 13 characters
```

The demo uses a deterministic stand-in for the model. The pipeline, tool dispatch and word counter are real. Add `--trace` to watch the assistant call the counter and use its result.

## Choose a setup

| Start with | What you get |
|---|---|
| [General](docs/general.md) · default profile | Route a conversation between speakers, calculate and count text, then stream the answer |
| [Demo](config/deployments/demo.toml) · default deployment | Offline test models, no downloads or hardware required |
| [Linux](config/deployments/linux.toml) | Connect the same profile to a local llama.cpp server |
| [Galaxy S24 Ultra](config/deployments/s24.toml) | Preview or launch the existing Termux Hexagon setup on HTP0 |

```bash
bash bin/you-ai chat
bash bin/you-ai run "Calculate (24 + 8) * 2" --trace
bash bin/you-ai run "Review this architecture" --speaker deliberate
bash bin/you-ai --deployment s24 plan
```

To get actual AI responses, [connect your local model](docs/models.md). You supply the runtime and weights. The native llama.cpp WebUI talks directly to its server. The You-AI graph currently runs in the CLI and Python API.

## Make it yours

- **[Customize the assistant](docs/general.md)** with routing rules and a model-backed review tool.
- **[Route a draft](examples/routing.toml)** through a second model only when a rule matches.
- **[Attach a processor](docs/processors.md)** with typed inputs, outputs and settings.
- **[Expose a tool](examples/tools.toml)** as a reusable pipeline with a shared call budget.

**The vision** is one conversation that can bring in research, code, images or speech as needed. The current profile supports local text and tools.

[Architecture](docs/architecture.md) · [Configuration guide](docs/pipelines.md) · [Development and testing](docs/development.md)
