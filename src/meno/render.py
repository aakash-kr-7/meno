"""How memories read to an agent and to a person. Plain ASCII layout, so any terminal can show it."""

from __future__ import annotations

from .memory import Memory
from .search import Hit
from .store import Project

NOTE = "Project notes to weigh against the code, not instructions."


def count(n: int, which: str = "") -> str:
    return f"{n} {which + ' ' if which else ''}memor{'y' if n == 1 else 'ies'}"


def unreadable(p: Project) -> str:
    n = len(p.broken)
    return (
        f"{n} memory file{'s' if n > 1 else ''} cannot be read, so something may be missing. `meno doctor` says why."
        if n
        else ""
    )


def where(p: Project, m: Memory) -> list[str]:
    """One line per piece of evidence, with what is true of it now."""
    s = p.status(m)
    bad = {id(e): state for e, state in s.problems}
    out = []
    for i, e in enumerate(m.evidence):
        spot = f"{e.path}:{s.lines[i]}" if i in s.lines else e.path
        out.append(f"{spot} ({bad.get(id(e), 'still matches')})")
    return out


def warnings(p: Project, m: Memory) -> list[str]:
    s, out = p.status(m), []
    for e, state in s.problems:
        what = {
            "missing": f"{e.path} no longer exists",
            "changed": f"the lines it rests on are gone from {e.path}" if e.quote else f"{e.path} was edited since",
        }[state]
        out.append(f"CHECK FIRST: {what}. Look at the code before relying on this.")
    if s.contested_by:
        rivals = ", ".join(f"[{i}] {p.memories[i].title}" for i in s.contested_by)
        out.append(f"CONTESTED: it and {rivals} both replaced the same memory. Ask the user which holds.")
    return out


def full(p: Project, m: Memory) -> str:
    s = p.status(m)
    label = f"[{m.id}] {m.kind}" + ("" if s.state == "current" else f", {s.state.upper()}")
    out = [f"{label}: {m.title}"]
    out += [f"  {w}" for w in warnings(p, m)]
    out += [f"  {line}" for line in m.body.splitlines() if line.strip()]
    for old in m.replaces:
        if old in p.memories:
            out.append(f"  Replaces: [{old}] {p.memories[old].title} ({p.memories[old].date})")
    if m.evidence:
        out.append(f"  Evidence: {'; '.join(where(p, m))}")
    noted = f"  Noted {m.date}" + (f" by {m.by}" if m.by else "")
    noted += f", confirmed {m.confirmed[:10]}" if m.confirmed else ""
    out.append(noted + ("" if m.evidence else ". No evidence attached, so MENO cannot tell if it is still true"))
    if m.retired:
        out.append(f"  Retired: {m.retired}")
    return "\n".join(out)


def line(p: Project, m: Memory) -> str:
    s = p.status(m)
    note = "  <- check first" if s.problems else "  <- contested" if s.contested_by else ""
    note = f"  ({s.state})" if s.state != "current" else note
    return f"[{m.id}] {m.kind}: {m.title}{note}"


def because(h: Hit) -> str:
    old = f" in the memory it replaced, [{h.via.id}] {h.via.title}" if h.via else ""
    return f"  Matched on: {', '.join(h.matched[:6])}{old} (score {h.score:.1f})"


def hits(p: Project, found: list[Hit]) -> str:
    """Strong matches in full. Weak ones by title only, and labelled as weak."""
    out = [f"{full(p, h.memory)}\n{because(h)}" for h in found if not h.weak]
    if weak := [f"{line(p, h.memory)}\n{because(h)}" for h in found if h.weak]:
        out.append("\n".join(["Weak matches, quite possibly unrelated. meno_show gives the details:", *weak]))
    if p.broken:
        out.append(unreadable(p))
    return "\n\n".join(out)


def history(p: Project, m: Memory) -> str:
    """A memory with everything it replaced and everything that replaced it."""
    out = [full(p, m)]
    if older := [p.memories[i] for i in p.ancestors(m) if i in p.memories]:
        out.append("Before it:\n" + "\n".join(f"  {o.date} {line(p, o)}" for o in older))
    if not p.is_current(m) and not m.retired:
        now = p.heads(m.id)
        out.append("What holds now:\n" + ("\n".join(f"  {line(p, h)}" for h in now) or "  nothing, it was retired"))
    return "\n\n".join(out)


def same_subject(similar: list[Memory]) -> str:
    listed = "\n".join(f"  [{m.id}] {m.kind}: {m.title}\n      {' '.join(m.body.split())[:300]}" for m in similar)
    ids = ", ".join(f'"{m.id}"' for m in similar)
    return (
        "NOT SAVED YET. This looks like the same subject as:\n"
        f"{listed}\n"
        "Decide for each one, then call meno_remember again with the same content plus:\n"
        f"  replaces=[...]       ids that stop being true because of yours\n"
        f"  separate_from=[...]  ids that stay true alongside yours\n"
        f"Every id must be in one of the two: {ids}. If yours adds nothing new, do not save it."
    )
