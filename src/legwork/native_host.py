"""Tiny native-messaging host: disclose only the local bridge URL and bearer token."""
from __future__ import annotations

import json
import struct
import sys

from . import browser_bridge

MAX_MESSAGE = 1024 * 1024
HOST_NAME = "app.legwork.bridge"


def _read_message(stream):
    header = stream.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise ValueError("truncated native message header")
    length = struct.unpack("<I", header)[0]
    if length > MAX_MESSAGE:
        raise ValueError("native message too large")
    payload = stream.read(length)
    if len(payload) != length:
        raise ValueError("truncated native message")
    value = json.loads(payload.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("native message must be an object")
    return value


def _write_message(stream, value):
    payload = json.dumps(value, separators=(",", ":")).encode("utf-8")
    stream.write(struct.pack("<I", len(payload)) + payload)
    stream.flush()


def run(stdin=None, stdout=None) -> int:
    """Answer exactly one {type: hello} message; never log to stdout."""
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    try:
        message = _read_message(stdin)
        if message is None:
            return 0
        if message != {"type": "hello"}:
            return 1
        from . import native_messaging
        base = native_messaging.bridge_url()
        if not base:
            return 1
        _write_message(stdout, {"type": "hello", "base": base, "token": browser_bridge.get_token()})
        return 0
    except Exception:
        return 1
