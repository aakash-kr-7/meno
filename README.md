<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.png">
    <img src="assets/logo-light.png" alt="MENO" width="340">
  </picture>
</p>

<p align="center">
  Project memory for coding agents that notices when it has gone stale.<br>
  <a href="https://aakash-kr-7.github.io/meno/">Playground</a> ·
  <a href="docs/DESIGN.md">Design notes</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

You settle something in Claude Code on Monday. On Thursday you open Codex and it suggests the option you already threw
out. Or it does remember, and what it remembers was reversed on Wednesday.

MENO keeps a project's decisions as Markdown files in the repository, where every agent can reach them. Each one can quote
the few lines of code it rests on. When those lines disappear, the memory is marked **CHECK FIRST**. When a new decision
looks like it covers the same ground, MENO won't save it until the agent says how the two relate.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/demo-dark.svg">
    <img src="assets/demo-light.svg" alt="meno demo in a terminal. One agent saves a decision. A second one finds it. An unrelated question gets nothing. The code changes and the memory is flagged. A contradicting decision is held back, then replaces the old one. Asking in the old words finds the new decision." width="640">
  </picture>
</p>

That is `meno demo`, recorded by [a script](scripts/record_demo.py): two real server processes in a throwaway folder. The
pauses are added; the real run takes a few seconds.

## Install

You need [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer. There is no Docker, API key, database or background
service.

```sh
uv tool install git+https://github.com/aakash-kr-7/meno
meno demo
```

Then, in the folder of a project you work on:

```sh
meno setup
```

`setup` connects the agents it finds, edits only files inside the project, backs up what it edits, and prints the one
approval step each agent wants. If you commit those files, your teammates need `meno` installed too. `meno doctor` says what is wrong and how to fix it. `meno uninstall` puts everything back
and leaves your memories.

If the shell can't find `meno`, run `uv tool update-shell` and open a new terminal. MENO is not on PyPI, and the `meno`
package there is an unrelated project.

## How a memory goes stale

```mermaid
flowchart LR
    S([Saved with its lines]) --> C[Current]
    C -- the lines disappear --> K[CHECK FIRST]
    K -- confirmed with the new lines --> C
    K -- a newer decision replaces it --> R[Replaced]
    C -- a newer decision replaces it --> R
    K -- no longer matters --> T[Retired]
```

No file ever says "stale" or "replaced". MENO works that out from your files each time a memory is read, so switching to
an old branch gives you the decisions that held on that branch. A memory saved without evidence stays current until someone
replaces or retires it, and is marked as impossible to check. Age is shown and never counted: a two-year-old decision can
still govern every file, and yesterday's may already be wrong.

A memory is a file you can read, edit and review in a pull request:

```markdown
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
```

`replaces` retires the older memory, and searching for the old choice finds the new one. `cues` are other ways someone
might ask. The agent writes them when it saves.

## See what it knows

```sh
meno view "how do we store prices"
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/view-dark.png">
  <img src="assets/view-light.png" alt="The meno view page. One memory answers the question with a score of 12, split between the words prices and store, and is marked Check first. Two others share only the word store, fall short of the floor and are left out.">
</picture>

One local page with every memory, what has gone stale, what replaced what, and which words put each result where it is.
The marks on each bar are the two scores a match has to reach: the lower one when an agent asked, the higher one before
MENO speaks up unasked. The picture shows the made-up shop project from [`evals/`](evals/corpus.json). The page is a file, so nothing is
served or uploaded.

The [playground](https://aakash-kr-7.github.io/meno/) lets you try the same ranking in a browser: save, ask, edit the
code, reverse the decision. It also runs from a clone, by opening `site/index.html`.

## What each agent gets without asking

| | At session start | With each prompt | When a file is touched | Nudged to save | Tried with the real tool |
| --- | --- | --- | --- | --- | --- |
| Claude Code | yes | yes | read or edited | yes | yes |
| Codex | yes | yes | edited | yes | configuration only |
| VS Code Copilot | yes | no | read or edited | yes | no |
| Cursor | no | no | no | no | no |

The last column matters. For Claude Code, "yes" means single sessions with version 2.1.332 on Windows 11. The other rows
follow each vendor's documentation and pass tests on sample input. If you use one of those agents,
[a report](https://github.com/aakash-kr-7/meno/issues) either way is useful.

<details>
<summary><b>Claude Code</b></summary>

`meno setup claude` writes `.mcp.json` and `.claude/settings.json`. Start `claude` in the project and approve the
meno server when it asks. It asks once.

</details>

<details>
<summary><b>Codex</b></summary>

`meno setup codex` writes `.codex/config.toml` and `.codex/hooks.json`. Start `codex`, trust the project, then run
`/hooks` and trust the four meno hooks. Codex skips them until you do.

</details>

<details>
<summary><b>VS Code Copilot</b></summary>

`meno setup vscode` writes `.vscode/mcp.json` and `.github/hooks/meno.json`. Open the folder and start the meno
server from `.vscode/mcp.json` when asked. Copilot ignores what a prompt hook says, so memory arrives at session start and
when files are touched.

</details>

<details>
<summary><b>Cursor</b></summary>

`meno setup cursor` writes `.cursor/mcp.json` and a rule in `.cursor/rules/meno.mdc`. Switch the server on under
Settings, MCP. Nothing arrives unasked: the rule tells the agent to look things up, and it may forget.

</details>

<details>
<summary><b>Any other MCP client</b></summary>

Run `meno setup` once so the project has a `.meno` folder, then give the client this server:

```json
{ "mcpServers": { "meno": { "command": "meno", "args": ["mcp"] } } }
```

If the client doesn't start servers in the project folder, add `"--project", "/path/to/project"` to `args`.

</details>

## Limits

- **It sees that code changed, not that a claim became false.** A decision can be wrong with its lines untouched.
- **An agent may still not save something.** MENO asks once when a prompt sounds like it settles something, and it
  recognises that in English only.
- **Search is by words.** An agent that asked found the right memory for all 16 direct questions and 9 of 16 rephrased
  ones, and 22 of 32 irrelevant questions correctly got nothing. Unasked, MENO found 73% of what it should have and stayed
  quiet for 27 of those 32.
- **Some reversals get past it.** Of 12 new decisions that contradicted an old one without saying so, 9 were held back on
  their wording alone. So was 1 of 12 unrelated ones, which costs the agent a needless question.

  Both sets of numbers come from two invented projects that were kept out of the tuning. Their memories and prompts were
  generated, not collected from real work, so they are good for catching regressions and say little about your project. `uv run python
  evals/run.py` prints them, and [the design notes](docs/DESIGN.md#measured-results) explain them.
- **A cloned repository's memory was written by someone else**, and is shown to your agent. Read it like any other file
  that instructs one.
- **The credential check matches known shapes.** Look through `.meno/memory` before you push it.

## Commands

```text
meno demo                         the whole loop, in a throwaway folder
meno setup                        connect the agents used in this project
meno doctor                       what is wrong and how to fix it
meno uninstall                    undo setup, keep the memories

meno view [question]              every memory on one page, and why it ranks
meno list [--flagged] [--all]     what is known; --flagged exits 1 if anything needs a check
meno recall which database        search, as an agent would
meno show ID                      one memory, its evidence and history

meno remember "Title" --why "..." --cue "which database" --evidence src/db.py:4-7
meno confirm ID [--evidence ...]  still true
meno retire ID reason             no longer matters
```

In CI, `meno list --flagged` fails the job when code has moved out from under a decision.

## Why not the memory my agent already has?

Use it for your own preferences. It stays in one tool on one machine, and nothing checks it against the code. `AGENTS.md`
is shared, and is the right place for rules, but it is read whole every session and nobody notices which line went stale.
MENO is for what the project decided and why: shared with everyone who clones the repository, reviewed like code, and
flagged when the code under it changes. [The design notes](docs/DESIGN.md) go through the alternatives, including why there is no
database, no vector search and no decay over time.

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) is short. The most useful thing right now is a run with real Codex, Copilot or Cursor.

[MIT](LICENSE)
