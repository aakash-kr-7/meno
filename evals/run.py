"""Measure retrieval against evals/corpus.json and evals/queries.json.

    uv run python evals/run.py            # the numbers quoted in docs/DESIGN.md
    uv run python evals/run.py --misses   # and every prompt it got wrong

Settings were chosen on "shop" only. "mobile" and "infra" are held out. The
data is synthetic. The prompts were generated separately from the corpus,
without sight of the cues, so the cues cannot have been fitted to the prompts.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
from meno import search  # noqa: E402
from meno.memory import Memory  # noqa: E402
from meno.store import Project  # noqa: E402

HERE = Path(__file__).parent
STYLES = ("direct", "paraphrase", "task")


class Fixed(Project):
    """A project whose memories come from the corpus and not from disk."""

    def __init__(self, items: list[dict], cues: bool = True):
        self.memories = {
            m["id"]: Memory(
                m["id"], m["kind"], m["title"], m["body"], created=f"2026-01-{n:02}", by="eval",
                cues=m["cues"] if cues else [], replaces=m.get("replaces", []),
            )
            for n, m in enumerate(items, 1)
        }  # fmt: skip
        self._newer: dict[str, list[str]] = {}
        for m in self.memories.values():
            for old in m.replaces:
                self._newer.setdefault(old, []).append(m.id)
        self._status = {}


def load() -> tuple[dict, dict]:
    read = lambda name: json.loads((HERE / name).read_text("utf-8"))  # noqa: E731
    return read("corpus.json")["projects"], read("queries.json")


def measure(names: list[str], floor: float, limit: int, cues: bool = True, misses: bool = False) -> dict[str, float]:
    corpus, asked = load()
    projects = {n: Fixed(corpus[n], cues) for n in names}
    got = {s: [] for s in STYLES}
    rank, silent, returned, right = [], [], 0, 0
    for q in asked["queries"]:
        if q["project"] not in projects:
            continue
        ids = [h.memory.id for h in projects[q["project"]].recall(q["prompt"], limit, floor)]
        want = set(q["relevant"])
        returned += len(ids)
        right += len(want & set(ids))
        if want:
            got[q["style"]].append(bool(want & set(ids)))
            rank.append(next((1 / i for i, x in enumerate(ids, 1) if x in want), 0.0))
        else:
            silent.append(not ids)
        if misses and (not want & set(ids) if want else ids):
            print(f"  {q['project']:7}{q['style']:11}want {sorted(want) or '-'} got {ids or '-'}: {q['prompt'][:110]}")
    mean = lambda xs: sum(xs) / len(xs) if xs else 0.0  # noqa: E731
    out = {s: mean(got[s]) for s in STYLES}
    out["all"] = mean([x for s in STYLES for x in got[s]])
    out["mrr"], out["silent"], out["precision"] = mean(rank), mean(silent), right / max(returned, 1)
    caught, false = [], []
    for c in asked["conflicts"]:
        if c["project"] in projects:
            p, n = projects[c["project"]], c["new"]
            new = Memory("new", n["kind"], n["title"], n["body"], created="")
            found = {m.id for m in search.Index(p.current()).similar(new)}
            if c["same_subject_as"]:
                caught.append(bool(found & set(c["same_subject_as"])))
            else:
                false.append(bool(found))
    out["reversal caught"], out["needless question"] = mean(caught), mean(false)
    return out


def hard_cases() -> tuple[float, float]:
    """How often nothing is injected for pasted text, and for irrelevant prompts in projects with 3 memories."""
    corpus, asked = load()
    repo = HERE.parent
    texts = [f.read_text("utf-8") for f in (repo / "LICENSE", *sorted((repo / "src" / "meno").glob("*.py")))]
    pasted = [not Fixed(ms).recall(t, 3, search.UNASKED) for ms in corpus.values() for t in texts]
    tiny = []
    for name, ms in corpus.items():
        for start in range(0, 18, 3):
            p = Fixed(ms[start : start + 3])
            quiet = (q["prompt"] for q in asked["queries"] if q["project"] == name and not q["relevant"])
            tiny += [not p.recall(q, 3, search.UNASKED) for q in quiet]
    return sum(pasted) / len(pasted), sum(tiny) / len(tiny)


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--misses", action="store_true")
    misses = args.parse_args().misses
    held = ["mobile", "infra"]
    print(f"{'':44}" + "".join(f"{h:>12}" for h in (*STYLES, "all", "MRR", "stays quiet", "precision")))
    for label, names, floor, limit, cues in (
        ("unasked, shop (tuned on)", ["shop"], search.UNASKED, 3, True),
        ("unasked, mobile + infra (held out)", held, search.UNASKED, 3, True),
        ("asked, shop (tuned on)", ["shop"], search.ASKED, 5, True),
        ("asked, mobile + infra (held out)", held, search.ASKED, 5, True),
        ("asked, held out, memories without cues", held, search.ASKED, 5, False),
    ):
        r = measure(names, floor, limit, cues, misses and cues)
        cells = [f"{r[k]:.0%}" for k in (*STYLES, "all")] + [
            f"{r['mrr']:.2f}",
            f"{r['silent']:.0%}",
            f"{r['precision']:.0%}",
        ]
        print(f"{label:44}" + "".join(f"{c:>12}" for c in cells))
    pasted, tiny = hard_cases()
    print(f"\nunasked, stays quiet: {pasted:.0%} for pasted source files, {tiny:.0%} in projects of three memories")
    print("\nnew memory that reverses an old one without saying so:")
    for label, names in (("shop (tuned on)", ["shop"]), ("mobile + infra (held out)", held)):
        r = measure(names, search.UNASKED, 3)
        print(f"  {label:28} caught {r['reversal caught']:.0%}, needless question {r['needless question']:.0%}")


if __name__ == "__main__":
    main()
