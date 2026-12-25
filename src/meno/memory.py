"""One memory: a claim, the reason for it, and the lines of code it rests on.

On disk a memory is a Markdown file with TOML front matter between `+++` lines.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

KINDS = ("decision", "convention", "gotcha", "fact")
MAX_TITLE = 120
MAX_BODY = 2000
MAX_CUES = 8
MAX_QUOTE_LINES = 12
MAX_EVIDENCE_BYTES = 5_000_000

_ID = re.compile(r"[a-z0-9]{4,16}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_FIELDS = {"id", "kind", "created", "by", "cues", "replaces", "retired", "confirmed", "evidence"}


class Refused(ValueError):
    """A memory or a request that cannot be accepted. The message says what to do."""


@dataclass
class Evidence:
    """Lines of a file. Without a quote it covers the whole file, by fingerprint."""

    path: str
    quote: str | None = None
    sha: str | None = None

    def check(self, root: Path) -> tuple[str, int | None]:
        """Return (state, line): state is "ok", "changed" or "missing"."""
        file = inside(root, self.path)
        if file is None:
            return "missing", None
        text = read_text(file)
        if text is None:
            return "missing", None
        if self.quote is not None:
            line = find_lines(text, self.quote)
            return ("ok", line) if line else ("changed", None)
        return ("ok", None) if fingerprint(text) == self.sha else ("changed", None)


@dataclass
class Memory:
    id: str
    kind: str
    title: str
    body: str
    created: str
    by: str = ""
    cues: list[str] = field(default_factory=list)
    replaces: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    retired: str = ""
    confirmed: str = ""
    file: Path | None = None

    @property
    def date(self) -> str:
        return self.created[:10]


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def inside(root: Path, path: str) -> Path | None:
    """Resolve a project path, or None if it is not a file within the project."""
    try:
        full = (root / path).resolve()
        if full.is_relative_to(root.resolve()) and full.is_file():
            return full
    except (OSError, ValueError):
        pass
    return None


def read_text(file: Path) -> str | None:
    try:
        if file.stat().st_size > MAX_EVIDENCE_BYTES:
            return None
        return file.read_bytes().decode("utf-8", "replace").removeprefix("\ufeff")
    except OSError:
        return None


def _solid_lines(text: str) -> list[tuple[int, str]]:
    """Non-blank lines without indentation, so re-indenting is not a change."""
    return [(n, s) for n, line in enumerate(text.splitlines(), 1) if (s := line.strip())]


def find_lines(text: str, quote: str) -> int | None:
    """Line number where the quoted lines appear in order, wherever they moved to."""
    return next(iter(find_all(text, quote)), None)


def find_all(text: str, quote: str) -> list[int]:
    want = [s for _, s in _solid_lines(quote)]
    have = _solid_lines(text)
    if not want:
        return []
    found = []
    for i in range(len(have) - len(want) + 1):
        if have[i][1] == want[0] and [s for _, s in have[i : i + len(want)]] == want:
            found.append(have[i][0])
    return found


def fingerprint(text: str) -> str:
    solid = "\n".join(s for _, s in _solid_lines(text))
    return hashlib.sha256(solid.encode("utf-8", "replace")).hexdigest()[:16]


# --- file format -----------------------------------------------------------


def _toml(value: str) -> str:
    clean = value.encode("utf-8", "replace").decode()
    return json.dumps(clean, ensure_ascii=False).replace("\x7f", "\\u007f")


def _toml_block(value: str) -> str:
    """A literal block when it is safe to, because people read these files."""
    plain = all(c in "\n\t" or (ord(c) >= 32 and ord(c) != 127) for c in value)
    if plain and "'''" not in value and not value.endswith("'") and "+++" not in value:
        return f"'''\n{value}'''"
    return _toml(value)


def dump(m: Memory) -> str:
    out = ["+++", f"id = {_toml(m.id)}", f"kind = {_toml(m.kind)}", f"created = {_toml(m.created)}"]
    if m.by:
        out.append(f"by = {_toml(m.by)}")
    if m.confirmed:
        out.append(f"confirmed = {_toml(m.confirmed)}")
    if m.retired:
        out.append(f"retired = {_toml(m.retired)}")
    if m.replaces:
        out.append("replaces = [" + ", ".join(map(_toml, m.replaces)) + "]")
    if m.cues:
        out += ["cues = [", *(f"  {_toml(c)}," for c in m.cues), "]"]
    for e in m.evidence:
        out += ["", "[[evidence]]", f"path = {_toml(e.path)}"]
        if e.quote is not None:
            out.append(f"quote = {_toml_block(e.quote)}")
        else:
            out.append(f"sha = {_toml(e.sha or '')}")
    out += ["+++", f"# {m.title}", "", m.body.strip(), ""]
    return "\n".join(out).encode("utf-8", "replace").decode()


def salvage_replaces(text: str) -> list[str]:
    """Ids a broken file says it replaces, from both sides of a merge conflict.

    A decision must not come back to life because its replacement has a typo.
    """
    lists = re.findall(r"^\s*replaces\s*=\s*\[(.*?)\]", text, re.M | re.S)
    return [i for part in lists for i in re.findall(r"[\"']([a-z0-9]{4,16})[\"']", part)]


def parse(text: str, file: Path | None = None) -> Memory:
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")
    if re.search(r"^<<<<<<< .*^=======$.*^>>>>>>> ", text, re.M | re.S):
        raise Refused("has unresolved merge conflict markers")
    if not text.startswith("+++\n") or "\n+++\n" not in text[3:]:
        raise Refused("has no front matter between two `+++` lines")
    head, rest = text[4:].split("\n+++\n", 1)
    try:
        meta = tomllib.loads(head)
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"front matter is not valid TOML: {e}") from None
    if unknown := sorted(set(meta) - _FIELDS):
        raise Refused(f"unknown field {unknown[0]!r}; known fields: {', '.join(sorted(_FIELDS))}")
    for key in ("id", "kind", "created", "by", "retired", "confirmed"):
        if not isinstance(meta.get(key, ""), str):
            raise Refused(f"`{key}` must be a string in quotes")
        if _CONTROL.search(meta.get(key, "")) or len(meta.get(key, "")) > 500:
            raise Refused(f"`{key}` must be one line of at most 500 characters")
    for key in ("cues", "replaces"):
        value = meta.get(key, [])
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise Refused(f"`{key}` must be a list of strings")
    if not _ID.fullmatch(meta.get("id", "")):
        raise Refused("`id` must be 4 to 16 lowercase letters or digits")
    if meta.get("kind") not in KINDS:
        raise Refused(f"`kind` must be one of: {', '.join(KINDS)}")
    title, _, body = rest.strip().partition("\n")
    if not title.startswith("# ") or not title[2:].strip():
        raise Refused("the text must start with a `# Title` line")
    if len(title) - 2 > MAX_TITLE or _CONTROL.search(title):
        raise Refused(f"the title must be one line of at most {MAX_TITLE} characters")
    if len(body.strip()) > MAX_BODY:
        raise Refused(f"the body is longer than {MAX_BODY} characters")
    evidence = []
    raw = meta.get("evidence", [])
    if not isinstance(raw, list):
        raise Refused("write evidence as [[evidence]] tables")
    for e in raw:
        if not isinstance(e, dict) or not isinstance(e.get("path"), str):
            raise Refused("each [[evidence]] needs a `path`")
        if _CONTROL.search(e["path"]) or len(e["path"]) > 500:
            raise Refused("an evidence `path` must be one line of at most 500 characters")
        quote, sha = e.get("quote"), e.get("sha")
        if not isinstance(quote, str) and not isinstance(sha, str):
            raise Refused(f"evidence for {e['path']} needs a `quote` of the lines it rests on")
        evidence.append(Evidence(e["path"], quote if isinstance(quote, str) else None, sha))
    return Memory(
        id=meta["id"], kind=meta["kind"], title=title[2:].strip(), body=body.strip(),
        created=meta.get("created", ""), by=meta.get("by", ""), cues=meta.get("cues", []),
        replaces=meta.get("replaces", []), evidence=evidence, retired=meta.get("retired", ""),
        confirmed=meta.get("confirmed", ""), file=file,
    )  # fmt: skip
