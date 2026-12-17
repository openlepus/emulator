# SPDX-License-Identifier: GPL-2.0-or-later
"""Synchronous QEMU monitor commands on the board's private Unix socket."""

import json
import socket
from contextlib import contextmanager
from pathlib import Path
from time import monotonic


@contextmanager
def monitor(directory: str | Path, timeout: float = 10):
    """Yield send(command, arguments=None), with a deadline for each reply."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(Path(directory) / "qmp.sock"))
        with client.makefile("rb") as stream:
            pending = bytearray()

            def receive():
                # The switch can signal a link change as the client connects.
                # Keep one deadline across all events and partial messages.
                deadline = monotonic() + timeout
                while True:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise TimeoutError("QMP timed out")
                    end = pending.find(b"\n")
                    if end < 0:
                        # read1 issues at most one socket read per timeout.
                        client.settimeout(remaining)
                        chunk = stream.read1(8192)
                        if not chunk:
                            raise RuntimeError("QMP disconnected before replying")
                        pending.extend(chunk)
                        continue
                    message = json.loads(pending[:end])
                    del pending[:end + 1]
                    if "event" not in message:
                        return message

            request_id = 0

            def send(execute: str, args: dict | None = None):
                nonlocal request_id
                request_id += 1
                request = {"id": request_id, "execute": execute, "arguments": args or {}}
                client.settimeout(timeout)
                client.sendall((json.dumps(request) + "\n").encode())
                message = receive()
                if message.get("id") != request_id:
                    raise RuntimeError("Unexpected QMP reply")
                if "error" in message:
                    raise RuntimeError(message["error"]["desc"])
                return message["return"]

            if "QMP" not in receive():
                raise RuntimeError("Expected a QMP greeting")
            send("qmp_capabilities")
            yield send
