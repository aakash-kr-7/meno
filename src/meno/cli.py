"""The `meno` command."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

from . import __version__


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="meno", description="Project memory that follows you across coding agents and knows when it is stale."
    )
    ap.add_argument("--version", action="version", version=f"meno {__version__}")
    sub = ap.add_subparsers(dest="cmd", metavar="command")

    def cmd(name: str, help: str) -> argparse.ArgumentParser:
        c = sub.add_parser(name, help=help, description=help)
        c.add_argument("--project", help="project folder, if not the current one")
        return c

    c = cmd("setup", "connect MENO to the coding agents used in this project")
    c.add_argument("agents", nargs="*", metavar="agent", help="only these: claude, codex, vscode, cursor")
    c.add_argument("--for", dest="clients", default="", help="the same, comma separated")
    cmd("uninstall", "undo setup in this project; memories stay")
    cmd("doctor", "say what is wrong and how to fix it")
    c = cmd("recall", "search the project's memory")
    c.add_argument("query", nargs="+")
    c = cmd("list", "list current memories, newest first")
    c.add_argument("--flagged", action="store_true", help="only those that need a check; exit code 1 if there are any")
    c.add_argument("--all", action="store_true", help="include replaced and retired memories")
    c = cmd("show", "show one memory with its evidence and history")
    c.add_argument("id")
    c = cmd("remember", "save a memory")
    c.add_argument("title")
    c.add_argument("--why", required=True, help="the reason, and what was rejected")
    c.add_argument("--kind", default="decision", help="decision, convention, gotcha or fact")
    c.add_argument("--cue", action="append", default=[], help="a phrase someone would search for; repeatable")
    c.add_argument("--evidence", action="append", default=[], help="path:start-end this rests on; repeatable")
    c.add_argument("--replaces", action="append", default=[], metavar="ID")
    c.add_argument("--separate-from", action="append", default=[], metavar="ID")
    c = cmd("confirm", "record that a flagged memory still holds")
    c.add_argument("id")
    c.add_argument("--evidence", action="append", default=[], help="where the code is now, as path:start-end")
    c = cmd("retire", "withdraw a memory that no longer applies")
    c.add_argument("id")
    c.add_argument("reason", nargs="+")
    cmd("mcp", "run the MCP server; coding agents start this themselves")
    c = sub.add_parser(
        "demo", help="watch the whole loop run in a throwaway folder", description="watch the whole loop"
    )
    c.add_argument("--keep", action="store_true", help="leave the folder behind")
    c = cmd("view", "open a page that shows every memory and why it ranks where it does")
    c.add_argument("query", nargs="*", help="a question to start with")
    c.add_argument("--no-open", action="store_true", help="write the page and print where it is")
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["hook"]:  # the hot path: no argument parser, and never a failure
        from . import hooks

        client, event = (argv[1:] + ["", ""])[:2]
        if event in hooks.EVENTS and (out := hooks.run(client, event, sys.stdin.read())):
            print(out)
        return 0
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        print("\nNew here? `meno demo` shows what it does. `meno setup`, in a project folder, connects your agents.")
        return 0

    from .memory import Refused

    try:
        return globals()[f"_{args.cmd}"](args) or 0
    except Refused as e:
        print(f"meno: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"meno: {e}", file=sys.stderr)
        return 1


def _setup(args) -> int:
    from pathlib import Path

    from . import install
    from .store import NoProject, Project

    try:
        p = Project(args.project, own=True)
    except NoProject:  # no git here: this folder becomes the project
        here = Path(args.project or os.getcwd()).resolve()
        if here == Path.home() or here == Path(here.anchor):
            print(f"meno: {here} is not a project folder. Go to one and run this again.", file=sys.stderr)
            return 1
        (here / ".meno" / "memory").mkdir(parents=True)
        p = Project(here)
    if keys := [k.strip().lower() for k in [*args.agents, *args.clients.split(",")] if k.strip()]:
        if unknown := [k for k in keys if k not in install.CLIENTS]:
            print(f"meno: unknown agent {unknown[0]!r}. Choose from {', '.join(install.CLIENTS)}", file=sys.stderr)
            return 2
    else:
        keys = install.detect(p.root)
    p.prepare()
    print(f"Project: {p.root}")
    if not keys:
        print(
            "\nThe folder is ready, but no known coding agent was found. Name one with `meno setup claude`, or give any MCP client "
            "this server:\n" + json.dumps({"mcpServers": {"meno": {"command": "meno", "args": ["mcp"]}}}, indent=2)
        )
        return 0
    failed = False
    for key in keys:
        c = install.CLIENTS[key]
        print(f"\n{c.name}")
        for line in install.setup(p, key):
            failed |= line.startswith("FAILED")
            print("  " + line.replace("\n", "\n  "))
        print(f"  Next: {c.after}")
        print(f"  {c.unasked}")
    if any((d / ".git").exists() for d in (p.root, *p.root.parents)):
        print("\nMemories are files in .meno/memory. Commit them, and the files above, to share them with your team.")
        print("Everyone who uses those files needs `meno` installed, or their agent reports a failing hook.")
    else:
        print("\nMemories are files in .meno/memory. This folder is not in git, so they stay on this machine.")
    if not shutil.which("meno"):
        print(
            "\nThe `meno` command is not on PATH, so no agent can start it yet. Run `uv tool update-shell`, then open"
        )
        print("a new terminal and restart your editor.")
    print("`meno doctor` checks that everything works. `meno uninstall` undoes this.")
    return int(failed)


def _uninstall(args) -> int:
    from . import install, render
    from .store import Project

    p = Project(args.project)
    said = install.uninstall(p)
    print("\n".join(said) or "Nothing to undo: no agent is connected here.")
    if p.memories:
        print(f"{render.count(len(p.memories))} left in {p.dir}. Delete that folder if you do not want them.")
    return int(any(line.startswith("FAILED") for line in said))


def _doctor(args) -> int:
    from .doctor import diagnose

    checks = diagnose(args.project)
    for c in checks:
        print(f"{'ok  ' if c.ok else 'note' if c.ok is None else 'BAD '}  {c.what}")
        if c.fix and not c.ok:
            print(f"      fix: {c.fix}")
    bad = sum(c.ok is False for c in checks)
    print(f"\n{bad} problem{'s' if bad != 1 else ''} found." if bad else "\nEverything works.")
    return int(bad > 0)


def _recall(args) -> int:
    from . import render
    from .store import Project

    p = Project(args.project)
    found = p.recall(" ".join(args.query))
    none = "Nothing relevant is recorded."
    if p.current():
        none += f" `meno list` shows all {len(p.current())}."
    print("\n".join(filter(None, ["" if found else none, render.hits(p, found)])))
    return 0


def _list(args) -> int:
    from . import render
    from .store import Project

    p = Project(args.project)
    if args.flagged:
        found = p.flagged()
        print("\n\n".join(render.full(p, m) for m in found) or "Nothing needs a check.")
        return int(bool(found))
    found = sorted(p.memories.values(), key=lambda m: m.created, reverse=True) if args.all else p.current()
    none = "No memories yet."
    if p.memories:
        none = f"Nothing is current. `meno list --all` shows {render.count(len(p.memories), 'older')}."
    print("\n".join(render.line(p, m) for m in found) or none)
    if p.broken:
        print(f"{len(p.broken)} files could not be read. `meno doctor` says why.", file=sys.stderr)
    return 0


def _show(args) -> int:
    from . import render
    from .store import Project

    p = Project(args.project)
    print(render.history(p, p.get(args.id)))
    return 0


def _remember(args) -> int:
    from . import render
    from .store import Project, SameSubject

    p = Project(args.project)
    try:
        m, new = p.remember(
            args.kind, args.title, args.why, cues=args.cue, evidence=args.evidence,
            replaces=args.replaces, separate_from=args.separate_from, by="cli",
        )  # fmt: skip
    except SameSubject as e:
        print("Not saved yet. It looks like the same subject as:", file=sys.stderr)
        for m in e.similar:
            print(f"  {render.line(p, m)}", file=sys.stderr)
        print("Run it again with --replaces ID or --separate-from ID for each.", file=sys.stderr)
        return 1
    print(("Saved.\n" if new else "Already known.\n") + render.full(p, m))
    return 0


def _confirm(args) -> int:
    from . import render
    from .store import Project

    p = Project(args.project)
    print("Confirmed.\n" + render.full(p, p.confirm(args.id, args.evidence)))
    return 0


def _retire(args) -> int:
    from .store import Project

    m = Project(args.project).retire(args.id, " ".join(args.reason))
    print(f"Retired [{m.id}] {m.title}")
    return 0


def _demo(args) -> int:
    from .demo import run

    return run(args.keep)


def _view(args) -> int:
    from .store import Project
    from .view import write

    file = write(Project(args.project), " ".join(args.query))
    print(file)
    if not args.no_open:
        import webbrowser

        webbrowser.open(file.as_uri())
    return 0


def _mcp(args) -> int:
    from .server import build

    build(args.project).run(transport="stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
