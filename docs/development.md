# Development

[Home](../README.md) · [Architecture](architecture.md) · [Write a processor](processors.md)

## Local loop

Use the repository launcher from a checkout. Installation creates a pip-free virtual environment and validates an offline demo. The source checkout is the application. No editable package installation is required.

```bash
bash install.sh
bash tests/check.sh
bash bin/you-ai --help
```

Run a single suite with `PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p test_engine.py`. The loopback tests open a short-lived local test server with generated responses. No test loads a GGUF, touches a phone or calls a cloud API.

Optional formatting and linting use a separately installed tool.

```bash
uvx ruff@0.17.8 format .
uvx ruff@0.17.8 check .
```

## Python API

Run from the root with `PYTHONPATH=src .venv/bin/python`. Keep a single engine on one event loop when sharing resource permits.

```python
import asyncio
from pathlib import Path

from youai.config import build, read
from youai.models import Models

profile = read(Path("config/profiles/general.toml"))
deployment = read(Path("config/deployments/demo.toml"))
app = build(profile, Models(deployment))


async def main():
    result = await app.engine.run(
        app.entry,
        {"text": "Hello", "history": []},
        emit=lambda event: print(event["event"]),
    )
    print(result["text"])


asyncio.run(main())
```

## Release checklist

- Update a fixture and test for each contract change. Re-run the installer in a clean checkout and confirm local config files are untouched.
- Check staged files for private chats, keys, model weights, training runs and local overrides. Use `config/local/` for private configuration.
- Verify native profiles on the actual device before making performance claims. The CI matrix covers the Python engine only.
- Keep the next assistant profile independent of the runtime. Choose meaningful routing tests and a provider for each tool before enabling it.
