"""Loopback HTTP adapter for OpenAI-compatible chat completions."""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import socket
import threading
from collections.abc import Callable
from urllib.parse import urlsplit

from .contracts import MAX_BYTES, ConfigError, RunError, require


def validate_endpoint(url: str) -> tuple[str, int]:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise ConfigError("Invalid local endpoint") from exc
    require(
        parts.scheme == "http"
        and parts.hostname in ("127.0.0.1", "::1")
        and port
        and not parts.username
        and not parts.password
        and parts.path in ("", "/")
        and not parts.fragment
        and not parts.query
        and parts.netloc in (f"127.0.0.1:{port}", f"[::1]:{port}"),
        "Expected a loopback HTTP origin with an explicit port, e.g. http://127.0.0.1:8080",
    )
    return parts.hostname, port


def parse_response(
    response: http.client.HTTPResponse, alias: str, emit: Callable[[str], None]
) -> str:
    if response.status != 200:
        raise RunError(f"Model server returned HTTP {response.status}")
    result = []
    size = 0

    def consume(obj: dict, key: str) -> None:
        if not isinstance(obj, dict) or "error" in obj:
            raise RunError("Invalid response or server error")
        if obj.get("model", alias) != alias:
            raise RunError(f"Model mismatch. Expected {alias}. Check server --alias.")
        choices = obj.get("choices")
        if choices == [] and "usage" in obj:
            return
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise RunError("Invalid completion choices")
        payload = choices[0].get(key)
        if not isinstance(payload, dict) or payload.get("tool_calls"):
            raise RunError("Expected text completion")
        chunk = payload.get("content")
        if chunk is not None and not isinstance(chunk, str):
            raise RunError("Invalid completion content")
        if chunk:
            result.append(chunk)
            emit(chunk)
        if choices[0].get("finish_reason") == "length":
            raise RunError("Output token limit reached. Completion truncated.")

    if "text/event-stream" in response.getheader("Content-Type", ""):
        while True:
            line = response.readline(65537)
            if not line:
                raise RunError("Interrupted model stream")
            size += len(line)
            if len(line) > 65536 or size > 8 * MAX_BYTES:
                raise RunError("Model stream too large")
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                break
            consume(json.loads(data), "delta")
    else:
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise RunError("Model reply too large")
        consume(json.loads(data), "message")
    if not result:
        raise RunError("Empty model reply")
    return "".join(result)


async def advertises_model(endpoint: str, key_env: str, alias: str) -> bool:
    """Check optional speaker availability without submitting a conversation."""
    host, port = validate_endpoint(endpoint)
    headers = {"Connection": "close"}
    if key_env:
        secret = os.environ.get(key_env)
        if not secret:
            return False
        headers["Authorization"] = "Bearer " + secret

    def probe() -> bool:
        connection = http.client.HTTPConnection(host, port, timeout=2)
        try:
            connection.request("GET", "/v1/models", headers=headers)
            with connection.getresponse() as response:
                if response.status != 200:
                    return False
                body = response.read(65537)
            if len(body) > 65536:
                return False
            payload = json.loads(body)
            rows = payload.get("data") if isinstance(payload, dict) else None
            return isinstance(rows, list) and any(
                isinstance(row, dict) and row.get("id") == alias for row in rows
            )
        except (OSError, ValueError, RecursionError, http.client.HTTPException):
            return False
        finally:
            connection.close()

    try:
        async with asyncio.timeout(3):
            return await asyncio.to_thread(probe)
    except TimeoutError:
        return False


async def completion(
    endpoint: str,
    key_env: str,
    alias: str,
    messages: list[dict],
    max_tokens: int,
    delta: Callable[[str], None],
    options: dict | None = None,
) -> str:
    host, port = validate_endpoint(endpoint)
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
        "Connection": "close",
    }
    if key_env:
        secret = os.environ.get(key_env)
        if not secret:
            raise RunError(f"Missing environment variable {key_env}")
        headers["Authorization"] = "Bearer " + secret
    body = json.dumps(
        {
            **(options or {}),
            "model": alias,
            "messages": messages,
            "stream": True,
            "max_tokens": max_tokens,
        },
        ensure_ascii=False,
    ).encode()
    if len(body) > MAX_BYTES:
        raise RunError("Prompt exceeds request byte limit")

    # http.client handles chunked bodies. Keep its blocking reads off the
    # event loop and stop accepting deltas as soon as cancellation arrives.
    loop = asyncio.get_running_loop()
    stopped = threading.Event()
    connection = http.client.HTTPConnection(host, port, timeout=5)
    active: list[socket.socket] = []
    failure: list[Exception] = []

    def publish(text: str) -> None:
        if stopped.is_set():
            return
        try:
            delta(text)
        except Exception as exc:
            failure.append(exc)
            stopped.set()

    def send(text: str) -> None:
        if stopped.is_set():
            raise RunError("Stream stopped")
        loop.call_soon_threadsafe(publish, text)

    def read() -> str:
        try:
            connection.connect()
            sock = connection.sock
            active.append(sock)
            sock.settimeout(90)
            if stopped.is_set():
                raise RunError("Cancelled")
            connection.request("POST", "/v1/chat/completions", body, headers)
            with connection.getresponse() as response:
                return parse_response(response, alias, send)
        except (OSError, ValueError, RecursionError, http.client.HTTPException) as exc:
            raise RunError(
                f"Local model request failed at {endpoint} ({type(exc).__name__})"
            ) from exc
        finally:
            connection.close()

    task = asyncio.create_task(asyncio.to_thread(read))
    try:
        answer = await asyncio.shield(task)
        if failure:
            raise failure[0]
        return answer
    except asyncio.CancelledError:
        stopped.set()
        if active:
            try:
                active[0].shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        await asyncio.gather(task, return_exceptions=True)
        raise
    finally:
        stopped.set()
