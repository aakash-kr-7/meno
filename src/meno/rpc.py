"""Start the MCP server the way an agent does and talk to it. Used by `meno doctor` and `meno demo`."""

from __future__ import annotations

import json
import subprocess
import threading


class Server:
    """One server process. Every reply is waited for, and a server that hangs is killed after `timeout` seconds."""

    def __init__(self, command: list[str], name: str, timeout: int = 20):
        self.proc = subprocess.Popen(
            [*command], text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        self._timer = threading.Timer(timeout, self.proc.kill)
        self._timer.daemon = True
        self._timer.start()
        self._sent = 0
        self._name = name

    def __enter__(self) -> Server:
        return self

    def __exit__(self, *_) -> None:
        self._timer.cancel()
        self.proc.kill()
        self.proc.communicate()

    def hello(self) -> None:
        client = {"name": self._name, "version": "1"}
        self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client})
        self._send({"method": "notifications/initialized"})

    def ask(self, method: str, params: dict) -> dict:
        self._sent += 1
        self._send({"id": self._sent, "method": method, "params": params})
        return json.loads(self.proc.stdout.readline() or "{}")["result"]

    def call(self, tool: str, **args) -> str:
        return self.ask("tools/call", {"name": tool, "arguments": args})["content"][0]["text"]

    def _send(self, message: dict) -> None:
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.proc.stdin.flush()
