<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/hero-phone.svg">
    <img src="assets/hero.svg" alt="MENO. Sticky notes for coding agents. They peel off when the code changes. A yellow note saying Keep todos in SQLite is stuck to two lines of a Python file. The lines change, the note comes loose and gets a red tag, Check first. Then a green note takes its place: Keep todos in Postgres.">
  </picture>
</p>

<p align="center">
  <b><a href="https://aakash-kr-7.github.io/meno/">Play with it in your browser</a></b> ·
  <a href="#get-it-running">Install</a> ·
  <a href="#where-its-not-great">Where it's not great</a> ·
  <a href="docs/DESIGN.md">Design notes</a>
</p>

MENO gives your coding agents one shared memory of what your project decided and why. Every decision is a small Markdown
file in your repo, and it quotes the lines of code it's about. When an agent asks, MENO goes and looks for those lines. If
they're gone, the agent still gets the note, but it's marked **CHECK FIRST**.

It works with Claude Code, Codex, VS Code Copilot and Cursor over MCP. There's no database, no API key, no account and
nothing running in the background.

```sh
uv tool install git+https://github.com/aakash-kr-7/meno
meno demo
```

## Why I built it

MENO started as me playing around with MCP and memory graphs. Then I was building [Asweare](https://asweare.app) with a
bunch of coding agents, and I actually needed it, because you decide something in one chat and the next chat has no idea.

So I kept notes for them by hand, and it got out of hand. At one point it was 542 records and about 260,000 words, and
every agent was supposed to go through the parts that mattered before it touched anything. That's a lot of tokens before a
single line of code gets written. And I kept changing my mind, because that's how you build something, so the old decision
was still sitting in there sounding just as sure as the new one.

I deleted 531 of them. MENO is what I use now.

## Watch it work

<p align="center">
  <picture>
    <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="assets/demo-dark-phone.svg">
    <source media="(max-width: 600px)" srcset="assets/demo-light-phone.svg">
    <source media="(prefers-color-scheme: dark)" srcset="assets/demo-dark.svg">
    <img src="assets/demo-light.svg" alt="meno demo in a terminal. One agent saves a decision. A second one finds it. An unrelated question gets nothing. The code changes and the memory is flagged. A contradicting decision is held back, then replaces the old one. Asking in the old words finds the new decision." width="640">
  </picture>
</p>

That's `meno demo`, and it isn't a mockup. [A script](scripts/record_demo.py) ran it and drew what came back: two real
server processes in a throwaway folder. I only added the pauses, because the real thing is over in a
second or two.

## Your turn, you're the agent

It's your first day on a project you've never seen. Somebody asks you **"why are we on SQLite again?"**, so you ask MENO,
and this comes back:

```text
[v45zju] decision: Keep todos in SQLite
  CHECK FIRST: the lines it rests on are gone from src/storage.py. Look at the code before relying on this.
  Two processes write at once, and a JSON file lost writes.
  Evidence: src/storage.py (changed)
```

What do you do?

<details>
<summary><b>Tell them it's because two processes write at once</b></summary>

<br>

You've just explained a database that isn't there anymore, and you sounded very sure about it. That's the exact thing MENO
is trying to stop. Pick again.

</details>

<details>
<summary><b>Ignore the note, it's clearly old</b></summary>

<br>

Not yet, because it could still be right. Maybe somebody only moved those lines to another file. If that's what happened,
you point the note at the new spot and carry on:

```sh
meno confirm v45zju --evidence src/db.py:5-6
```

MENO knows the lines are gone. It doesn't know what that means, so somebody has to look.

</details>

<details>
<summary><b>Open <code>src/storage.py</code> and look</b></summary>

<br>

Yes. And it says `psycopg.connect(os.environ["DATABASE_URL"])`, so it's on Postgres now and nobody wrote that down. You
find out why, and you save it:

```text
$ meno remember "Keep todos in Postgres" --evidence src/storage.py:7 \
    --why "Todos are shared between two laptops, which a local file cannot do."

Not saved yet. It looks like the same subject as:
  [v45zju] decision: Keep todos in SQLite  <- check first
Run it again with --replaces ID or --separate-from ID for each.
```

It won't let you leave two opposite decisions lying next to each other. You run it again with `--replaces v45zju`, and now
the next person who asks the old question gets the new answer:

```text
$ meno recall "why are we on sqlite again?"

[m2enp7] decision: Keep todos in Postgres
  Todos are shared between two laptops, which a local file cannot do.
  Replaces: [v45zju] Keep todos in SQLite
  Evidence: src/storage.py:7 (still matches)
```

That's the whole idea. You can do the rest of it in [the playground](https://aakash-kr-7.github.io/meno/).

</details>

## Get it running

You need [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer.

```sh
uv tool install git+https://github.com/aakash-kr-7/meno
```

Then go to the folder of a project you work on:

```sh
meno setup
```

`setup` finds the agents you use there, connects them, and tells you the one thing each of them wants you to approve. It
only edits files inside the project and it backs up what it edits. If you commit those files, your teammates need `meno`
installed too.

If something's off, `meno doctor` says what's wrong and how to fix it. `meno uninstall` puts everything back and leaves
your memories alone. If the shell can't find `meno`, run `uv tool update-shell` and open a new terminal.

> [!NOTE]
> MENO isn't on PyPI yet. The `meno` package you'll find there is somebody else's project.

After that you mostly just work. The agent saves decisions when you make them, and gets the ones that matter without you
asking. How much of that happens depends on the agent:

| | At session start | With each prompt | When a file is touched | Nudged to save | Tried with the real tool |
| --- | --- | --- | --- | --- | --- |
| Claude Code | yes | yes | read or edited | yes | yes |
| Codex | yes | yes | edited | yes | configuration only |
| VS Code Copilot | yes | no | read or edited | yes | no |
| Cursor | no | no | no | no | no |

Look at that last column. I use Claude Code, so that's the one I've watched work, in single sessions with version 2.1.332 on
Windows 11. The rest is built from each tool's own docs and passes tests on sample input. If you use one of those,
[tell me what breaks](https://github.com/aakash-kr-7/meno/issues). "It worked" helps too.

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

## What a note looks like

It's a file in `.meno/memory`. You can read it, edit it, and review it in a pull request like everything else.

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
def connect():
    return psycopg.connect(os.environ["DATABASE_URL"])'''
+++
# Store todos in Postgres

Todos are shared across two laptops, which a local file cannot do.
```

- **`evidence`** is what it's stuck to. A quote can be 12 lines at most, because an agent once quoted a whole file, and then
  any edit at all would've set it off.
- **`replaces`** retires the older note. If you search for the old choice you get the new one.
- **`cues`** are other ways somebody might ask. The agent writes them when it saves.

No file ever says "stale" in it. MENO works that out every time a note is read, so if you check out an old branch you get
the decisions that were true on that branch.

```mermaid
flowchart LR
    S([Saved with its lines]) --> C[Current]
    C -- the lines disappear --> K[CHECK FIRST]
    K -- still true, new lines --> C
    K -- a newer decision replaces it --> R[Replaced]
    C -- a newer decision replaces it --> R
    K -- no longer matters --> T[Retired]
```

A note saved without evidence stays current until somebody replaces or retires it, and it says that it can't be checked.
Age is shown but it never counts against a note. A two-year-old decision can still be running everything, and yesterday's
can already be wrong.

## What it does to your tokens

This was a big part of it for me. A memory tool that puts everything into every chat is just my pile of notes again.

So an agent gets a list of titles when it starts, never more than 20, and after that only the notes that match what it's
doing. It gets each one once, unless the code under it breaks. If nothing matches, it gets no
notes, only a short reminder to save when you seem to have decided something.

I measured it in characters, on the three sample projects in [`evals/`](evals/) and then on all of them thrown together:

| | Reading every note | MENO, at the start | MENO, per prompt on average |
| --- | --: | --: | --: |
| 17 notes | 6,100 to 6,600 | about 1,450 | 310 to 400 |
| 51 notes | 18,900 | 1,740 | 370 |

The catch is that its tools and instructions take about 4,700 characters by themselves. So with 17 notes you're not saving
anything, you could just read them all. It starts to make sense when the pile grows, because the pile keeps growing and the
start doesn't. `uv run python evals/context.py` prints these numbers.

## See what it knows

```sh
meno view "how do we store prices"
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/view-dark.png">
  <img src="assets/view-light.png" alt="The meno view page. One memory answers the question with a score of 12, split between the words prices and store, and is marked Check first. Two others share only the word store, fall short of the floor and are left out.">
</picture>

It's one page on your own machine with every note, what's gone stale, what replaced what, and which words put each result
where it is. The two marks on each bar are the scores a note has to reach. The lower one is for when an agent asked, and the
higher one is for when MENO speaks up by itself. The picture is the made-up shop project from
[`evals/`](evals/corpus.json). It's just a file, so nothing gets served or uploaded.

## Where it's not great

- **It sees that code changed. It doesn't know if you were wrong.** A decision can be wrong with its lines still sitting
  there.
- **An agent can still forget to save something.** MENO asks once when a prompt sounds like it settles something, and it
  only gets that in English.
- **It searches by words.** An agent that asked found the right note for all 16 direct questions, but only 9 of 16 when
  they were worded differently. For 32 questions that had nothing to do with the notes, it correctly gave nothing for 22.
  When nobody asks and MENO speaks up by itself, it found 73% of what it should have and stayed quiet for 27 of those 32.
- **Some reversals get past it.** I gave it 12 new decisions that went against an old one without saying so, and it caught
  9. It also stopped 1 of 12 that were fine, which costs the agent one pointless question.
- **Those numbers come from two invented projects.** I kept them out of the tuning, but the notes and prompts were
  generated, so they're good for catching me breaking something and don't say much about your project. `uv run python
  evals/run.py` prints them, and [the design notes](docs/DESIGN.md#measured-results) explain them.
- **If you clone a repo, somebody else wrote its memory** and your agent is going to see it. Read it like any other file
  that tells an agent what to do.
- **It refuses to save things that look like passwords or keys, but only the shapes it knows.** Look through
  `.meno/memory` before you push it.

## All the commands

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

You can put `meno list --flagged` in your CI, and it fails the job when code has moved out from under a decision.

## Questions you probably have

<details>
<summary><b>My agent already has a memory. Why would I want this?</b></summary>

<br>

Keep using it for your own preferences. It stays in one tool on one machine though, and nothing checks it against the code.
MENO is for what the project decided and why, so everybody who clones the repo gets it and it goes through review like code
does.

</details>

<details>
<summary><b>Why not just put it all in <code>AGENTS.md</code>?</b></summary>

<br>

`AGENTS.md` is the right place for rules. But the whole thing gets read every session, and nobody notices which line went
stale.

</details>

<details>
<summary><b>Where's the vector search?</b></summary>

<br>

I tried it. One model could find 98% of the notes, but it couldn't tell when there was nothing to find, so it'd fill the
chat with something unrelated. Knowing when to say nothing matters more here. The numbers are in
[the design notes](docs/DESIGN.md#measured-results), with why there's no database and no decay over time.

</details>

## Help me break it

I'd most like to see a run with real Codex, Copilot or Cursor, because I haven't watched those myself.
[CONTRIBUTING.md](CONTRIBUTING.md) is short, and what changed is in [the changelog](CHANGELOG.md).

If you want to know how this was really built, here are some actual commit messages from this repo, in order:

```text
Database setup
Massive push with insane changes across 4 days
CLi working push
mcp server integration
self contained cli tool
Do you think this will work? - Yes boss
Massive documentation commit
Logo addition
Logo addition
Logo addition
Logo addition
what a stupid thing to get stuck on :)
```

Made by [Aakash Kumar](https://github.com/aakash-kr-7). [MIT](LICENSE), so do what you want with it.
