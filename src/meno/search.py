"""Keyword retrieval that can say "nothing here is relevant", and can say why something is.

The writer of a memory is a language model, so it supplies the `cues` that a
vector would otherwise have to guess. What is left to do at read time is BM25.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import lru_cache

from .memory import Memory

WEIGHTS = {"title": 3.0, "cues": 2.0, "body": 1.0, "path": 1.5}
# Chosen on the "shop" project in evals/, checked on the two others. Rerun evals/run.py after a change.
UNASKED = 6.0  # to interrupt an agent that did not ask, a match has to be strong
ASKED = 4.5  # an agent that asked can judge weak matches itself, and is told they are weak
TAIL = 0.6  # drop matches this much weaker than the best one
LONG = 30  # informative words in a prompt; beyond this, chance matches pile up and the floor rises
COVERAGE = 0.5  # bonus for a memory that answers the whole prompt, which matters for short prompts
SAME_SUBJECT = 0.2
_K1, _B = 1.2, 0.5

_STOP = frozenset(
    [
        "a",
        "about",
        "after",
        "again",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "but",
        "by",
        "can",
        "cannot",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "don",
        "done",
        "down",
        "each",
        "else",
        "even",
        "ever",
        "for",
        "from",
        "get",
        "gets",
        "getting",
        "go",
        "goes",
        "going",
        "got",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "isn",
        "it",
        "its",
        "just",
        "let",
        "like",
        "ll",
        "make",
        "makes",
        "me",
        "mine",
        "more",
        "most",
        "much",
        "my",
        "need",
        "needs",
        "no",
        "not",
        "now",
        "of",
        "off",
        "ok",
        "on",
        "once",
        "one",
        "only",
        "or",
        "other",
        "our",
        "out",
        "over",
        "own",
        "please",
        "re",
        "really",
        "s",
        "same",
        "see",
        "she",
        "should",
        "so",
        "some",
        "still",
        "such",
        "t",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "thing",
        "things",
        "this",
        "those",
        "through",
        "to",
        "too",
        "try",
        "up",
        "us",
        "use",
        "used",
        "uses",
        "using",
        "ve",
        "very",
        "via",
        "want",
        "wants",
        "was",
        "way",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "why",
        "will",
        "with",
        "won",
        "would",
        "yes",
        "yet",
        "you",
        "your",
    ]
)
# Words that fill developers' prompts whatever the subject. They count, but little.
_COMMON = frozenset(
    [
        "add",
        "app",
        "bug",
        "build",
        "call",
        "change",
        "check",
        "class",
        "code",
        "comment",
        "create",
        "current",
        "data",
        "debug",
        "docstring",
        "edit",
        "error",
        "explain",
        "fail",
        "failing",
        "feature",
        "file",
        "find",
        "fix",
        "function",
        "help",
        "implement",
        "import",
        "line",
        "list",
        "look",
        "method",
        "move",
        "name",
        "new",
        "number",
        "old",
        "page",
        "project",
        "read",
        "refactor",
        "remove",
        "rename",
        "return",
        "review",
        "run",
        "set",
        "show",
        "start",
        "string",
        "test",
        "text",
        "type",
        "typo",
        "unit",
        "update",
        "user",
        "value",
        "variable",
        "version",
        "work",
        "write",
    ]
)
_ALIASES = {
    "db": "database", "postgresql": "postgres", "k8s": "kubernetes", "js": "javascript", "ts": "typescript",
    "auth": "authentication", "config": "configuration", "env": "environment", "repo": "repository",
    "deps": "dependency", "ci": "pipeline", "msg": "message", "prod": "production", "perf": "performance",
    "docs": "documentation", "params": "parameter", "param": "parameter",
}  # fmt: skip


@dataclass
class Hit:
    memory: Memory
    score: float
    matched: list[str]
    via: Memory | None = None  # the replaced memory that matched, if it was not this one

    @property
    def weak(self) -> bool:
        return self.score < UNASKED


_JOINED = "\u0e00-\u0eff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
_UNSPACED = re.compile(f"[{_JOINED}]")
# Vowel signs are not letters to `re`, so scripts that use them are listed.
_WORD = re.compile(f"[{_JOINED}]+|(?:(?![{_JOINED}])[^\\W_]|[\u0300-\u036f\u0591-\u05c7\u064b-\u065f\u0900-\u0dff])+")


def words(text: str, split: bool = True) -> list[str]:
    """Lowercase words without stop words. `parseHTTPUrl` gives itself and its parts.

    The whole word stays, because SQLite, GitHub and GraphQL are written both ways.
    """
    out = []
    for raw in _WORD.findall(text):
        if _UNSPACED.match(raw):  # Chinese, Japanese, Korean, Thai: pairs of characters stand in for words
            out += [raw[i : i + 2] for i in range(max(len(raw) - 1, 1))]
            continue
        parts = (
            re.sub(r"([a-z0-9])([A-Z])|([A-Z])([A-Z][a-z])", r"\1\3 \2\4", raw).lower().split()
            if split
            else [raw.lower()]
        )
        out += [raw.lower(), *parts] if len(parts) > 1 else parts
    return [w for w in out if len(w) > 1 and w not in _STOP]


@lru_cache(maxsize=20000)
def stem(word: str) -> str:
    w = _ALIASES.get(word, word)
    if len(w) > 3 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    for end in ("ization", "isation", "ation", "ating", "ated", "ment", "ate", "ing", "ion", "ed", "er", "or", "ly"):
        if w.endswith(end) and len(w) - len(end) >= 3 and re.search(r"[aeiouy]", w[: -len(end)]):
            w = w[: -len(end)]
            if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "ls":
                w = w[:-1]
            break
    return w[:-1] if len(w) > 3 and w[-1] in "ey" else w


_COMMON_STEMS = frozenset(stem(w) for w in _COMMON)


def terms(text: str) -> dict[str, str]:
    """Stem -> the word as written, in order."""
    out: dict[str, str] = {}
    for w in words(text):
        out.setdefault(stem(w), w)
    return out


class Index:
    def __init__(self, memories: Iterable[Memory], subject: Callable[[Memory], str] = lambda m: m.id):
        """`subject` groups memories that are versions of one another, so they are not mistaken for common words."""
        self.docs: list[tuple[Memory, Counter[str], float]] = []
        self.df: Counter[str] = Counter()
        seen: dict[str, set[str]] = {}
        for m in memories:
            tf: Counter[str] = Counter()
            fields = {"title": m.title, "cues": " ".join(m.cues), "body": m.body}
            fields["path"] = " ".join(e.path for e in m.evidence)
            for name, text in fields.items():
                for w in words(text):
                    tf[stem(w)] += WEIGHTS[name]
            self.docs.append((m, tf, sum(tf.values())))
            for t in tf:
                seen.setdefault(t, set()).add(subject(m))
        self.df.update({t: len(s) for t, s in seen.items()})
        self.subjects = len({s for group in seen.values() for s in group})
        self.mean = sum(d[2] for d in self.docs) / len(self.docs) if self.docs else 1.0

    def weight(self, term: str) -> float:
        """How telling a word is: rare in this project counts more, filler counts less."""
        # A small project has seen few words, so pretend to 30 memories before trusting rarity.
        n = max(self.subjects, 30)
        idf = lambda df: math.log(1 + (n - df + 0.5) / (df + 0.5))  # noqa: E731
        # Scaled to 0..3 whatever the size of the project, so that the floors keep their meaning.
        return 3 * idf(self.df[term]) / idf(1) * (0.25 if term in _COMMON_STEMS else 1.0)

    def _asked_weight(self, term: str) -> float:
        """What most memories mention, such as the product's name, tells them apart no better than filler."""
        everywhere = self.subjects >= 3 and self.df[term] > self.subjects / 2 and term not in _COMMON_STEMS
        return self.weight(term) * (0.25 if everywhere else 1.0)

    def _score(self, query: Iterable[str], tf: Counter[str], length: float) -> dict[str, float]:
        norm = _K1 * (1 - _B + _B * length / self.mean)
        return {t: self._asked_weight(t) * tf[t] * (_K1 + 1) / (tf[t] + norm) for t in query if t in tf}

    def search(self, query: str, floor: float) -> list[Hit]:
        """Every memory above the relevance floor, best first."""
        asked = terms(query)
        whole = sum(map(self._asked_weight, asked)) or 1.0
        floor *= max(1.0, len(asked) / LONG)
        hits = []
        for m, tf, length in self.docs:
            parts = self._score(asked, tf, length)
            covered = sum(self._asked_weight(t) for t in parts) / whole
            score = sum(parts.values()) * (1 + COVERAGE * covered**2)
            if score >= floor:
                hits.append(Hit(m, score, [asked[t] for t in sorted(parts, key=lambda t: -parts[t])]))
        return sorted(hits, key=lambda h: -h.score)

    def similar(self, new: Memory) -> list[Memory]:
        """Memories that seem to be about the same subject as `new`, closest first."""
        scored = [(self.closeness(new, m), m) for m, _, _ in self.docs]
        return [m for s, m in sorted(scored, key=lambda x: -x[0]) if s >= SAME_SUBJECT]

    def closeness(self, a: Memory, b: Memory) -> float:
        """Cosine of the two memories, over words weighted by how telling they are."""
        va, vb = self._vector(a), self._vector(b)
        dot = sum(v * vb[t] for t, v in va.items() if t in vb)
        size = math.sqrt(sum(v * v for v in va.values()) * sum(v * v for v in vb.values()))
        return dot / size if size else 0.0

    def _vector(self, m: Memory) -> dict[str, float]:
        tf: Counter[str] = Counter()
        for text, w in ((m.title, 3.0), (" ".join(m.cues), 1.0), (m.body, 1.0)):
            for word in words(text, split=False):  # a name is one thing here, not three
                tf[stem(word)] += w
        return {t: (1 + math.log(n)) * self.weight(t) for t, n in tf.items()}
