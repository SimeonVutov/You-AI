# Connect a model

[Home](../README.md) · [Galaxy S24 Ultra](s24.md) · [Deployment examples](../config/deployments)

A **model** identifies the weights or server alias. A **target** describes the provider, endpoint and shared resource. A **role** binds them for the pipeline. Two roles can share one server or call separate servers.

## Connect an existing server

The `local_chat` provider sends streamed requests to `/v1/chat/completions`. Set the origin and server alias below to match a running server. Literal loopback HTTP origins with an explicit port are supported. The adapter rejects redirects, hostnames and remote IPs.

```bash
mkdir -p config/local
cp -n config/deployments/linux.toml config/local/laptop.toml
nvim config/local/laptop.toml
```

For an already managed server, this is a complete deployment file. No executable or model path is required.

```toml
schema = 1

[resources]
gpu = 1

[targets.local]
provider = "local_chat"
resource = "gpu"
endpoint = "http://127.0.0.1:8080"
# key_env = "YOU_AI_SERVER_KEY"

[models.writer]
alias = "my-local-model"

[roles.assistant]
model = "writer"
target = "local"
max_tokens = 1024
```

```bash
bash bin/you-ai --deployment config/local/laptop.toml validate
bash bin/you-ai --deployment config/local/laptop.toml chat
```

The alias is sent as the requested model. A different returned model ID fails the turn. An omitted ID cannot be verified. For an authenticated server, set `key_env` to the environment variable name holding the key. It configures the HTTP client only. Keep keys out of Git.

## Launch llama.cpp yourself

Keep the original Linux template's `command`, `path` and `args` for a You-AI launch. Point `path` at your own GGUF. The supplied Linux command explicitly selects CPU. Use a matching installed `llama-server` binary. For CUDA, verify the binary's device list and replace the CPU flags with the exact device and offload settings supported by that build.

```bash
bash bin/you-ai --deployment config/local/laptop.toml doctor
bash bin/you-ai --deployment config/local/laptop.toml verify
bash bin/you-ai --deployment config/local/laptop.toml plan
bash bin/you-ai --deployment config/local/laptop.toml serve
```

`doctor` checks declared files and executables. `verify` checks GGUF magic, computes SHA-256 and compares an optional `sha256` field on the model. Compare against a trusted source before recording the digest. A matching hash proves byte identity only. `plan` prints argv without launching. `serve` replaces the CLI process with the native server. Stop with Ctrl+C. Keep the server running and use the chat command in another terminal. Native WebUI requests bypass the graph. Use only a trusted local environment since loopback alone does not authenticate clients.

## Add a reviewer

Add the following to the existing-server example, with another server listening on the specified port. Shared resource `gpu` serializes calls inside the engine.

```toml
[targets.second]
provider = "local_chat"
resource = "gpu"
endpoint = "http://127.0.0.1:8081"

[models.reader]
alias = "my-review-model"

[roles.reviewer]
model = "reader"
target = "second"
max_tokens = 1024
```

```bash
bash bin/you-ai --deployment config/local/laptop.toml --profile examples/routing.toml run "Review this statement" --trace
```

For a temporary replacement, `--bind assistant=reviewer` borrows the reviewer's full binding. The CLI does not start or switch servers automatically. If only one model fits, assign both roles to the same target and alias or keep review disabled.

## Add a different backend

For another compatible HTTP server, change only its deployment. For a different text protocol, implement the async [Provider contract](../src/youai/models.py) and pass `Models(config, providers={"my_backend": generate})` from Python. The handler receives a binding, messages and a delta callback. Return the complete text. Providers are injected by trusted Python code. The built-in CLI ships with `demo` and `local_chat`. Non-text workloads can expose their own processor ports without pretending to be chat models.
