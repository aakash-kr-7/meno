# MENO

Project memory that follows you across coding agents, and knows when it has gone stale.

You decide something in one tool. Tomorrow another tool already knows, with the reason. If the decision was
reversed since, it gets the new one. If the code behind it changed, it is told to check first.

## Install

Needs [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer. No Docker, no API key, no background service.

    uv tool install git+https://github.com/aakash-kr-7/meno
    cd your-project && meno setup

`meno setup` connects the agents it finds: Claude Code, Codex, VS Code Copilot and Cursor. It edits only files inside
the project, backs them up first, and prints the one approval step each agent asks for. `meno uninstall` reverses it.
`meno doctor` says what is wrong and how to fix it.

MENO is not on PyPI. The packages `meno` and `meno-cli` there are not this project.

## What a memory is

A Markdown file in `.meno/memory`, meant to be committed:

    +++
    id = "uza7pj"
    kind = "decision"
    created = "2026-12-25T07:21:40Z"
    by = "claude-code"
    replaces = ["sm3b38"]
    cues = ["which database does storage use", "sync todos between machines"]

    [[evidence]]
    path = "src/storage.py"
    quote = '''
    def _connect():
        return psycopg.connect(os.environ["DATABASE_URL"])'''
    +++
    # Store todos in Postgres

    Todos are shared across two laptops, which a local file cannot do.

- **`replaces`** retires the older memory. Searching for the old choice finds the new one.
- **`evidence`** is the code the claim rests on. When those lines disappear, the memory is marked CHECK FIRST.
- A new memory on the same subject as an old one is not saved until the agent says how the two relate.

## What reaches each agent without it asking

| | Session start | Each prompt | Reading or editing a file | Asked to save a decision | Tried with the real tool |
| --- | --- | --- | --- | --- | --- |
| Claude Code | yes | yes | yes | yes | yes |
| Codex | yes | yes | edits only | yes | configuration only |
| VS Code Copilot | yes | no | yes | yes | no |
| Cursor | no | no | no | no | no |

Codex runs hooks only after you trust them in `/hooks`. In Cursor a rule tells the agent to look things up, which it
may forget. The other rows follow each vendor's documentation. Any other MCP client can run `meno mcp`.

## Limits

- An agent may still not save something worth saving. MENO asks once, when a prompt sounds like it settles something,
  and it recognises that in English only.
- MENO notices that code changed, not that a claim became false. A claim can be wrong with its lines untouched.
- Search is by words. It finds rephrased questions less often than direct ones; the numbers are in
  [docs/DESIGN.md](docs/DESIGN.md#measured-results).
- Memory in a repository you cloned was written by someone else, and is shown to your agent. Read it like `AGENTS.md`.

## Commands

    meno list [--flagged] [--all]     what is known; --flagged exits 1 if anything needs a check
    meno recall which database        search
    meno show ID                      one memory, its evidence and history
    meno remember "Title" --why "..." --evidence src/db.py:4-7
    meno confirm ID [--evidence ...]  still true
    meno retire ID reason             no longer matters

## Working on MENO

    uv sync
    uv run pytest                 # temporary folders only, no network
    uv run python evals/run.py    # retrieval quality

The reasoning is in [docs/DESIGN.md](docs/DESIGN.md). MIT licence.
