"""Own a single foreground inference process for a managed session."""

import asyncio
import os
import signal
import socket
import sys
from pathlib import Path

from .contracts import ConfigError, RunError
from .launch import expanded, native_command
from .models import Binding
from .transport import advertises_model, completion, validate_endpoint


def installed(binding: Binding) -> bool:
    return bool(
        binding.target.command
        and binding.model.path
        and Path(expanded(binding.model.path)).is_file()
    )


class Worker:
    def __init__(self, timeout: float = 90):
        self.timeout = timeout
        self.process: asyncio.subprocess.Process | None = None
        self.active: Binding | None = None
        self.lock = asyncio.Lock()

    async def available(self, binding: Binding) -> bool:
        return installed(binding)

    async def stop(self):
        process = self.process
        self.active = None
        if process and process.returncode is None:
            try:
                process.terminate()
                await asyncio.wait_for(process.wait(), 5)
            except TimeoutError:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
        self.process = None

    async def ensure(self, binding: Binding):
        if (
            self.active
            and self.active.target == binding.target
            and self.active.model == binding.model
            and self.process
            and self.process.returncode is None
        ):
            return

        # Validate replacements before releasing a working model. Hashing large
        # files runs outside the event loop so that Stop remains responsive.
        try:
            command = await asyncio.to_thread(native_command, binding, True)
        except (ConfigError, OSError) as exc:
            raise RunError(f"Cannot launch {binding.model.name}: {exc}") from exc
        await self.stop()
        target = binding.target
        host, port = validate_endpoint(target.endpoint)
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        with socket.socket(family) as check:
            check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                check.bind((host, port))
            except OSError as exc:
                raise RunError(
                    f"Worker port {port} unavailable. Stop the existing server."
                ) from exc

        print(f"Loading {binding.model.alias} on {target.name}", file=sys.stderr, flush=True)
        try:
            self.process = await asyncio.create_subprocess_exec(
                *command, stdout=sys.stderr, stdin=asyncio.subprocess.DEVNULL
            )
            async with asyncio.timeout(self.timeout):
                while self.process.returncode is None:
                    if await advertises_model(target.endpoint, target.key_env, binding.model.alias):
                        if self.process.returncode is None:
                            self.active = binding
                            return
                    await asyncio.sleep(0.2)
                raise RunError(f"Model worker exited with status {self.process.returncode}")
        except TimeoutError as exc:
            raise RunError(f"Worker did not advertise {binding.model.alias} in time") from exc
        except OSError as exc:
            raise RunError(f"Failed to start worker: {exc}") from exc
        finally:
            if self.active is None:
                await self.stop()

    async def __call__(self, binding, messages, delta, *, options=None):
        async with self.lock:
            await self.ensure(binding)
            return await completion(
                binding.target.endpoint,
                binding.target.key_env,
                binding.model.alias,
                messages,
                binding.max_tokens,
                delta,
                options,
            )

    async def __aenter__(self):
        loop = asyncio.get_running_loop()
        task = asyncio.current_task()
        if os.name == "posix":
            loop.add_signal_handler(signal.SIGTERM, task.cancel)
        return self

    async def __aexit__(self, *_):
        try:
            await self.stop()
        finally:
            if os.name == "posix":
                asyncio.get_running_loop().remove_signal_handler(signal.SIGTERM)
