"""Adapt native text conversations to one General turn with isolated role choices."""

import copy
import json
import math
from dataclasses import replace

from .artifacts import LINK
from .config import Application
from .contracts import RunError, require, unique_fields
from .worker import Worker, installed

SAMPLING = {
    "temperature": (0, 5),
    "top_p": (0, 1),
    "min_p": (0, 1),
    "top_k": (0, 100000),
    "repeat_penalty": (0, 10),
    "frequency_penalty": (-2, 2),
    "presence_penalty": (-2, 2),
    "seed": (-1, 4294967295),
}


def chat_text(messages):
    if not isinstance(messages, list) or not messages:
        raise RunError("Expected a text conversation")
    system = []
    history = []
    for row in messages:
        if not isinstance(row, dict) or row.get("role") not in ("system", "user", "assistant"):
            raise RunError("Only text chat is supported. Disable native agent tools.")
        content = row.get("content")
        if isinstance(content, list) and all(
            isinstance(part, dict)
            and part.get("type") == "text"
            and isinstance(part.get("text"), str)
            for part in content
        ):
            content = "\n".join(part["text"] for part in content)
        if not isinstance(content, str) or row.get("tool_calls"):
            raise RunError("Only plain text and text attachments are supported")
        if row["role"] == "assistant":
            content = LINK.sub("", content).strip()
        if row["role"] == "system":
            if history:
                raise RunError("System instructions must precede conversation history")
            system.append(content)
        else:
            history.append({"role": row["role"], "content": content})
    if not history or history[-1]["role"] != "user":
        raise RunError("Expected a final user message")
    return "\n".join(system), {"text": history.pop()["content"], "history": history}


class Chat:
    def __init__(self, app: Application, worker: Worker):
        self.app = app
        self.worker = worker
        self.models = app.engine.models
        selectors = [node for node in app.plan.nodes.values() if node.use == "model.select@1"]
        require(
            len(selectors) == 1
            and app.plan.inputs == {"text": "text", "history": "messages"}
            and app.plan.outputs == {"text": "text"},
            "webui requires a routed text profile",
        )
        settings = selectors[0].settings
        self.default = settings["speakers"][settings["default"]]
        self.base = self.models.resolve(self.default)
        require(installed(self.base), "Configure a native deployment with an installed main GGUF")
        require(
            not self.base.target.key_env, "Managed WebUI requires a local worker without API keys"
        )
        self.speakers = {}
        for name, role in settings["speakers"].items():
            if role not in self.speakers.values():
                self.speakers[name] = role
        self.choices = {
            name: binding.model.alias
            for name, binding in self.models.roles.items()
            if name not in self.models.inherited
            and binding.target == self.base.target
            and installed(binding)
        }
        designers = {
            node.settings["designer"]
            for plan in app.engine.plans.values()
            for node in plan.nodes.values()
            if node.use == "localviz.design@2"
        }
        self.designer = next(iter(designers)) if len(designers) == 1 else ""
        if self.designer in self.speakers.values() or any(
            node.use == "localviz.brief@2" and node.settings["author"] == self.designer
            for plan in app.engine.plans.values()
            for node in plan.nodes.values()
        ):
            # A shared role is configured in TOML. Never change the speaker as a side effect.
            self.designer = ""
        self.designers = {
            name: binding.model.alias
            for name, binding in self.models.roles.items()
            if self.designer
            and name not in self.models.inherited
            and installed(binding)
            and binding.target.provider == "local_chat"
            and not binding.target.key_env
        }
        self.status = "Ready"

    def catalog(self):
        return {
            "speakers": self.speakers,
            "models": self.choices,
            "designers": self.designers,
            "designer": self.designer,
            "default": self.default,
        }

    def selection(self, raw):
        config = json.loads(raw, object_pairs_hook=unique_fields)
        if not isinstance(config, dict) or set(config) - {"mode", "bindings", "designer"}:
            raise RunError("Invalid selection")
        mode = config.get("mode", "auto")
        bindings = config.get("bindings", {})
        if not isinstance(mode, str) or (mode != "auto" and mode not in self.speakers):
            raise RunError("Unknown speaker")
        if not isinstance(bindings, dict):
            raise RunError("Expected speaker assignments")

        models = copy.copy(self.models)
        models.roles = self.models.roles.copy()
        models.providers = self.models.providers.copy()
        for name, role in bindings.items():
            if name not in self.speakers or not isinstance(role, str) or role not in self.choices:
                raise RunError("Select an installed model from the menu")
            models.roles[self.speakers[name]] = self.models.resolve(role)
        for name, fallback in models.inherited.items():
            models.roles[name] = models.roles[fallback]
        designer = config.get("designer", "")
        if not isinstance(designer, str):
            raise RunError("Expected a visual designer ID")
        if designer:
            if self.designer and designer == "@reference":
                models.roles.pop(self.designer, None)
            elif designer in self.designers:
                models.roles[self.designer] = self.models.resolve(designer)
            else:
                raise RunError("Unknown visual designer")
        return models, None if mode == "auto" else mode

    async def answer(self, request, raw, emit):
        models, speaker = self.selection(raw)
        system, data = chat_text(request.get("messages"))
        options = {}
        for name, (low, high) in SAMPLING.items():
            value = request.get(name)
            if type(value) in (float, int) and low <= value <= high and math.isfinite(value):
                options[name] = value
        limit = request.get("max_tokens", request.get("n_predict"))

        async def generate(binding, messages, delta):
            # Planning receives its own short instructions. Apply WebUI preferences
            # to the answer, without changing the configured tool allowlist.
            if messages[0]["content"].startswith(
                ("Evidence selection v1.", "Visual brief v1.", "You are LocalViz,")
            ):
                return await self.worker(binding, messages, delta)
            if system:
                messages = [
                    dict(messages[0], content=messages[0]["content"] + "\n" + system),
                    *messages[1:],
                ]
            if type(limit) is int and limit > 0:
                binding = replace(binding, max_tokens=min(limit, binding.max_tokens))
            return await self.worker(binding, messages, delta, options=options)

        generate.available = self.worker.available
        models.providers["local_chat"] = generate
        engine = copy.copy(self.app.engine)
        engine.models = models
        self.status = "Selecting model"

        def report(event):
            if event["event"] == "speaker.selected":
                alias = models.resolve(event["role"]).model.alias
                self.status = f"{event['speaker'].title()} · {alias}"
                if event["source"] == "fallback":
                    self.status += " (fallback)"
            elif event["event"] == "visual.designed":
                alias = models.resolve(event["role"]).model.alias
                self.status += " · Visuals by " + alias
                print(f"[visual.designed] {alias} · {event['panels']} panel(s)", flush=True)
            elif event["event"] == "visual.fallback":
                print("[visual.fallback] Using the reference layout", flush=True)
            elif event["event"] == "notice":
                self.status = event["message"]
            emit(event)

        return await engine.run(self.app.entry, data, report, speaker=speaker)
