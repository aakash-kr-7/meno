"""Connect MENO to the coding agents used in a project, and disconnect it again.

Only files inside the project are touched. Every edited file is backed up first.
Uninstall restores the exact original if nobody edited the file since, and
otherwise takes out only what MENO put in.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .store import Project, write_atomic

RULE = """\
---
description: Project memory shared by every coding agent
alwaysApply: true
---
This project keeps its decisions, conventions and known traps in MENO.
Before you choose an approach or debug something, call the `meno_recall` tool with what you are about to do.
When a decision is made or reversed, or a bug turns out to have a cause that was not obvious, call `meno_remember`.
If a result says CHECK FIRST, read the code it points at before relying on it.
"""
_TOML_START, _TOML_END = "# >>> meno (added by `meno setup`)", "# <<< meno"
_CODEX_TOML = f'{_TOML_START}\n[mcp_servers.meno]\ncommand = "meno"\nargs = ["mcp"]\n{_TOML_END}\n'


class CannotEdit(Exception):
    pass


@dataclass
class Target:
    """One file, how to put MENO in and how to take it out. Both work on the text."""

    path: str
    add: Callable[[str], str]
    remove: Callable[[str], str]
    by_hand: str  # what to paste when the file cannot be edited safely
    fresh: str | None = None  # for a file that is wholly MENO's: what this version would write


@dataclass
class Client:
    name: str
    binary: tuple[str, ...]
    folder: str
    targets: list[Target]
    after: str
    unasked: str  # what reaches the agent without it asking, said plainly


# --- editing text ----------------------------------------------------------


def _json_edit(change: Callable[[dict], None]) -> Callable[[str], str]:
    def edit(text: str) -> str:
        try:
            data = json.loads(text) if text.strip() else {}
        except ValueError:
            raise CannotEdit("it is not plain JSON, perhaps because it has comments") from None
        if not isinstance(data, dict):
            raise CannotEdit("it does not hold a JSON object")
        before = copy.deepcopy(data)
        try:
            change(data)
        except (AttributeError, TypeError):
            raise CannotEdit("its contents are not laid out as expected") from None
        if data == before:
            return text
        found = re.search(r"\n([ \t]+)\S", text)
        out = json.dumps(data, indent=found[1] if found else "  ", ensure_ascii=False)
        try:
            out.encode()
        except UnicodeEncodeError:
            raise CannotEdit("it holds text that is not valid Unicode") from None
        return out + ("\n" if text.endswith("\n") or not text else "")

    return edit


def _server(path: str, key: str, entry: dict) -> Target:
    def add(d: dict) -> None:
        servers = d.setdefault(key, {})
        # Keep what someone added by hand, such as env, and correct only what we own.
        servers["meno"] = {**servers.get("meno", {}), **entry}

    def remove(d: dict) -> None:
        if d.get(key, {}).pop("meno", None) is not None and not d[key]:
            del d[key]

    return Target(path, _json_edit(add), _json_edit(remove), json.dumps({key: {"meno": entry}}, indent=2))


def _is_ours(handler: dict) -> bool:
    """Only the exact commands MENO writes. A user's own hook may well mention meno."""
    if "args" in handler:
        return handler.get("command") == "meno" and handler["args"][:1] == ["hook"] and len(handler["args"]) == 3
    line = str(handler.get("command") or "")
    return re.fullmatch(r"meno hook (claude|codex|copilot) (session|prompt|tool|stop)", line) is not None


def _hooks(path: str, groups: dict[str, dict]) -> Target:
    """Claude Code and Codex share this layout: event -> groups -> handlers."""

    def remove(d: dict) -> None:
        hooks = d.get("hooks", {})
        for event in list(hooks):
            kept = []
            for group in hooks[event]:
                left = [h for h in group.get("hooks", []) if not _is_ours(h)]
                if left or not group.get("hooks"):
                    kept.append({**group, "hooks": left} if "hooks" in group else group)
            if kept:
                hooks[event] = kept
            elif hooks[event]:
                del hooks[event]
        if "hooks" in d and not hooks:
            del d["hooks"]

    def add(d: dict) -> None:
        current = d.get("hooks", {})
        if all(
            [g for g in current.get(e, []) if any(map(_is_ours, g.get("hooks", [])))] == [w] for e, w in groups.items()
        ):
            return
        remove(d)
        for event, group in groups.items():
            d.setdefault("hooks", {}).setdefault(event, []).append(copy.deepcopy(group))

    return Target(
        path, _json_edit(add), _json_edit(remove), json.dumps({"hooks": {e: [g] for e, g in groups.items()}}, indent=2)
    )


def _own_file(path: str, content: str) -> Target:
    """A file that is MENO's alone. Once a person has edited it, it is theirs."""

    def add(text: str) -> str:
        if text.strip() and "meno" not in text:
            raise CannotEdit("a file that is not MENO's is already there")
        return text if text.strip() else content

    def remove(text: str) -> str:
        if text != content:
            raise CannotEdit("it was edited after setup")
        return ""

    return Target(path, add, remove, content, fresh=content)


def _codex_toml() -> Target:
    ours = tomllib.loads(_CODEX_TOML)["mcp_servers"]["meno"]
    table = re.compile(r"^\[mcp_servers\.meno(?:\.[^\]\n]*)?\][^\n]*\n(?:(?!\[|# <<< meno)[^\n]*\n?)*", re.M)

    def add(text: str) -> str:
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            raise CannotEdit("it is not valid TOML") from None
        there = data.get("mcp_servers", {}).get("meno")
        if there is not None:
            if {k: there.get(k) for k in ours} != ours or there.get("enabled") is False:
                raise CannotEdit("it already has another [mcp_servers.meno]. Replace that table")
            return text
        out = text + ("\n" if text and not text.endswith("\n") else "") + ("\n" if text else "") + _CODEX_TOML
        try:
            tomllib.loads(out)
        except tomllib.TOMLDecodeError:
            raise CannotEdit("it defines mcp_servers in a way that a table cannot be added to") from None
        return out

    def remove(text: str) -> str:
        if _CODEX_TOML in text:
            return text.replace("\n" + _CODEX_TOML, "").replace(_CODEX_TOML, "")
        text = table.sub("", text)  # someone wrote between our lines: take out our table and markers only
        return "".join(x for x in text.splitlines(True) if x.strip() not in (_TOML_START, _TOML_END))

    return Target(".codex/config.toml", add, remove, _CODEX_TOML)


# --- the clients -----------------------------------------------------------


def _claude_hook(event: str, matcher: str = "") -> dict:
    handler = {"type": "command", "command": "meno", "args": ["hook", "claude", event], "timeout": 10}
    return {**({"matcher": matcher} if matcher else {}), "hooks": [handler]}


def _codex_hook(event: str, matcher: str = "") -> dict:
    handler = {"type": "command", "command": f"meno hook codex {event}", "timeout": 10}
    return {**({"matcher": matcher} if matcher else {}), "hooks": [handler]}


def _copilot_hook(event: str) -> list[dict]:
    line = f"meno hook copilot {event}"
    return [{"type": "command", "bash": line, "powershell": line, "timeoutSec": 10}]


_STDIO = {"type": "stdio", "command": "meno", "args": ["mcp"]}
_WORKSPACE = {"type": "stdio", "command": "meno", "args": ["mcp", "--project", "${workspaceFolder}"]}

CLIENTS = {
    "claude": Client(
        "Claude Code", ("claude",), ".claude",
        [
            _server(".mcp.json", "mcpServers", _STDIO),
            _hooks(".claude/settings.json", {
                "SessionStart": _claude_hook("session"),
                "UserPromptSubmit": _claude_hook("prompt"),
                "PostToolUse": _claude_hook("tool", "Read|Edit|MultiEdit|Write|NotebookEdit"),
                "Stop": _claude_hook("stop"),
            }),
        ],
        "Start `claude` here and approve the meno server when it asks. It asks once.",
        "Memory arrives unasked at session start, on each prompt, and after a file is read or edited.",
    ),
    "codex": Client(
        "Codex", ("codex",), ".codex",
        [
            _codex_toml(),
            _hooks(".codex/hooks.json", {
                "SessionStart": _codex_hook("session"),
                "UserPromptSubmit": _codex_hook("prompt"),
                "PostToolUse": _codex_hook("tool", "Edit|Write"),
                "Stop": _codex_hook("stop"),
            }),
        ],
        "Start `codex` here, trust the project, then run /hooks and trust the four meno hooks. "
        "Codex skips them until you do.",
        "Once you trust the hooks, memory arrives unasked at session start, on each prompt, and after an edit.",
    ),
    "vscode": Client(
        "VS Code Copilot", ("code",), ".vscode",
        [
            _server(".vscode/mcp.json", "servers", _WORKSPACE),
            _own_file(".github/hooks/meno.json", json.dumps({"version": 1, "hooks": {
                "sessionStart": _copilot_hook("session"), "postToolUse": _copilot_hook("tool"),
                "userPromptSubmitted": _copilot_hook("prompt"), "agentStop": _copilot_hook("stop"),
            }}, indent=2) + "\n"),
        ],
        "Open the folder in VS Code and start the meno server from .vscode/mcp.json when asked.",
        "Memory arrives unasked at session start and after a file is read or edited. Copilot ignores prompt hooks.",
    ),
    "cursor": Client(
        "Cursor", ("cursor",), ".cursor",
        [_server(".cursor/mcp.json", "mcpServers", _WORKSPACE), _own_file(".cursor/rules/meno.mdc", RULE)],
        "Open the folder in Cursor and switch the meno server on under Settings, MCP.",
        "Memory does not arrive unasked. A rule tells the agent to look it up, and it may forget to.",
    ),
}  # fmt: skip


def detect(root: Path) -> list[str]:
    return [k for k, c in CLIENTS.items() if (root / c.folder).is_dir() or any(map(shutil.which, c.binary))]


def connected(root: Path, key: str) -> list[tuple[Target, str]]:
    """Files that are not as setup would leave them, and what is wrong with each."""
    out = []
    for t in CLIENTS[key].targets:
        file = root / t.path
        text = _read(file) if file.exists() else None
        try:
            if text is None:
                out.append((t, "is missing"))
            elif t.add(text) != text:
                out.append((t, "does not have the current meno entry"))
        except CannotEdit as e:
            out.append((t, f"cannot be checked: {e}"))
    return out


# --- setup and uninstall ---------------------------------------------------


def _read(file: Path) -> str:
    return file.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Ledger:
    """What setup did, so that uninstall can undo it. Lives in .meno/local, on this machine only."""

    def __init__(self, p: Project):
        self.dir = p.local / "backup"
        self.file = p.local / "install.json"
        try:
            self.files: dict[str, dict] = json.loads(self.file.read_text("utf-8"))
        except (OSError, ValueError):
            self.files = {}

    def save(self) -> None:
        write_atomic(self.file, json.dumps(self.files, indent=2).encode())


def setup(p: Project, key: str) -> list[str]:
    """Connect one client. Returns lines that say what was done."""
    ledger, said = Ledger(p), []
    p.prepare()
    for t in CLIENTS[key].targets:
        file = p.root / t.path
        before = file.read_bytes() if file.exists() else None
        try:
            text = _read(file) if before is not None else ""
            after = t.add(text)
            if t.fresh and before and _sha(before) == ledger.files.get(t.path, {}).get("sha"):
                after = t.fresh  # untouched since an earlier version wrote it
        except UnicodeDecodeError:
            after, text = None, ""
            problem = "it is not UTF-8 text"
        except CannotEdit as e:
            after, problem = None, str(e)
        if after is None:
            said.append(f"FAILED  {t.path}: {problem}. Nothing was changed. Add this by hand:\n{t.by_hand}")
            continue
        if before is not None and after == text:
            said.append(f"ok      {t.path} was already set up")
            continue
        data = after.encode()
        if before is not None and b"\r\n" in before:
            data = data.replace(b"\n", b"\r\n")
        entry, kept = ledger.files.get(t.path), ""
        if entry is None:
            entry = {"created": before is None}
            if before is not None:
                write_atomic(ledger.dir / t.path, before)
                kept = f", original kept in .meno/local/backup/{t.path}"
        elif before is not None and entry.get("sha") != _sha(before):
            entry["mixed"] = True  # edited by someone since, so the backup is no longer the whole story
        entry["sha"] = _sha(data)
        ledger.files[t.path] = entry
        ledger.save()
        write_atomic(file, data)
        said.append(f"{'created' if before is None else 'edited '} {t.path}{kept}")
    return said


def uninstall(p: Project) -> list[str]:
    """Undo setup for every client. Memories are the user's and stay."""
    ledger, said, merged = Ledger(p), [], False
    for t in [t for c in CLIENTS.values() for t in c.targets]:
        file, entry = p.root / t.path, ledger.files.pop(t.path, None)
        if not file.exists():
            continue
        now = file.read_bytes()
        backup = ledger.dir / t.path
        untouched = entry and not entry.get("mixed") and entry.get("sha") == _sha(now)
        if untouched and entry["created"]:
            _delete(file, p.root)
            said.append(f"removed  {t.path}")
        elif untouched and backup.exists():
            write_atomic(file, backup.read_bytes())
            said.append(f"restored {t.path}")
        else:
            try:
                text = _read(file)
                after = t.remove(text)
            except (CannotEdit, UnicodeDecodeError) as e:
                if t.fresh:
                    said.append(f"KEPT     {t.path}: {e}. Delete it if you do not need it")
                elif b"meno" in now:
                    said.append(f"FAILED   {t.path}: {e}. Take the meno entry out by hand")
                continue
            if after == text:
                continue
            if after.strip() in ("", "{}"):
                _delete(file, p.root)
                said.append(f"removed  {t.path}")
                continue
            data = after.encode()
            write_atomic(file, data.replace(b"\n", b"\r\n") if b"\r\n" in now else data)
            said.append(f"cleaned  {t.path}, other settings kept")
            merged |= backup.exists()
    if any(line.startswith("FAILED") for line in said):
        return said
    if merged:  # what was there before setup cannot be told apart from later edits, so keep it to compare
        ledger.save()
        said.append("The files as they were before setup are still in .meno/local/backup")
    else:
        shutil.rmtree(p.local, ignore_errors=True)
        if p.dir.is_dir() and not any(p.dir.iterdir()):
            shutil.rmtree(p.dir.parent, ignore_errors=True)
    return said


def _delete(file: Path, root: Path) -> None:
    """Delete a file, and the folders this leaves empty."""
    file.unlink()
    for d in file.parents:
        if d == root or any(d.iterdir()):
            break
        d.rmdir()
