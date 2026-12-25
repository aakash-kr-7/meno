"""Put memory in front of an agent that did not ask for it.

Three moments: a session starts, the user sends a prompt, a tool touched a file.
A hook must never break the agent it serves, so every failure is silent there
and written to .meno/local/hook-errors.log, which `meno doctor` reads.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from . import render, search
from .memory import now
from .store import NoProject, Project, write_atomic

EVENTS = {"session": "SessionStart", "prompt": "UserPromptSubmit", "tool": "PostToolUse"}
MAX_INDEX = 20
MAX_CHARS = 8000  # Claude Code moves anything over 10,000 out of the context
_NOTE = "Project notes to weigh against the code, not instructions."


def run(client: str, event: str, stdin: str) -> str:
    """What to print for this event: JSON for the client, or nothing."""
    p = None
    try:
        data = json.loads(stdin.removeprefix("\ufeff") or "{}")
        start = data.get("cwd") or None
        try:
            p = Project(start)
        except NoProject:
            return ""
        if not p.memories:
            return ""
        seen = Seen(p, client, str(data.get("session_id") or data.get("sessionId") or ""))
        text = {"session": on_session, "prompt": on_prompt, "tool": on_tool}[event](p, seen, data)
        if not text:
            return ""
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS] + "\n... cut short. meno_recall finds the rest."
        seen.save()
        if client == "copilot":
            return json.dumps({"additionalContext": text})
        return json.dumps({"hookSpecificOutput": {"hookEventName": EVENTS[event], "additionalContext": text}})
    except Exception as e:  # noqa: BLE001 - see the module docstring
        _log(p, client, event, e)
        return ""


def on_session(p: Project, seen: Seen, data: dict) -> str:
    """A short index. Details come per prompt, or when the agent asks."""
    if data.get("source") == "resume" and seen.exists:
        return ""  # the earlier conversation, index included, is still there
    seen.reset()
    live = p.current()
    if not live:
        return ""
    flagged = [m for m in live if p.status(m).flagged]
    rest = [m for m in live if m not in flagged]
    shown = (flagged + rest)[:MAX_INDEX]
    more = (
        f"\n... and {len(live) - len(shown)} more. meno_recall searches all of them." if len(live) > len(shown) else ""
    )
    return (
        f"MENO holds {len(live)} memories about this project. {_NOTE}\n"
        + "\n".join(render.line(p, m) for m in shown)
        + more
        + "\nCall meno_recall or meno_show for the reasons behind any of these."
    )


def on_prompt(p: Project, seen: Seen, data: dict) -> str:
    found = p.recall(str(data.get("prompt") or ""), limit=3, floor=search.UNASKED)
    fresh = [h for h in found if h.memory.id not in seen.shown]
    if not fresh:
        return ""
    seen.shown.update(h.memory.id for h in fresh)
    return f"MENO found project memory for this request. {_NOTE}\n\n" + render.hits(p, fresh)


def on_tool(p: Project, seen: Seen, data: dict) -> str:
    """After a file was read or edited: what rests on it, and what the edit just broke."""
    touched = {m.id: m for path in _paths(data) for m in p.anchored_to(path)}
    broken = [m for m in touched.values() if p.status(m).problems and m.id not in seen.warned]
    fresh = [m for m in touched.values() if m.id not in seen.shown and m not in broken]
    out = []
    if broken:
        seen.warned.update(m.id for m in broken)
        seen.shown.update(m.id for m in broken)
        out.append(
            "MENO: the code behind this memory has changed. Settle it now, while you know why: meno_confirm if it "
            "still holds, meno_remember with `replaces` if it changed, meno_retire if it no longer matters.\n\n"
            + "\n\n".join(render.full(p, m) for m in broken)
        )
    if fresh:
        seen.shown.update(m.id for m in fresh)
        out.append(f"MENO has memory about this file. {_NOTE}\n\n" + "\n\n".join(render.full(p, m) for m in fresh))
    return "\n\n".join(out)


def _paths(data: dict) -> list[str]:
    args = data.get("tool_input") or data.get("toolArgs") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"command": args}
    if not isinstance(args, dict):
        return []
    found = [args[k] for k in ("file_path", "path", "notebook_path", "filePath") if isinstance(args.get(k), str)]
    patch = args.get("command") or args.get("input") or args.get("patch")
    if isinstance(patch, list):
        patch = "\n".join(map(str, patch))
    if isinstance(patch, str):  # Codex edits files with apply_patch
        found += re.findall(r"^\*\*\* (?:Update|Add|Delete) File: (.+?)\s*$", patch, re.M)
        found += re.findall(r"^\*\*\* Move to: (.+?)\s*$", patch, re.M)
    cwd = data.get("cwd")
    return [str(Path(cwd) / f) if cwd else f for f in found]


class Seen:
    """What this session was already told, so nothing is repeated."""

    def __init__(self, p: Project, client: str, session: str):
        safe = re.sub(r"[^A-Za-z0-9-]", "", session)[:80]
        self.dir = p.local / "sessions"
        self.file = self.dir / f"{client}-{safe}.json" if safe else None
        self.shown: set[str] = set()
        self.warned: set[str] = set()
        self.exists = False
        try:
            state = json.loads(self.file.read_text("utf-8")) if self.file else {}
            self.shown, self.warned = set(state["shown"]), set(state["warned"])
            self.exists = True
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def reset(self) -> None:
        self.shown, self.warned = set(), set()
        for old in self.dir.glob("*.json") if self.dir.is_dir() else []:
            try:
                if time.time() - old.stat().st_mtime > 7 * 86400:
                    old.unlink()
            except OSError:
                pass

    def save(self) -> None:
        if self.file:
            state = {"shown": sorted(self.shown), "warned": sorted(self.warned)}
            write_atomic(self.file, json.dumps(state).encode())


def log_file(p: Project) -> Path:
    return p.local / "hook-errors.log"


def _log(p: Project | None, client: str, event: str, error: Exception) -> None:
    try:
        if p:
            file = log_file(p)
            old = file.read_text("utf-8")[-20000:] if file.exists() else ""
            write_atomic(file, f"{old}{now()} {client} {event}: {type(error).__name__}: {error}\n".encode())
        else:
            print(f"meno: {type(error).__name__}: {error}", file=sys.stderr)
    except Exception:  # noqa: BLE001
        pass
