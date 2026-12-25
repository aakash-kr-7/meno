"""`meno view`: one self-contained page with every memory, its state, and why it ranks where it does.

The page is a file in .meno/local. Nothing is served and nothing is loaded from elsewhere.
Memories in a cloned repository are a stranger's text, so they travel as escaped JSON, the
script writes them as text only, and the page's own policy refuses any script but ours.
"""

from __future__ import annotations

import json
import secrets
from importlib.resources import files
from pathlib import Path

from . import render, search
from .memory import Memory, now
from .store import Project, write_atomic


def asset(name: str) -> str:
    return files("meno").joinpath("web", name).read_text("utf-8")


def settings() -> dict:
    """What rank.js needs to rank as search.py does."""
    return {
        "weights": search.WEIGHTS, "unasked": search.UNASKED, "asked": search.ASKED, "tail": search.TAIL,
        "long": search.LONG, "coverage": search.COVERAGE, "sameSubject": search.SAME_SUBJECT,
        "k1": search._K1, "b": search._B, "stop": sorted(search._STOP), "common": sorted(search._COMMON_STEMS),
        "aliases": search._ALIASES,
    }  # fmt: skip


def script_json(data: object) -> str:
    """JSON that cannot end the script element it sits in."""
    text = json.dumps(data, ensure_ascii=False)
    for char, safe in (
        ("<", "\\u003c"),
        (">", "\\u003e"),
        ("&", "\\u0026"),
        ("\u2028", "\\u2028"),
        ("\u2029", "\\u2029"),
    ):
        text = text.replace(char, safe)
    return text


def describe(p: Project, m: Memory) -> dict:
    s = p.status(m)
    broken = {id(e): state for e, state in s.problems}
    return {
        "id": m.id, "kind": m.kind, "title": m.title, "body": m.body, "created": m.created, "by": m.by,
        "confirmed": m.confirmed, "retired": m.retired, "cues": m.cues, "replaces": m.replaces,
        "state": s.state, "warnings": render.warnings(p, m) if s.state == "current" else [],
        "file": m.file.relative_to(p.root).as_posix() if m.file else "",
        "evidence": [
            {"path": e.path, "quote": e.quote, "line": s.lines.get(i), "state": broken.get(id(e), "ok")}
            if s.state == "current"
            else {"path": e.path, "quote": e.quote, "line": None, "state": "unchecked"}
            for i, e in enumerate(m.evidence)
        ],
    }  # fmt: skip


def page(p: Project, query: str = "") -> str:
    data = {
        "project": p.root.name, "root": str(p.root), "made": now(), "query": query, "settings": settings(),
        "memories": [describe(p, m) for m in sorted(p.memories.values(), key=lambda m: m.created, reverse=True)],
        "unreadable": [{"file": f.name, "why": why} for f, why in p.broken],
    }  # fmt: skip
    out = asset("view.html")
    # The data goes in last, so that nothing written in a memory can be taken for a placeholder.
    for name, text in {
        "NONCE": secrets.token_urlsafe(16),
        "CSS": asset("base.css"),
        "JS": asset("rank.js") + asset("ruler.js"),
        "DATA": script_json(data),
    }.items():
        out = out.replace(f"/*{name}*/", text)
    return out


def write(p: Project, query: str = "") -> Path:
    p.prepare()
    file = p.local / "view.html"
    write_atomic(file, page(p, query).encode())
    return file
