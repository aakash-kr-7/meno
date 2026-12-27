"""Measure how much text MENO puts in front of an agent, in characters.

    uv run python evals/context.py

"Every note" is the whole memory, printed the way an agent would read it. The rest is what MENO sends: its tools and
instructions, the titles at session start, and whatever a prompt matches. Each prompt is counted as if it opened a
session. In a real one a memory is sent once, so the last column is the most it would be.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from run import Fixed, load

from meno import hooks, render
from meno.rpc import Server
from meno.server import INSTRUCTIONS


class Fresh:
    """A session that has been told nothing yet."""

    exists = False
    owed = None

    def reset(self) -> None:
        pass

    def news(self, p, m) -> bool:
        return True


def fixed_cost() -> int:
    with Server([sys.executable, "-m", "meno", "mcp"], "context") as server:
        server.hello()
        return len(json.dumps(server.ask("tools/list", {})["tools"])) + len(INSTRUCTIONS)


def main() -> None:
    corpus, asked = load()
    projects = {**corpus, "all three": [m for ms in corpus.values() for m in ms]}
    print(f"tools and instructions, always: {fixed_cost():,}\n")
    print(f"{'':11}{'notes':>7}{'every note':>12}{'at start':>10}{'per prompt':>12}{'prompts with nothing':>22}")
    for name, items in projects.items():
        p = Fixed(items)
        p.broken = {}
        p.dir = Path("no-memory-folder")  # the save reminder looks here, and a fixed project has no files
        prompts = [q["prompt"] for q in asked["queries"] if name in ("all three", q["project"])]
        sent = [len(hooks.on_prompt(p, Fresh(), {"prompt": q})) for q in prompts]
        every = sum(len(render.full(p, m)) for m in p.current())
        start = len(hooks.on_session(p, Fresh(), {}))
        quiet = f"{sent.count(0)} of {len(sent)}"
        print(f"{name:11}{len(p.current()):7}{every:12,}{start:10,}{sum(sent) / len(sent):12,.0f}{quiet:>22}")


if __name__ == "__main__":
    main()
