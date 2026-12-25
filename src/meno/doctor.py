"""Find what is wrong and say how to fix it. Checks by doing, not by looking, wherever it can."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import __version__, hooks, install
from .store import NoProject, Project


@dataclass
class Check:
    ok: bool | None  # None: worth knowing, not a fault
    what: str
    fix: str = ""


def diagnose(start: str | None = None) -> list[Check]:
    out = [Check(sys.version_info >= (3, 11), f"Python {sys.version.split()[0]}", "MENO needs Python 3.11 or newer")]
    exe = shutil.which("meno")
    out.append(_on_path(exe))
    try:
        p = Project(start)
    except NoProject as e:
        return [*out, Check(False, "no project here", str(e))]
    out.append(Check(True, f"project {p.root}, {len(p.current())} current memories"))
    out.append(_writable(p))
    if p._git_ignores(".meno/memory/x.md"):
        out.append(
            Check(None, "git ignores .meno/memory, so memories stay on this machine", "Change .gitignore to share them")
        )
    for file, why in p.broken:
        out.append(Check(False, f"{_rel(p, file)} {why}", "Edit the file. Until then this memory is ignored"))
    for id in sorted(p._cycles):
        name = _rel(p, p.memories[id].file)
        out.append(Check(False, f"{name} is part of a circle of `replaces`", "Remove the wrong id from `replaces`"))
    out += _clients(p)
    if exe:
        out.append(_server(p, exe))
        out.append(_hook(p, exe))
    log = hooks.log_file(p)
    if log.exists():
        last = log.read_text("utf-8", "replace").strip().splitlines()[-1]
        out.append(Check(False, f"a hook failed: {last}", f"Fix the cause, then delete {_rel(p, log)}"))
    if flagged := p.flagged():
        ids = ", ".join(m.id for m in flagged[:8])
        out.append(Check(None, f"{len(flagged)} memories need a look: {ids}", "`meno list --flagged` says why"))
    return out


def _rel(p: Project, file: Path) -> str:
    return file.relative_to(p.root).as_posix()


def _on_path(exe: str | None) -> Check:
    fix = "Run `uv tool update-shell`, then open a new terminal and restart your editor"
    if not exe:
        return Check(False, "the `meno` command is not on PATH, so no agent can start it", fix)
    try:
        said = _run([exe, "--version"]).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return Check(False, f"{exe} does not run: {e}", "Reinstall MENO")
    if said != f"meno {__version__}":
        found = said.splitlines()[0][:60] if said else "nothing"
        fix = f"Another `meno` comes first on PATH. It answered {found!r}. Remove it or move it down"
        return Check(False, f"{exe} is not this MENO ({__version__})", fix)
    return Check(True, f"meno {__version__} at {exe}")


def _writable(p: Project) -> Check:
    try:
        p.prepare()
        probe = p.local / ".probe"
        probe.write_text("x")
        probe.unlink()
        return Check(True, ".meno is writable")
    except OSError as e:
        return Check(False, f".meno is not writable: {e.strerror}", f"Give yourself write access to {p.root}")


def _clients(p: Project) -> list[Check]:
    out = []
    wanted = set(install.Ledger(p).files)
    for key, c in install.CLIENTS.items():
        wrong = install.connected(p.root, key)
        if len(wrong) == len(c.targets) and not wanted & {t.path for t in c.targets}:
            if key in install.detect(p.root):
                out.append(
                    Check(None, f"{c.name} is here but not connected", f"`meno setup --for {key}` if you want it")
                )
            continue
        for t, why in wrong:
            out.append(Check(False, f"{c.name}: {t.path} {why}", f"Run `meno setup --for {key}`"))
        if not wrong:
            out.append(Check(True, f"{c.name} is connected. {c.unasked}"))
        if key == "claude" and (off := _claude_switched_off(p.root)):
            out.append(off)
    if not any(c.ok is not None for c in out):
        out.append(Check(False, "no coding agent is connected", "Run `meno setup`"))
    return out


def _claude_switched_off(root: Path) -> Check | None:
    hooks_off = None
    for name in ("settings.json", "settings.local.json"):  # the second one wins
        try:
            data = json.loads((root / ".claude" / name).read_text("utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if "meno" in (data.get("disabledMcpjsonServers") or []):
            fix = (
                f"Take meno out of disabledMcpjsonServers in .claude/{name}, or run `claude mcp reset-project-choices`"
            )
            return Check(False, "Claude Code was told to reject the meno server", fix)
        if "disableAllHooks" in data:
            hooks_off = name if data["disableAllHooks"] else None
    if hooks_off:
        return Check(False, "Claude Code hooks are switched off", f"Remove disableAllHooks from .claude/{hooks_off}")
    return None


def _run(cmd: list[str], stdin: str = "", cwd: Path | None = None, timeout: int = 20) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, input=stdin, cwd=cwd, timeout=timeout, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def _server(p: Project, exe: str) -> Check:
    """Start the server the way an agent does and ask it for its tools."""
    hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "meno-doctor", "version": "1"}}
    try:
        proc = subprocess.Popen(
            [exe, "mcp", "--project", str(p.root)], text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )  # fmt: skip
    except OSError as e:
        return Check(False, f"the MCP server does not start: {e}", "Reinstall MENO")
    import threading

    timer = threading.Timer(20, proc.kill)
    timer.start()
    try:
        began = time.perf_counter()
        for n, (method, params) in enumerate([("initialize", hello), ("tools/list", {})], 1):
            if n == 2:
                proc.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
            proc.stdin.flush()
            reply = json.loads(proc.stdout.readline() or "{}")
        count = len(reply["result"]["tools"])
        return Check(True, f"the MCP server answers with {count} tools in {time.perf_counter() - began:.1f}s")
    except (OSError, ValueError, KeyError):
        return Check(
            False, "the MCP server starts but does not answer", "Run `meno mcp` in a terminal to see its error"
        )
    finally:
        timer.cancel()
        proc.kill()
        proc.communicate()


def _hook(p: Project, exe: str) -> Check:
    began = time.perf_counter()
    try:
        done = _run([exe, "hook", "claude", "session"], json.dumps({"cwd": str(p.root)}), p.root)
        took = time.perf_counter() - began
        if done.returncode == 0 and (not done.stdout.strip() or json.loads(done.stdout)):
            return Check(True, f"the session hook answers in {took:.1f}s")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return Check(
        False, "the session hook does not answer", "Run `meno hook claude session` with {} as input to see why"
    )
