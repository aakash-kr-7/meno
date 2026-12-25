"""The memories of one project, and what is true of them right now.

Status is worked out from the files on every read and never written down, so it
cannot go stale itself.
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import credentials, search
from .memory import (
    KINDS,
    MAX_BODY,
    MAX_CUES,
    MAX_QUOTE_LINES,
    MAX_TITLE,
    Evidence,
    Memory,
    Refused,
    dump,
    fingerprint,
    inside,
    now,
    parse,
    read_text,
)  # fmt: skip


class NoProject(Refused):
    pass


class SameSubject(Refused):
    """The new memory was not saved: the caller must first say how it relates to these."""

    def __init__(self, similar: list[Memory]):
        self.similar = similar
        super().__init__("not saved: it covers the same subject as an existing memory")


@dataclass
class Status:
    state: str  # current | replaced | retired
    problems: list[tuple[Evidence, str]] = field(default_factory=list)  # evidence that no longer holds
    contested_by: list[str] = field(default_factory=list)
    lines: dict[int, int] = field(default_factory=dict)  # evidence index -> line it is on today

    @property
    def flagged(self) -> bool:
        return self.state == "current" and bool(self.problems or self.contested_by)


def find_root(start: str | os.PathLike | None = None) -> Path:
    """Nearest folder with .meno, otherwise the git root."""
    here = Path(start or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    for d in (here, *here.parents):
        if (d / ".meno" / "memory").is_dir() or (d / ".git").exists():
            return d
    raise NoProject(
        f"{here} is not in a git repository and has no .meno folder. Run `meno setup` in the project folder first."
    )


class Project:
    def __init__(self, root: str | os.PathLike | None = None):
        self.root = find_root(root)
        self.dir = self.root / ".meno" / "memory"
        self.local = self.root / ".meno" / "local"
        self.reload()

    def reload(self) -> None:
        self.memories: dict[str, Memory] = {}
        self.broken: list[tuple[Path, str]] = []  # files that could not be read, and why
        self._status: dict[str, Status] = {}
        for file in sorted(self.dir.glob("*.md")) if self.dir.is_dir() else []:
            try:
                m = parse(file.read_text("utf-8"), file)
                if m.id in self.memories:
                    raise Refused(f"has the same id as {self.memories[m.id].file.name}")
                self.memories[m.id] = m
            except (Refused, UnicodeDecodeError) as e:
                self.broken.append((file, str(e)))
            except OSError as e:
                self.broken.append((file, f"cannot be read: {e.strerror}"))
        self._newer: dict[str, list[str]] = {}
        for m in self.memories.values():
            for old in m.replaces:
                if old != m.id:
                    self._newer.setdefault(old, []).append(m.id)
        self._cycles = self._break_cycles()

    def _break_cycles(self) -> set[str]:
        """Hand edits can make A replace B and B replace A. Keep the newest visible."""
        found: set[str] = set()
        for start in self.memories:
            seen, todo = set(), list(self._newer.get(start, ()))
            while todo:
                x = todo.pop()
                if x not in seen:
                    seen.add(x)
                    todo += self._newer.get(x, ())
            if start in seen:
                found.add(start)
        for old in found:
            self._newer[old] = [
                n for n in self._newer[old]
                if n not in found
                or (self.memories[n].created, n) > (self.memories[old].created, old)
            ]  # fmt: skip
        return found

    # --- status ------------------------------------------------------------

    def heads(self, id: str) -> list[Memory]:
        """The current memories at the end of the chain that starts at `id`."""
        newer = self._newer.get(id, [])
        if not newer:
            m = self.memories.get(id)
            return [m] if m and not m.retired else []
        found = {h.id: h for n in newer for h in self.heads(n)}
        return list(found.values())

    def status(self, m: Memory) -> Status:
        if m.id not in self._status:
            self._status[m.id] = self._compute(m)
        return self._status[m.id]

    def _compute(self, m: Memory) -> Status:
        if m.retired:
            return Status("retired")
        if self._newer.get(m.id):
            return Status("replaced")
        s = Status("current")
        for i, e in enumerate(m.evidence):
            state, line = e.check(self.root)
            if state != "ok":
                s.problems.append((e, state))
            elif line:
                s.lines[i] = line
        rivals = {h.id for old in self.ancestors(m) for h in self.heads(old)}
        s.contested_by = sorted(rivals - {m.id})
        return s

    def ancestors(self, m: Memory) -> list[str]:
        """Ids of everything this memory replaced, nearest first."""
        out, todo = [], list(m.replaces)
        while todo:
            x = todo.pop(0)
            if x not in out and x != m.id:
                out.append(x)
                if x in self.memories:
                    todo += self.memories[x].replaces
        return out

    def current(self) -> list[Memory]:
        live = [m for m in self.memories.values() if self.is_current(m)]
        return sorted(live, key=lambda m: m.created, reverse=True)

    def is_current(self, m: Memory) -> bool:
        return not m.retired and not self._newer.get(m.id)

    def flagged(self) -> list[Memory]:
        return [m for m in self.current() if self.status(m).flagged]

    def anchored_to(self, path: str) -> list[Memory]:
        rel = self.relative(path)
        return [m for m in self.current() if rel and any(_same(e.path, rel) for e in m.evidence)]

    def relative(self, path: str) -> str | None:
        """A path as evidence stores it: from the project root, with forward slashes."""
        try:
            full = Path(path) if Path(path).is_absolute() else self.root / path
            return full.resolve().relative_to(self.root).as_posix()
        except (ValueError, OSError):
            return None

    def get(self, id: str) -> Memory:
        m = self.memories.get(id.strip().strip("[]"))
        if not m:
            raise Refused(f"there is no memory with id {id!r}")
        return m

    # --- recall ------------------------------------------------------------

    def recall(self, query: str, limit: int = 5, floor: float = search.ASKED) -> list[search.Hit]:
        """Relevant current memories, best first. Empty when nothing is relevant.

        Replaced memories are searched as well, because people ask in the old words.
        A match on one of them returns what replaced it.
        """
        best: dict[str, search.Hit] = {}
        for hit in search.Index(self.memories.values()).search(query, floor):
            for head in self.heads(hit.memory.id):
                via = None if head.id == hit.memory.id else hit.memory
                new = search.Hit(head, max(hit.score * (0.9 if via else 1), floor), hit.matched, via)
                if head.id not in best or new.score > best[head.id].score:
                    best[head.id] = new
        ranked = sorted(best.values(), key=lambda h: -h.score)[:limit]
        return [h for h in ranked if h.score >= search.TAIL * ranked[0].score]

    # --- writing -----------------------------------------------------------

    def remember(
        self, kind: str, title: str, body: str, *, cues: list[str] | None = None,
        evidence: list[str] | None = None, replaces: list[str] | None = None,
        separate_from: list[str] | None = None, by: str = "",
    ) -> tuple[Memory, bool]:  # fmt: skip
        """Save a memory. Returns it, and whether it is new."""
        title = " ".join(title.split()).lstrip("# ").rstrip(".")
        body = body.replace("\r\n", "\n").strip()
        cues = [c for c in (" ".join(c.split()) for c in cues or []) if c][:MAX_CUES]
        if kind not in KINDS:
            raise Refused(f"kind must be one of: {', '.join(KINDS)}")
        if not title or len(title) > MAX_TITLE:
            raise Refused(f"title must be one line of at most {MAX_TITLE} characters")
        if not body or len(body) > MAX_BODY:
            raise Refused(f"body must say what and why in at most {MAX_BODY} characters")
        old = [self.get(r) for r in dict.fromkeys(replaces or [])]
        apart = {self.get(s).id for s in separate_from or []}
        for m in old:
            if newer := self._newer.get(m.id):
                heads = ", ".join(h.id for h in self.heads(m.id)) or "nothing current"
                raise Refused(f"{m.id} was already replaced by {', '.join(newer)}. Replace {heads} instead")
        new = Memory(
            id=self._new_id(), kind=kind, title=title, body=body, created=now(), by=by, cues=cues,
            replaces=[m.id for m in old], evidence=self.anchor(evidence or []),
        )  # fmt: skip
        if found := credentials.find(dump(new)):
            raise Refused(f"not saved: this looks like it contains {found}. Describe it without the value")
        for m in self.current():
            if (m.title.lower(), m.body) == (title.lower(), body) and not old:
                return m, False
        settled = apart | {m.id for m in old}
        similar = search.Index(self.current()).similar(new)
        if undecided := [m for m in similar if m.id not in settled]:
            raise SameSubject(undecided)
        self._write(new)
        self.reload()
        return self.memories[new.id], True

    def confirm(self, id: str, evidence: list[str] | None = None) -> Memory:
        """Record that a flagged memory was checked and still holds."""
        m = self.get(id)
        if not self.is_current(m):
            raise Refused(f"{m.id} is {self.status(m).state}, so there is nothing to confirm")
        if evidence:
            m.evidence = self.anchor(evidence)
        for e, state in [] if evidence else self.status(m).problems:
            if e.quote is not None or state == "missing":
                raise Refused(
                    f"the lines this rests on are gone from {e.path}. Pass evidence with the lines that "
                    "show it now, for example ['src/app.py:10-14']"
                )
            e.sha = fingerprint(read_text(inside(self.root, e.path)) or "")
        m.confirmed = now()
        self._write(m)
        self.reload()
        return self.memories[m.id]

    def retire(self, id: str, reason: str) -> Memory:
        m = self.get(id)
        reason = " ".join(reason.split())
        if not reason:
            raise Refused("say why it no longer applies")
        if found := credentials.find(reason):
            raise Refused(f"not saved: the reason looks like it contains {found}")
        m.retired = f"{now()[:10]} {reason}"
        self._write(m)
        self.reload()
        return self.memories[m.id]

    def anchor(self, specs: list[str]) -> list[Evidence]:
        """Turn 'path' or 'path:12-18' into evidence, copying the lines from disk."""
        out = []
        for spec in specs:
            path, start, end = _split_spec(spec)
            rel = self.relative(path)
            file = inside(self.root, rel) if rel else None
            if file is None:
                raise Refused(f"evidence {spec!r} is not a file in this project ({self.root})")
            text = read_text(file)
            if text is None:
                raise Refused(f"{rel} is too large to use as evidence")
            if self._git_ignores(rel):
                raise Refused(f"{rel} is ignored by git, so nobody else could check it")
            if start is None:
                out.append(Evidence(rel, sha=fingerprint(text)))
                continue
            lines = text.splitlines()
            if not 1 <= start <= end <= len(lines):
                raise Refused(f"{rel} has {len(lines)} lines, so {spec!r} is out of range")
            if end - start >= MAX_QUOTE_LINES:
                raise Refused(
                    f"{spec!r} is too long, and any edit there would raise a false alarm. Point at the "
                    f"{MAX_QUOTE_LINES} lines or fewer that would have to change if this stopped being true"
                )
            quote = "\n".join(lines[start - 1 : end])
            if len(re.findall(r"\w", quote)) < 6:
                raise Refused(f"{spec!r} holds almost no text, so it cannot identify anything. Include more lines")
            out.append(Evidence(rel, quote=quote))
        return out

    def _git_ignores(self, rel: str) -> bool:
        try:
            done = subprocess.run(
                ["git", "check-ignore", "-q", "--", rel], cwd=self.root, timeout=10,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )  # fmt: skip
            return done.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _new_id(self) -> str:
        while True:
            id = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
            if id not in self.memories:
                return id

    def _write(self, m: Memory) -> None:
        self.prepare()
        m.file = m.file or self.dir / f"{_slug(m.title)}{m.id}.md"
        write_atomic(m.file, dump(m).encode())

    def prepare(self) -> None:
        """Create the folders. Safe to repeat."""
        self.dir.mkdir(parents=True, exist_ok=True)
        ignore = self.dir.parent / ".gitignore"
        if not ignore.exists():
            write_atomic(
                ignore, b"# Backups and per-session state. The memory folder is meant to be committed.\nlocal/\n"
            )


def write_atomic(file: Path, data: bytes) -> None:
    """Readers see the old file or the new one, never half of it."""
    file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if os.name != "nt":
            os.chmod(tmp, file.stat().st_mode & 0o777 if file.exists() else 0o644)
        for attempt in range(20):
            try:
                os.replace(tmp, file)
                return
            except PermissionError:  # Windows: someone is reading the file this instant
                if attempt == 19:
                    raise
                time.sleep(0.02)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _split_spec(spec: str) -> tuple[str, int | None, int | None]:
    m = re.fullmatch(r"(.+?)(?::|#)L?(\d+)(?:-L?(\d+))?", spec.strip())
    if not m:
        return spec.strip(), None, None
    start = int(m[2])
    return m[1], start, int(m[3] or start)


def _same(a: str, b: str) -> bool:
    return a.lower() == b.lower() if os.name == "nt" else a == b


def _slug(title: str) -> str:
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:48].rstrip("-")
    return f"{slug}-" if slug else ""
