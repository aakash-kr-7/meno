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
from collections.abc import Iterator
from contextlib import contextmanager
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
    find_all,
    fingerprint,
    inside,
    now,
    parse,
    read_text,
    salvage_replaces,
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


def find_root(start: str | os.PathLike | None = None, own: bool = False) -> Path:
    """Nearest folder with .meno, otherwise the git root.

    A repository nested in the project, such as a submodule, shares the project's
    memory. With `own` it counts as a project itself, which is what setup wants.
    The home folder never counts: dotfiles kept in git would make it everyone's project.
    """
    here = Path(start or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    home = Path.home().resolve()
    folders = [d for d in (here, *here.parents) if d != home]
    marked = next((d for d in folders if has_memory(d)), None)
    git = next((d for d in folders if (d / ".git").exists()), None)
    if marked and git and own and marked in git.parents:
        return git
    if marked or git:
        return marked or git
    raise NoProject(
        f"{here} is not in a git repository and has no .meno folder. Run `meno setup` in the project folder first."
    )


def has_memory(folder: Path) -> bool:
    return (folder / ".meno" / "memory").is_dir()


class Project:
    def __init__(self, root: str | os.PathLike | None = None, own: bool = False):
        self.root = find_root(root, own)
        self.dir = self.root / ".meno" / "memory"
        self.local = self.root / ".meno" / "local"
        self.reload()

    def reload(self) -> None:
        self.memories: dict[str, Memory] = {}
        self.broken: list[tuple[Path, str]] = []  # files that could not be read, and why
        self._status: dict[str, Status] = {}
        self._newer: dict[str, list[str]] = {}  # id -> what replaced it
        for file in sorted(self.dir.glob("*.md")) if self.dir.is_dir() else []:
            try:
                m = parse(file.read_text("utf-8"), file)
                if m.id in self.memories:
                    raise Refused(f"has the same id as {self.memories[m.id].file.name}")
                self.memories[m.id] = m
            except (Refused, UnicodeDecodeError) as e:
                self.broken.append((file, str(e)))
                for old in salvage_replaces(file.read_text("utf-8", "replace")):
                    self._newer.setdefault(old, []).append(f"? {file.name}")
            except OSError as e:
                self.broken.append((file, f"cannot be read: {e.strerror}"))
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
        for hit in search.Index(self.memories.values(), self._subject).search(query, floor):
            for head in self.heads(hit.memory.id):
                via = None if head.id == hit.memory.id else hit.memory
                new = search.Hit(head, max(hit.score * (0.9 if via else 1), floor), hit.matched, via)
                if head.id not in best or new.score > best[head.id].score:
                    best[head.id] = new
        ranked = sorted(best.values(), key=lambda h: -h.score)[:limit]
        return [h for h in ranked if h.score >= search.TAIL * ranked[0].score]

    def _subject(self, m: Memory) -> str:
        """A decision and everything it replaced are one subject."""
        return min((h.id for h in self.heads(m.id)), default=m.id)

    # --- writing -----------------------------------------------------------

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """One writer at a time, so that two agents cannot both miss each other's memory."""
        self.prepare()
        lock, deadline = self.local / "lock", time.monotonic() + 10
        while True:
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except (FileExistsError, PermissionError):  # Windows reports a lock being deleted as the latter
                try:
                    if time.time() - lock.stat().st_mtime > 30:  # its owner died
                        lock.unlink(missing_ok=True)
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise Refused(f"another process is writing. If not, delete {lock}") from None
                time.sleep(0.02)
        try:
            self.reload()
            yield
        finally:
            for _ in range(20):
                try:
                    lock.unlink(missing_ok=True)
                    break
                except PermissionError:
                    time.sleep(0.02)
            self.reload()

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
        with self._locked():
            old = [self.get(r) for r in dict.fromkeys(replaces or [])]
            settled = {m.id for m in old} | {self.get(x).id for x in separate_from or []}
            for m in old:
                if newer := self._newer.get(m.id):
                    heads = ", ".join(h.id for h in self.heads(m.id)) or "nothing current"
                    raise Refused(f"{m.id} was already replaced by {', '.join(newer)}. Replace {heads} instead")
            new = Memory(
                id=self._new_id(), kind=kind, title=title, body=body, created=now(), by=by, cues=cues,
                replaces=[m.id for m in old], evidence=self.anchor(evidence or []),
            )  # fmt: skip
            for m in self.current():
                if (m.title.lower(), m.body) == (title.lower(), body) and not old:
                    return m, False
            close = [m for m in self.current() if self._shares_lines(m, new)]
            close += [m for m in search.Index(self.current()).similar(new) if m not in close]
            similar = [m for m in close if m.id not in settled]
            if similar:
                raise SameSubject(similar[:5])
            self._write(new)
        return self.memories[new.id], True

    def _shares_lines(self, old: Memory, new: Memory) -> bool:
        """Two claims about the same lines are worth a question, even when they share no words."""
        found = self.status(old).lines
        for i, e in enumerate(old.evidence):
            for f in new.evidence:
                if i in found and f.quote and _same(e.path, f.path):
                    text = read_text(inside(self.root, f.path)) or ""
                    if _span(text, e.quote) & _span(text, f.quote):
                        return True
        return False

    def confirm(self, id: str, evidence: list[str] | None = None) -> Memory:
        """Record that a flagged memory was checked and still holds."""
        with self._locked():
            m = self.get(id)
            if not self.is_current(m):
                raise Refused(f"{m.id} is {self.status(m).state}, so there is nothing to confirm")
            gone = self.status(m).problems
            if evidence:
                m.evidence = self._reanchor(m, gone, self.anchor(evidence))
            else:
                for e, state in gone:
                    if e.quote is not None or state == "missing":
                        raise Refused(
                            f"the lines this rests on are gone from {e.path}. Pass evidence with the lines that "
                            "show it now, for example ['src/app.py:10-14']"
                        )
                    e.sha = fingerprint(read_text(inside(self.root, e.path)) or "")
            m.confirmed = now()
            self._write(m)
        return self.memories[m.id]

    def _reanchor(self, m: Memory, gone: list[tuple[Evidence, str]], new: list[Evidence]) -> list[Evidence]:
        """New evidence takes the place of what no longer holds. What still holds stays."""
        if len(new) < len(gone):
            paths = ", ".join(e.path for e, _ in gone)
            raise Refused(f"{len(gone)} pieces of evidence are gone ({paths}). Pass the new lines for each of them")
        if gone:
            lost = {id(e) for e, _ in gone}
            kept = [e for e in m.evidence if id(e) not in lost]
        else:  # nothing was wrong, so the caller is pointing at better lines in the same files
            kept = [e for e in m.evidence if e.path not in {n.path for n in new}]
        return kept + [e for i, e in enumerate(new) if e not in new[:i] and e not in kept]

    def retire(self, id: str, reason: str) -> Memory:
        reason = " ".join(reason.split())
        if not reason or len(reason) > 400:
            raise Refused("say in one line why it no longer applies")
        with self._locked():
            m = self.get(id)
            m.retired = f"{now()[:10]} {reason}"
            self._write(m)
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
            if rel.split("/")[0].lower() in (".git", ".meno"):
                raise Refused(f"{rel} is not part of the project's code")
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
            if len(places := find_all(text, quote)) > 1:
                raise Refused(
                    f"the text of {spec!r} appears {len(places)} times in the file (lines {', '.join(map(str, places[:5]))}), "
                    "so MENO could not tell which one changed. Include the lines around it that make it unique"
                )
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
        """Every change goes through here, so nothing unsafe or unreadable reaches the disk."""
        texts = [m.title, m.body, m.retired, *m.cues, *(e.quote or "" for e in m.evidence)]
        if found := next(filter(None, map(credentials.find, texts)), None):
            raise Refused(f"not saved: this looks like it contains {found}. Describe it without the value")
        text = dump(m)
        try:
            parse(text)
        except Refused as e:
            raise Refused(f"not saved: the result could not be read back, because it {e}") from None
        write_atomic(m.file or self.dir / f"{_slug(m.title)}{m.id}.md", text.encode())

    def prepare(self) -> None:
        """Create the folders. Safe to repeat."""
        self.dir.mkdir(parents=True, exist_ok=True)
        ignore = self.local / ".gitignore"
        if not ignore.exists():  # inside the folder, so that no other file has to be right for it to work
            write_atomic(ignore, b"# Backups and per-session state of this machine\n*\n")


def write_atomic(file: Path, data: bytes) -> None:
    """Readers see the old file or the new one, never half of it."""
    file = file.resolve()  # write through a symlink, not over it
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


def _span(text: str, quote: str) -> set[int]:
    start = find_all(text, quote)[0]
    return set(range(start, start + len(quote.strip("\n").splitlines())))


def _slug(title: str) -> str:
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:48].rstrip("-")
    return f"{slug}-" if slug else ""
