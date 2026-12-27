"""Loopback-only text gateway for the embedded llama.cpp WebUI."""

import asyncio
import gzip
import http.client
import io
import json
import re
import time
import uuid
from http import HTTPStatus
from pathlib import Path

from .artifacts import PREFIX, Anchors, Store
from .contracts import MAX_BYTES, RunError, require, unique_fields
from .transport import validate_endpoint
from .webchat import Chat
from .worker import Worker

CHAT = {"/v1/chat/completions", "/chat/completions"}
STATIC = re.compile(
    r"/(?:_app/|assets/|icons/)?[a-zA-Z0-9_./-]+\.(?:js|css|woff2?|svg|png|ico|webmanifest|wasm)"
)
ASSET_LIMIT = 24 * 1024 * 1024


def frontend(endpoint, path, body=None):
    """Only fixed metadata and local assets may reach the native server."""
    host, port = validate_endpoint(endpoint)
    conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        if body is None:
            conn.request("GET", path, headers={"Accept-Encoding": "gzip"})
        else:
            conn.request(
                "POST", "/tokenize", body=body, headers={"Content-Type": "application/json"}
            )
        with conn.getresponse() as response:
            if response.status != 200:
                return response.status, "text/plain", b"Unavailable"
            body = response.read(ASSET_LIMIT + 1)
            if len(body) > ASSET_LIMIT:
                raise RunError("Oversized UI asset")
            if response.getheader("Content-Encoding", "").lower() == "gzip":
                with gzip.GzipFile(fileobj=io.BytesIO(body)) as compressed:
                    body = compressed.read(ASSET_LIMIT + 1)
            if len(body) > ASSET_LIMIT:
                raise RunError("Oversized UI asset")
            mime = response.getheader("Content-Type", "application/octet-stream")
            if path in ("/", "/index.html"):
                if b"</head>" not in body or "text/html" not in mime:
                    raise RunError("Unsupported native HTML. Use serve for the direct WebUI.")
                body = body.replace(b"</head>", b'<script src="/you-ai.js"></script></head>', 1)
            return 200, mime, body
    finally:
        conn.close()


def send(writer, status, mime, body=None, *, artifact=False):
    head = [
        f"HTTP/1.1 {status} {HTTPStatus(status).phrase}",
        "Connection: close",
        "Cache-Control: no-store",
        "X-Content-Type-Options: nosniff",
        "X-Frame-Options: SAMEORIGIN" if artifact else "X-Frame-Options: DENY",
        "Cross-Origin-Opener-Policy: same-origin",
        "Cross-Origin-Embedder-Policy: credentialless",
        f"Content-Type: {mime}",
    ]
    if artifact:
        head.append("Content-Security-Policy: sandbox allow-scripts; frame-ancestors 'self'")
        head.append("Referrer-Policy: no-referrer")
    if body is not None:
        head.append(f"Content-Length: {len(body)}")
    writer.write(("\r\n".join(head) + "\r\n\r\n").encode() + (body or b""))


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode()


def error(writer, status, message):
    send(
        writer, status, "application/json", encode({"error": {"message": message, "code": status}})
    )


async def completion(chat, request, choices, writer, store):
    anchors = Anchors()
    failed = False
    streaming = request.get("stream") is True
    meta = {"id": "chatcmpl-" + uuid.uuid4().hex, "created": int(time.time()), "model": "You-AI"}
    sent = False

    def chunk(delta, stop=None):
        data = {
            **meta,
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": delta, "finish_reason": stop}],
        }
        writer.write(b"data: " + encode(data) + b"\n\n")

    def emit(event):
        nonlocal sent, failed
        if event["event"] == "artifact.ready":
            try:
                anchors.add(store.save(event["artifact"]).stem)
            except (OSError, ValueError, RunError):
                failed = True
        if event["event"] == "model.queued":
            meta["model"] = chat.models.models[event["model"]].alias
        if streaming and event["event"] == "text.delta":
            if not sent:
                send(writer, 200, "text/event-stream; charset=utf-8")
                sent = True
                chunk({"role": "assistant"})
            chunk({"content": anchors.feed(event["text"])})

    try:
        output = await chat.answer(request, choices, emit)
    except RunError as exc:
        chat.status = "Turn failed"
        if sent:
            writer.write(b"data: " + encode({"error": {"message": str(exc)}}) + b"\n\n")
        else:
            error(writer, 422, str(exc))
        return
    body = output["text"] if sent else anchors.feed(output["text"])
    suffix = anchors.finish()
    if failed:
        suffix += "\n\n*Could not save an interactive visual.*"
    message = {"role": "assistant", "content": body + suffix}
    if streaming:
        if not sent:
            send(writer, 200, "text/event-stream")
            chunk(message)
        elif suffix:
            chunk({"content": suffix})
        chunk({}, "stop")
        writer.write(b"data: [DONE]\n\n")
    else:
        send(
            writer,
            200,
            "application/json",
            encode(
                {
                    **meta,
                    "object": "chat.completion",
                    "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                }
            ),
        )


class Gateway:
    def __init__(self, chat):
        self.chat = chat
        self.store = Store()
        self.busy = False
        self.handlers = set()
        self.cache = {}

    async def get(self, path, writer):
        if path.startswith(PREFIX):
            try:
                page = self.store.load(path.removeprefix(PREFIX))
            except (ValueError, RunError, RecursionError, OSError):
                return error(writer, 404, "Visual no longer available")
            send(writer, 200, "text/html; charset=utf-8", page, artifact=True)
        elif path == "/you-ai.js":
            send(
                writer,
                200,
                "application/javascript",
                Path(__file__).with_name("controls.js").read_bytes(),
            )
        elif path == "/you-ai/catalog":
            send(writer, 200, "application/json", encode(self.chat.catalog()))
        elif path == "/you-ai/status":
            send(
                writer,
                200,
                "application/json",
                encode({"status": self.chat.status, "busy": self.busy}),
            )
        elif path in (
            "/",
            "/index.html",
            "/props",
            "/v1/models",
            "/models",
            "/health",
            "/build.json",
            "/v1/health",
            "/manifest.json",
        ) or (STATIC.fullmatch(path) and ".." not in path):
            if path not in self.cache:
                result = await asyncio.to_thread(frontend, self.chat.base.target.endpoint, path)
                if path in ("/", "/v1/models", "/props", "/models") and result[0] == 200:
                    self.cache[path] = result
            else:
                result = self.cache[path]
            send(writer, *result)
        else:
            error(writer, 404, "Unknown endpoint")

    async def request(self, reader, writer):
        async with asyncio.timeout(12):
            header = await reader.readuntil(b"\r\n\r\n")
            lines = header.decode("latin1").split("\r\n")
            method, url, version = lines[0].split(" ")
            if (
                version not in ("HTTP/1.0", "HTTP/1.1")
                or not url.startswith("/")
                or url.startswith("//")
            ):
                raise ValueError
            headers = {}
            for line in lines[1:-2]:
                name, sep, value = line.partition(":")
                name = name.lower()
                if not sep or name in headers or not re.fullmatch("[a-z0-9_-]+", name):
                    raise ValueError
                headers[name] = value.strip()
            port = writer.get_extra_info("sockname")[1]
            host = f"127.0.0.1:{port}"

            # Canonicalize a typed homepage only. Keep APIs on one origin.
            if (
                method == "GET"
                and url == "/"
                and headers.get("host") == f"localhost:{port}"
                and headers.get("sec-fetch-site", "none") == "none"
                and not {"origin", "transfer-encoding", "expect", "content-length"} & headers.keys()
            ):
                writer.write(
                    (
                        "HTTP/1.1 302 Found\r\n"
                        f"Location: http://{host}/\r\n"
                        "Content-Length: 0\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n"
                    ).encode("ascii")
                )
                return

            if (
                headers.get("host") != host
                or headers.get("origin", "http://" + host) != "http://" + host
                or headers.get("sec-fetch-site") in ("cross-site", "same-site")
            ):
                return error(writer, 403, "Open the local 127.0.0.1 URL")
            if "transfer-encoding" in headers or "expect" in headers:
                raise ValueError
            path = url.split("?", 1)[0]
            if method == "GET":
                return await self.get(path, writer)
            if method != "POST" or path not in CHAT | {"/tokenize"}:
                return error(writer, 404, "Unsupported endpoint")
            if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                return error(writer, 415, "Expected application/json")
            size = int(headers.get("content-length", "0"))
            if not 0 < size <= MAX_BYTES:
                return error(writer, 413, "Invalid request size")
            body = json.loads(await reader.readexactly(size), object_pairs_hook=unique_fields)
            if not isinstance(body, dict):
                raise ValueError

        if path == "/tokenize":
            content = body.get("content")
            if not isinstance(content, str):
                raise ValueError
            result = await asyncio.to_thread(
                frontend, self.chat.base.target.endpoint, path, encode({"content": content})
            )
            return send(writer, *result)
        # The native UI also sends pre-encode probes. Never turn those into
        # model generations or trigger role changes while the user is typing.
        if body.get("n_predict") == 0 or body.get("max_tokens") == 0:
            return send(writer, 200, "application/json", b"{}")
        if self.busy:
            return error(writer, 429, "A turn is already running")
        self.busy = True
        choices = headers.get("x-you-ai", "{}")
        turn = asyncio.create_task(completion(self.chat, body, choices, writer, self.store))
        closed = asyncio.create_task(reader.read(1))
        try:
            await asyncio.wait([turn, closed], return_when=asyncio.FIRST_COMPLETED)
            if turn.done():
                await turn
        finally:
            closed.cancel()
            turn.cancel()
            await asyncio.gather(turn, closed, return_exceptions=True)
            self.busy = False

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.handlers.add(task)
        try:
            try:
                await self.request(reader, writer)
            except (ValueError, RecursionError, asyncio.LimitOverrunError):
                error(writer, 400, "Invalid request")
            except (RunError, OSError, EOFError, http.client.HTTPException):
                error(writer, 502, "Local worker unavailable")
            async with asyncio.timeout(5):
                await writer.drain()
        except (OSError, TimeoutError):
            pass
        finally:
            self.handlers.discard(task)
            writer.close()

    async def shutdown(self):
        pending = list(self.handlers)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


async def serve(app, port):
    require(1024 <= port <= 65535, "Select a port from 1024 to 65535")
    async with Worker() as worker:
        chat = Chat(app, worker)
        require(
            validate_endpoint(chat.base.target.endpoint)[1] != port, "Choose a different WebUI port"
        )
        gateway = Gateway(chat)
        server = await asyncio.start_server(gateway.handle, "127.0.0.1", port, start_serving=False)
        async with server:
            await worker.ensure(chat.base)
            await server.start_serving()
            print(f"Open http://127.0.0.1:{port}/", flush=True)
            try:
                await server.serve_forever()
            finally:
                server.close()
                await gateway.shutdown()
