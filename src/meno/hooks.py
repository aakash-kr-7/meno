"""Put memory in front of an agent that did not ask for it, and get decisions written down.

Four moments: a session starts, the user sends a prompt, a tool touched a file, a turn ends.
A hook must never break the agent it serves, so every failure is silent there
and written to .meno/local/hook-errors.log, which `meno doctor` reads.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from . import render, search
from .memory import Memory, now
from .store import NoProject, Project, find_root, has_memory, write_atomic

EVENTS = {"session": "SessionStart", "prompt": "UserPromptSubmit", "tool": "PostToolUse", "stop": "Stop"}
MAX_INDEX = 20
MAX_CHARS = 8000  # Claude Code moves anything over 10,000 out of the context

# How people word a choice, a rule or a reversal. Misses are cheap, and so are false
# alarms: the agent is asked once whether there is anything to keep.
_SETTLES = re.compile(
    r"""\b(?:let['\u2019]?s\ (?!see|look|check|start|begin|try|debug|fix|talk|discuss|think|find|test|run|say|get|continue|review)\w+
    | (?:we|i)(?:['\u2019]ve|\ have)?\ (?:just\ )?(?:decided|chose|agreed|settled|rejected|ruled\ out)
    | (?:we|i)(?:['\u2019]re|\ are|\ am|['\u2019]m)?\ (?:going\ (?:with|to\ use)|switching|moving|dropping|sticking|not\ using)
    | (?:never|always|do\ not|don['\u2019]?t)\ use | no\ longer\ use
    | (?:should|must)(?:\ not|n['\u2019]t|\ never) | i['\u2019]d\ rather | from\ now\ on
    | (?:go|went)\ with | (?:switch|move|migrate|revert)\ (?:\w+\ ){0,3}?to | (?:stored|kept)\ in
    | \w+\ it\ is(?=\s*(?:[.,!]|$))
    )\b | \b\w+\ it\ is\s*[.,!]?\s*$
    | ^\s*(?:never|always)\ (?!mind)\w
    | ^\s*(?:please\ )?(?:use|keep|prefer|pick)\ [^\n.?]*?(?:\bnot\b|\binstead\b|\brather\b|\ for\ th|\bhere\b)""",
    re.I | re.X,
)


def run(client: str, event: str, stdin: str) -> str:
    """What to print for this event: JSON for the client, or nothing."""
    p = None
    try:
        data = json.loads(stdin.removeprefix("\ufeff") or "{}")
        p = _project(event, data)
        if p is None:
            return ""  # hooks from a shared config, in a project that does not use MENO
        seen = Seen(p, client, str(data.get("session_id") or data.get("sessionId") or ""))
        text = {"session": on_session, "prompt": on_prompt, "tool": on_tool, "stop": on_stop}[event](p, seen, data)
        seen.save()
        if not text:
            return ""
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS] + "\n... cut short. meno_recall finds the rest."
        if event == "stop" and client != "claude":
            return json.dumps({"decision": "block", "reason": text})
        if client == "copilot":
            return json.dumps({"additionalContext": text})
        return json.dumps({"hookSpecificOutput": {"hookEventName": EVENTS[event], "additionalContext": text}})
    except Exception as e:  # noqa: BLE001 - see the module docstring
        _log(p, client, event, e)
        return ""


def _project(event: str, data: dict) -> Project | None:
    """The project this is about. An agent's working directory wanders, so it is asked last."""
    places = [os.environ.get("CLAUDE_PROJECT_DIR"), data.get("cwd"), os.getcwd()]
    if event == "tool":
        places = [str(Path(f).parent) for f in _paths(data)] + places
    for place in places:
        if isinstance(place, str) and place:
            try:
                root = find_root(place)
            except (NoProject, OSError, ValueError):
                continue
            if has_memory(root):
                return Project(root)
    return None


def on_session(p: Project, seen: Seen, data: dict) -> str:
    """A short index. Details come per prompt, or when the agent asks."""
    if data.get("source") == "resume" and seen.exists:
        return ""  # the earlier conversation, index included, is still there
    seen.reset()
    live = p.current()
    if not live:
        return render.unreadable(p)
    flagged = [m for m in live if p.status(m).flagged]
    rest = [m for m in live if m not in flagged]
    shown = (flagged + rest)[:MAX_INDEX]
    more = (
        f"\n... and {len(live) - len(shown)} more. meno_recall searches all of them." if len(live) > len(shown) else ""
    )
    return (
        f"MENO holds {len(live)} memor{'y' if len(live) == 1 else 'ies'} about this project. {render.NOTE}\n"
        + "\n".join(render.line(p, m) for m in shown)
        + more
        + "\nCall meno_recall or meno_show for the reasons behind any of these."
        + (f"\n{render.unreadable(p)}" if p.broken else "")
    )


def on_prompt(p: Project, seen: Seen, data: dict) -> str:
    prompt = str(data.get("prompt") or "")
    out = []
    fresh = [h for h in p.recall(prompt, limit=3, floor=search.UNASKED) if seen.news(p, h.memory)]
    if fresh:
        out.append(
            f"MENO found project memory for this request. {render.NOTE}\n\n{render.hits(p, fresh)}\n\n"
            "If the user's message changes any of this, it stays wrong for every later session until meno_remember is "
            "called with `replaces`."
        )
    seen.owed = _fingerprint(p) if _settles(prompt) else None
    if seen.owed is not None:
        out.append(
            "This message seems to settle something about the project. If later sessions would need it, it belongs in "
            "MENO: meno_remember, with the reason and what was rejected."
        )
    return "\n\n".join(out)


def _settles(prompt: str) -> bool:
    """People state decisions around what they paste, not in the middle of it."""
    parts = [prompt] if len(prompt) <= 1500 else [prompt[:300], prompt[-300:]]
    return any(_SETTLES.search(part) for part in parts)


def on_stop(p: Project, seen: Seen, data: dict) -> str:
    """Ask once, and only if the prompt seemed to settle something and nothing was saved."""
    owed, seen.owed = seen.owed, None
    if owed is None or data.get("stop_hook_active") or _fingerprint(p) != owed:
        return ""
    return (
        "The user's message seemed to settle something, and nothing was saved to MENO this turn. If the choice and its "
        "reason would matter to a later session, save it now with meno_remember, with evidence pointing at the code. "
        "If not, there is nothing more to do. Either way, do not repeat your answer."
    )


def on_tool(p: Project, seen: Seen, data: dict) -> str:
    """After a file was read or edited: what rests on it, and what the edit just broke."""
    touched = {m.id: m for path in _paths(data) for m in p.anchored_to(path)}
    news = [m for m in touched.values() if seen.news(p, m)]
    broken = [m for m in news if p.status(m).problems]
    fresh = [m for m in news if m not in broken]
    out = []
    if broken:
        out.append(
            "MENO: the code behind this memory has changed. Settle it now, while you know why: meno_confirm if it "
            "still holds, meno_remember with `replaces` if it changed, meno_retire if it no longer matters. "
            + render.NOTE
            + "\n\n"
            + "\n\n".join(render.full(p, m) for m in broken)
        )
    if fresh:
        out.append(
            f"MENO has memory about this file. {render.NOTE}\n\n" + "\n\n".join(render.full(p, m) for m in fresh)
        )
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


def _fingerprint(p: Project) -> str:
    """Changes when any memory is added, confirmed, retired or edited."""
    return "|".join(sorted(f"{f.name}:{f.stat().st_mtime_ns}" for f in p.dir.glob("*.md")))


class Seen:
    """What this session was already told, so nothing is repeated."""

    def __init__(self, p: Project, client: str, session: str):
        safe = re.sub(r"[^A-Za-z0-9-]", "", session)[:80]
        self.p, self.dir = p, p.local / "sessions"
        self.file = self.dir / f"{client}-{safe}.json" if safe else None
        self.shown: set[str] = set()
        self.warned: set[str] = set()
        self.owed: str | None = None  # the state of the memory folder when the user seemed to settle something
        self.exists = False
        try:
            state = json.loads(self.file.read_text("utf-8")) if self.file else {}
            self.shown, self.warned = set(state["shown"]), set(state["warned"])
            self.owed = state.get("owed")
            self.exists = True
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def news(self, p: Project, m: Memory) -> bool:
        """Whether to show this memory now: it is new to the session, or it broke since it was shown."""
        flagged = p.status(m).flagged
        new = m.id not in self.shown or (flagged and m.id not in self.warned)
        self.shown.add(m.id)
        (self.warned.add if flagged else self.warned.discard)(m.id)
        return new

    def reset(self) -> None:
        self.shown, self.warned, self.owed = set(), set(), None
        for old in self.dir.glob("*.json") if self.dir.is_dir() else []:
            try:
                if time.time() - old.stat().st_mtime > 7 * 86400:
                    old.unlink()
            except OSError:
                pass

    def save(self) -> None:
        if self.file:
            self.p.prepare()
            state = {"shown": sorted(self.shown), "warned": sorted(self.warned), "owed": self.owed}
            write_atomic(self.file, json.dumps(state).encode())


def log_file(p: Project) -> Path:
    return p.local / "hook-errors.log"


def _log(p: Project | None, client: str, event: str, error: Exception) -> None:
    try:
        if p:
            p.prepare()
            file = log_file(p)
            old = file.read_text("utf-8")[-20000:] if file.exists() else ""
            write_atomic(file, f"{old}{now()} {client} {event}: {type(error).__name__}: {error}\n".encode())
        else:
            print(f"meno: {type(error).__name__}: {error}", file=sys.stderr)
    except Exception:  # noqa: BLE001
        pass
