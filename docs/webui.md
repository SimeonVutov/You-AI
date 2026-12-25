# Model controls in the native WebUI

[Home](../README.md) · [General profile](general.md) · [S24 Ultra](s24.md) · [Add a model](models.md#register-a-local-gguf)

```bash
bash bin/you-ai --deployment s24 webui
```

For Linux, replace `s24` with your configured local deployment. The gateway needs an installed Main GGUF, a native launcher, and its own loopback port. Open **http://127.0.0.1:8079/**. Always use the exact host and port printed at startup. The native UI on 8082 bypasses You-AI.

1. Open **You-AI · Auto**. Set each speaker's model independently. Models must use the Main target. The specialist on 8084 stays out of this menu.
2. Select **Auto** for rules or select a specific answer mode. **Apply** affects the next message. Choices persist in this browser at this origin. **Reset** then **Apply** restores deployment defaults.
3. Reopen the menu to see the last selected role and alias. The upstream model label and properties can reflect the startup model. The You-AI menu controls routing.

```mermaid
flowchart TD
    UI[Native WebUI] --> G[Loopback gateway]
    G --> R[General profile]
    R --> S{Selected model loaded?}
    S -->|Yes| W[Worker]
    S -->|No| L[Check file and switch]
    L --> W
    W --> A[Stream answer]
    A --> UI
```

## Interactive messages

The [visual designer](localviz.md) can be changed independently of the three chat roles. Try `/visual rc` with the reference layout, then try another installed model. Verify the link, controls and saved visual again after reopening the chat. The direct `serve` command bypasses these features.

## Switching test

With the default S24 assignments, send “Hi”, “Explain PWM”, then “Prove the theorem”. Expect 1.5B, 2B and 4B in order. Select Main, assign 4B, apply, reload and send “Hi” again. Confirm the assignment in the menu and the worker alias in Termux. Try Stop during a reply. Inspect the llama.cpp logs for actual HTP usage.

A second turn while busy receives HTTP 429. A missing optional file triggers an automatic fallback notice. A failed launch reports an error. Choose a working model for the next turn. No automatic CPU fallback is configured. Each replacement can incur model hashing, load time and a cold context.

## Compatibility

This experimental adapter targets the [b13700 chat client](https://github.com/ggml-org/llama.cpp/tree/b13700/ui/apps/chat). It adds an isolated control panel to the native HTML and attaches role IDs to same-origin chat requests. Only locally registered bindings can be selected. The gateway accepts text conversations, leading system instructions and common sampling options. General limits the final prompt to four prior pairs. The browser keeps the full chat.

Use plain text with native agent tools disabled. Multimodal input, stream resumption, prefill, native tool calls, shared server settings and the native model manager are outside this adapter. Use `serve` for the upstream UI directly. The gateway is for a trusted local device. It binds to IPv4 loopback, checks browser origins and has no separate user authentication.

The automated tests use a substitute server. An optional browser check uses a Chromium installation and Playwright in a separate development environment. From the project root run `PYTHONPATH=src python3 tests/browser_controls.py` in that environment. Validate the real embedded UI on device before relying on a new upstream build.
