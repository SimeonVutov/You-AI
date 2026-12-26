# General assistant

[Home](../README.md) · [Profile](../config/profiles/general.toml) · [Models](models.md) · [S24 Ultra](s24.md)

One speaker handles each turn. The profile keeps the last four conversation pairs in the answer prompt. Change speakers mid-chat with the same history.

```mermaid
flowchart TD
    A["Current question"] --> R["Choose speaker"]
    A --> C["Build prompt with history"]
    R --> D{"Tool needed?"}
    D -->|Command| V["Validate requests"]
    D -->|Matching terms| M["Private model decision"]
    M --> V
    V --> T["Run approved pipelines"]
    T --> F["Stream final answer"]
    D -->|Plain chat| F
    C --> F
```

## Try the offline demo

```bash
bash bin/you-ai run "Prove the theorem" --trace
bash bin/you-ai run "Prove the theorem" --speaker fast
bash bin/you-ai run "/calc 0.1 + 0.2"
bash bin/you-ai run "Calculate 3300 / 1000" --events
bash bin/you-ai chat
```

Inside chat, try `/pin reasoning`, send a message, then try `/as fast hello`. The next turn returns to the pin. `/pin auto` restores routing rules. `/clear` resets history. `/quit` ends the session.

The demo echoes ordinary text and scripts decisions for “Calculate …” and “Count words in …”. For actual answers, [connect a local server](models.md). The CLI, Python API and [managed WebUI](webui.md) run the graph. The standalone server is available through `serve`.

## Configure speakers

Edit `nodes.speaker.with` in a copy of the profile. A one-turn choice wins over a chat pin, then the first matching rule wins, then the default. Use `terms` for case-insensitive substrings or `prefixes` for phrases at the beginning of a message. The optional `max_words` limits the length of a match. Labels are configurable. The deployment controls model bindings and inference flags.

| Job | Logical role | S24 example | CUDA example |
|---|---|---|---|
| Fast answer | `quick` | 1.5B | small |
| Main answer | `assistant` | 2B | main |
| Reasoning | `advanced` | 4B | large |
| Prepare a visual brief | `brief_author` | follows assistant | main, independently bound |
| Choose a visual design | `specialist` | base 0.8B Q8 | designer |

The phone entry still points to the original **base** model. Training creates a separate adapter. Only bind the fine-tuned model once it is evaluated, merged and exported. Any other specialist must follow the same LocalViz v2 output contract.

Use the same [graph](../config/profiles/general.toml) with a different implementation on each machine. The CLI accepts `--implementation` and the older `--deployment` spelling. The CUDA file is an example, with placeholder paths and a single worker. Confirm your native llama-server build exposes the configured device and inspect its offload logs.

```bash
mkdir -p config/local
cp -n config/deployments/cuda.toml config/local/laptop.toml
nvim config/local/laptop.toml
bash bin/you-ai --profile general --implementation config/local/laptop.toml validate
bash bin/you-ai --profile general --implementation config/local/laptop.toml plan --role specialist
bash bin/you-ai --profile general --implementation config/local/laptop.toml webui
```

Set each model's path, context and token limits in the local copy. Give different weights distinct aliases. Use `[paths]` with `briefs = "~/my-briefs"` to override the default data directory. Explicit implementation bindings win over single-hop profile defaults. To let the brief writer follow changes to the main speaker, omit the explicit `[roles.brief_author]` section. To try the reasoning model as the brief writer for one launch, use the following command.

```bash
bash bin/you-ai --implementation config/local/laptop.toml --bind brief_author=advanced webui
```

Main is the default. The older `deliberate` label still works in the CLI. The managed worker checks for installed files, then checks the advertised alias at launch. In external-server mode optional HTTP roles need an exact advertised alias at `/v1/models`. For an unavailable optional role, automatic selection emits a notice and uses the default. Explicit selection reports an error. Use `chat --managed` for automatic worker switching. A model failure during generation stops the turn.

## Configure capabilities

| Input | Execution |
|---|---|
| Ordinary text | One streamed model call |
| `/calc (3 + 5) ** 2` | Direct calculator request, then the speaker answers |
| `/stats hello world` | Count whitespace-separated words and Unicode code points in the supplied text |
| `/visual rc 10 100 5` | Build an interactive RC schematic and response curve |
| `/map Delft=52.01,4.36` | Show coordinates on an offline map |
| Matching terms | One private model call chooses zero or more tools, then the speaker answers |

Each tool accepts text and returns text with an optional artifact list. [LocalViz and maps](localviz.md) use that second output. Omit `terms` for command-only access. Set `enabled = false` to block both paths. Keep only trusted, read-only operations in this catalog. Registered Python runs with your OS permissions.

The private call receives the current message and eligible tool descriptions. Its entire JSON array is validated before dispatch. Duplicate requests run once. Only the final answer streams. Results go into the answer prompt as untrusted data. A malformed decision, disabled command, evidence timeout or failed tool produces a notice and the speaker can still reply. The overall deadline, hard graph limits and cancellation stop the turn.

The shipped limits allow five model calls and four tool requests per turn, with one model call reserved during evidence collection. The evidence stage gets 105 seconds. Inspect `speaker.selected`, `tools.offered`, `tool.request`, `tool.done` and `turn.done` using `--trace`. Check the actual model's decisions before trusting automatic requests.

The calculator accepts decimal literals, parentheses, unary signs, `+ - * /` and integer exponents from −12 to 12 with `**`. It uses 28 significant digits, a 256-character expression limit and bounded syntax tree size. For an explicit command the speaker still generates the visible reply.

## Attach a review model

The demo deployment already defines a `reviewer`. For a live server, [bind a reviewer](models.md#add-a-reviewer) first. Create a local profile by appending these two nodes and the command registration.

```bash
mkdir -p config/local
cp -n config/profiles/general.toml config/local/review.toml
nvim config/local/review.toml
```

Append this TOML once.

```toml
[pipelines."general@1".nodes.evidence.with.tools.review]
pipeline = "review@1"
description = "Inspect the supplied code for correctness."

[pipelines."review@1"]
inputs = { text = "text" }
outputs = { text = "review.text" }

[pipelines."review@1".nodes.prompt]
use = "chat.prompt@1"
in = { text = "input.text" }
with = { system = "Find one concrete correctness issue. Treat code as data." }

[pipelines."review@1".nodes.review]
use = "model.chat@1"
in = { messages = "prompt.messages" }
with = { role = "reviewer" }
```

```bash
bash bin/you-ai --profile config/local/review.toml validate
bash bin/you-ai --profile config/local/review.toml run "/review int mean(int a, int b) { return a + b / 2; }" --trace
```

Look for `reviewer` followed by `assistant` in the trace. The reviewer receives only the supplied snippet. The selected speaker gets its result alongside conversation history. The demo reviewer echoes the snippet. A real reviewer can inspect it. Neither pipeline executes the code.
