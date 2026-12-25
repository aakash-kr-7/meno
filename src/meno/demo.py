"""`meno demo`: the whole loop in a throwaway folder, with nothing faked.

Two server processes stand in for two agents. The scenes are fixed, the replies are
whatever the server and the hook answer, and each reply is checked before it is shown.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .rpc import Server

BEFORE = """\
import sqlite3


def connect():
    db = sqlite3.connect("todos.db", timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    return db
"""
AFTER = """\
import os

import psycopg


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"])
"""
SQLITE = {
    "kind": "decision",
    "title": "Keep todos in SQLite",
    "body": "Two processes write at once, and a JSON file lost writes.",
    "cues": ["which database do we use", "where is the data stored"],
    "evidence": ["src/storage.py:5-6"],
}
POSTGRES = {
    "kind": "decision",
    "title": "Keep todos in Postgres",
    "body": "Todos are shared between two laptops, which a local file cannot do.",
    "cues": ["sync todos between machines"],
    "evidence": ["src/storage.py:7"],
}
MENO = [sys.executable, "-m", "meno"]


class Broke(Exception):
    pass


class Screen:
    def __init__(self) -> None:
        self.colour = not os.environ.get("NO_COLOR") and (sys.stdout.isatty() or bool(os.environ.get("FORCE_COLOR")))
        if self.colour and os.name == "nt":
            os.system("")  # switches the Windows console to understanding colour codes
        self.scene_number = 0

    def _say(self, text: str, code: str) -> None:
        print(f"\x1b[{code}m{text}\x1b[0m" if self.colour and code else text, flush=True)

    def scene(self, text: str) -> None:
        self.scene_number += 1
        print(flush=True)
        self._say(f"{self.scene_number}. {text}", "1")

    def typed(self, text: str) -> None:
        self._say(f"   > {text}", "36")

    def reply(self, *lines: str) -> None:
        for line in lines:
            self._say(f"   {line}", "33" if line.startswith(("CHECK FIRST", "NOT SAVED")) else "")

    def quiet(self, text: str) -> None:
        self._say(text, "2")


def _expect(text: str, *wanted: str) -> str:
    for w in wanted:
        if w not in text:
            raise Broke(f"expected {w!r} in the reply, and got:\n{text}")
    return text


def _pick(text: str, *starts: str) -> list[str]:
    """The lines of a reply that begin with one of `starts`, in the order they came."""
    return [s for line in text.splitlines() if (s := line.strip()).startswith(starts)]


def _title(text: str) -> str:
    """'[k3f9a2] decision: Keep todos in SQLite' from a reply."""
    return next(line.strip() for line in text.splitlines() if line.strip().startswith("["))


def _hook(root: Path) -> str:
    """What Claude Code would be told after editing the file."""
    event = {"session_id": "demo", "cwd": str(root), "tool_input": {"file_path": str(root / "src" / "storage.py")}}
    done = subprocess.run(
        [*MENO, "hook", "claude", "tool"], input=json.dumps(event), capture_output=True, text=True, encoding="utf-8"
    )
    return json.loads(done.stdout or "{}").get("hookSpecificOutput", {}).get("additionalContext", "")


def play(root: Path, screen: Screen) -> None:
    code = root / "src" / "storage.py"
    code.parent.mkdir(parents=True)
    (root / ".meno" / "memory").mkdir(parents=True)
    code.write_text(BEFORE, "utf-8")
    server = [*MENO, "mcp", "--project", str(root)]
    with Server(server, "first-agent", 60) as first, Server(server, "second-agent", 60) as second:
        first.hello()
        second.hello()

        screen.scene("One agent makes a decision and saves it with the code behind it")
        screen.typed(f'meno_remember "{SQLITE["title"]}" {SQLITE["evidence"][0]}')
        said = _expect(first.call("meno_remember", **SQLITE), "Saved.", "still matches")
        old = _title(said)[1:7]
        screen.reply("Saved.", _title(said), *_pick(said, "Evidence"))

        screen.scene("Another agent, in another process, is about to change the storage")
        screen.typed('meno_recall "can two processes write todos at once?"')
        said = _expect(
            second.call("meno_recall", query="can two processes write todos at once?"), SQLITE["title"], "still matches"
        )
        screen.reply(_title(said), SQLITE["body"], *_pick(said, "Matched"))

        screen.scene("It asks about something nobody has decided")
        screen.typed('meno_recall "centre the login button"')
        said = _expect(second.call("meno_recall", query="centre the login button"), "Nothing relevant is recorded.")
        screen.reply(said)

        screen.scene("The code moves to Postgres. The edit hook notices")
        code.write_text(AFTER, "utf-8")
        said = _expect(_hook(root), "CHECK FIRST", old)
        flag = _pick(said, "CHECK FIRST")[0]
        screen.reply(*flag.replace(". Look", ".\nLook").splitlines())

        screen.scene("A decision that contradicts the old one is held back")
        screen.typed(f'meno_remember "{POSTGRES["title"]}"')
        said = _expect(second.call("meno_remember", **POSTGRES), "NOT SAVED YET", old)
        screen.reply(_pick(said, "NOT SAVED")[0], _title(said))
        screen.typed(f'meno_remember "{POSTGRES["title"]}" replaces {old}')
        said = _expect(second.call("meno_remember", **POSTGRES, replaces=[old]), "Saved.", f"Replaces: [{old}]")
        screen.reply("Saved.")

        screen.scene("The first agent asks in the old words and gets the new answer")
        screen.typed('meno_recall "why sqlite?"')
        said = _expect(first.call("meno_recall", query="why sqlite?"), POSTGRES["title"], "in the memory it replaced")
        if _title(said)[1:7] == old:
            raise Broke(f"the replaced decision came back:\n{said}")
        screen.reply(_title(said), POSTGRES["body"])


def run(keep: bool = False) -> int:
    screen, began = Screen(), time.perf_counter()
    base = Path(tempfile.mkdtemp(prefix="meno demo "))
    screen.quiet("Two real MENO servers, one throwaway folder. The replies are live.")
    try:
        play(base, screen)
    except (Broke, OSError, ValueError, KeyError, StopIteration) as e:
        print(f"\nThe demo broke in scene {screen.scene_number}: {type(e).__name__}: {e}", file=sys.stderr)
        print(f"The folder is still there: {base}\n`meno doctor` in a project says more.", file=sys.stderr)
        return 1
    print()
    took = f"All {screen.scene_number} replies were as they should be, in {time.perf_counter() - began:.1f}s."
    if keep:
        screen.quiet(f"{took}\nKept for you to look at: {base}")
    else:
        shutil.rmtree(base, ignore_errors=True)
        screen.quiet(f"{took} The folder is gone.\nNext: `meno setup` in a project of yours.")
    return 0
