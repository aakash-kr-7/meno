# MENO design

Why MENO is built the way it is, and what was tried and dropped. Written before the 0.3 rebuild and corrected against what
running it showed. "What the first build got wrong" near the end is the shortest way to see how it got here.

## The problem

Coding agents now remember things on their own. Claude Code has auto memory, Codex has local memories, and
claude-mem, Basic Memory, Beads and mem0 add more. Two gaps remain:

1. **Native memory stays in one tool, on one machine.** Claude Code's notes are not read by Codex, and the reverse.
2. **Nobody checks whether a memory is still true.** The usual answers are time decay, or adding only. mem0's April
   2026 algorithm is explicitly add-only: "Memories accumulate; nothing is overwritten." Graphiti does track
   validity, but it needs a graph database and an LLM, and it learns that a fact ended only when someone says so.

An agent that recalls "we use Postgres" three weeks after the move to SQLite is worse off than one that recalls
nothing, because it acts with confidence.

## A memory is a claim with evidence

A MENO memory can point at the lines of code it is about. MENO copies those lines into the memory. From then on
the question "is this still true?" has a cheap, mechanical first answer: **are those lines still there?**

Status is computed at the moment of reading. It is never stored, so it cannot itself go stale.

| Status | Meaning | What the agent sees |
| --- | --- | --- |
| current | Evidence matches, nothing replaced it | The memory |
| unanchored | No evidence was given | The memory, with its age, marked as not checkable |
| changed | The quoted lines are gone, or the file is gone | The memory, plus "check before relying on this" |
| contested | Two current memories both replaced the same one | Both, marked as disagreeing |
| replaced | A newer memory names it in `replaces` | Never returned. A match on it returns the replacement |
| retired | Withdrawn with a reason | Never returned, unless history is asked for |

"Changed" does not mean "false". MENO cannot judge that; the agent can. The flag asks for a check, and three verbs
settle it: `confirm`, `remember(replaces=…)` and `retire`.

### Three moments where wrong memory is stopped

- **When written.** If a new memory looks like it covers the same subject as a current one, or quotes some of the same
  lines, MENO does not save it.
  It returns the older memory and asks: does this replace it, or is it separate? The agent must say which.
- **When code changes.** After an agent edits a file, a hook checks the memories anchored there. If the edit removed
  the lines a memory rests on, the agent hears about it in that turn, while it still knows why it made the edit.
- **When read.** Status is recomputed against the working tree, which also covers edits made outside any agent.

### Why not half-life decay

The old MENO gave decisions a 180-day half-life and bug reports 30. Age is a poor proxy for truth: a two-year-old
decision may govern every file, and yesterday's may already be reversed. Age is displayed and never scored.

## Memories are files in the repository

    .meno/
      memory/use-sqlite-not-postgres-k3f9a2.md   # the truth. Commit it to share it.
      local/                                     # git-ignored: backups, per-session state

Each file is TOML front matter plus Markdown. This gives, for free:

- **Sharing** through git, with review in the pull request.
- **Editing** by hand, in any editor.
- **Branch correctness.** Check out an old branch and you get the decisions that held there. Revert the commit that
  replaced a decision and the old one is current again. A central database gets both of these wrong.
- **Clean merges of decisions.** `replaces` is written in the *new* file, so replacing never edits the old one. If two branches
  replace the same decision differently, git merges cleanly and MENO reports the pair as contested.

The project is the nearest `.meno` folder, otherwise the git root. A repository nested in the project shares its memory.
No IDs for tenant or user are asked of the model.

`confirm` and `retire` do edit a file in place, so two branches that confirm the same memory can conflict. While a file is
unreadable, what it replaced stays replaced, and every answer says that a file could not be read.

## Why there is no database

The plan was SQLite with hybrid keyword and vector search. The single package without a daemon survived; the database
did not. A project has tens to hundreds of memories, so reading the files on each
call is cheap. An index would be one more thing that could be stale, locked, corrupt or need a rebuild, in a tool
whose whole point is not being stale. See "Measured results" for whether vectors earned a place.

## Retrieval

BM25 over title, cues, body and evidence paths, with stemming and identifier splitting (`parseHTTPUrl` matches
"parse url"). The writer is a language model, so MENO asks it for **cues**: the phrases someone would use when they
need this memory. That moves the semantic work to write time, where a strong model already has the full context.

A relevance floor means weak matches return nothing. Every result states which words matched and where.

There are two floors. To interrupt an agent that did not ask, a match has to be strong. An agent that calls
`meno_recall` gets weaker matches too, by title only and labelled as weak, because it can judge them.

```mermaid
flowchart LR
    Q[A prompt or a question] --> W[Split into words, stem]
    W --> S[Score every memory,<br>replaced ones too]
    S --> F{Above the floor?}
    F -- no --> N[Say nothing]
    F -- yes --> H[Swap each replaced memory<br>for what replaced it]
    H --> E[Look for its lines<br>in the working tree]
    E -- still there --> A[Return it]
    E -- gone --> C[Return it with<br>CHECK FIRST]
```

### Showing the ranking

`meno view` and the playground rank in the browser, because typing a question and watching the scores move explains the
floors better than a paragraph does. That needs the algorithm twice. `web/rank.js` is a copy of `search.py` and of the
evidence check, and gets its word lists and weights from the Python, so there is nothing to keep in step by hand but the
arithmetic. A test runs both on every evaluation prompt and compares ids, order and scores.

The alternative was a small local server that calls the Python. It would have been one algorithm, and also a port, a
process to stop, and the end of "nothing listens". The view is a file instead. What it says about the code is true for the
moment it was made, and the page says so.

Memories in a cloned repository are a stranger's text, so the page writes them as text and never as HTML, and its content
policy refuses every script but its own.

## Reaching the agent without being asked

| Tool | Session start | Each prompt | After reading or editing a file | End of turn | Otherwise |
| --- | --- | --- | --- | --- | --- |
| Claude Code | hook | hook | hook | hook | MCP |
| Codex | hook | hook | hook, edits only | hook | MCP. Hooks must be trusted once in `/hooks` |
| VS Code Copilot | hook | its output is ignored | hook | hook | MCP |
| Cursor | no | no | no | no | MCP plus an always-applied rule |

The end-of-turn hook is about writing. When a prompt sounds like it settles something ("let's use", "not X", "from now
on"), the agent gets one line about it. If the turn ends and nothing was saved, it is asked once, then left alone.

Cursor has a `sessionStart` hook that accepts context, but its forum has several staff-confirmed reports that the
context does not reach the model, and its prompt hook cannot add context at all. MENO does not claim it works.

A memory is injected once per session, and again after compaction. With nothing relevant to a prompt, nothing is
injected. The session index is the exception: it lists up to 20 titles whatever the task turns out to be.

## Trust boundary

- Memory in a cloned repository is written by strangers, like `AGENTS.md`. Injected text is labelled as project
  notes to weigh, not instructions to obey. This is a label, not a defence.
- Writes that look like they contain a credential are refused, and so is evidence from git-ignored files. This matches
  known shapes. It will miss some, so review `.meno/memory` before you push it.
- Evidence paths cannot leave the project, including through symlinks.
- Nothing listens on a port. Nothing is sent anywhere.

## Alternatives rejected

| Alternative | Why not |
| --- | --- |
| Repair the existing stack (Postgres, Redis, FastAPI, PyTorch) | Most of what was broken in 0.2 came from having it |
| SQLite as truth | Not reviewable, not mergeable, wrong on branches |
| SQLite as cache over files | A second copy to invalidate, for no gain at this size |
| Record every session and summarise it (claude-mem) | Captures more, but noise is the enemy here, and it costs a second model |
| LLM extraction inside MENO | Needs an API key. The caller is already a better model with more context |
| Git commit distance as the staleness signal | Misses uncommitted edits and breaks on squash and shallow clones |
| Hash the whole file | Flags on any edit, so people learn to ignore it. Kept only as a fallback when no lines are given |
| Put it all in `AGENTS.md` | Good for rules. It is read whole every session, holds no reasons, and nobody notices which line went stale |
| Let the model declare staleness | It only knows about edits it saw |

## What this gives up

- Capture depends on the agent choosing to call `meno_remember`. MENO prompts for it and cannot force it.
- A claim can become false with its quoted lines untouched. MENO detects changed evidence, not falsehood.
- Quoted lines that are commented out in place still count as present.
- Two branches that each add a contradicting memory, with neither replacing anything, merge without a warning.
- Search is tuned on English. Other languages are split into words and compared, with no tuning and no evaluation.
- Uncommitted memories do not appear in other worktrees or on other machines.

## Measured results

Reproduce with `uv run python evals/run.py`. The corpus is 60 generated memories in three invented
projects. The 114 prompts were generated separately, without sight of the cues. Floors were tuned on "shop" (38 prompts); the
other two projects (76 prompts, 32 of them irrelevant) were held out.

| Held out | Direct | Paraphrase | Task | All | Irrelevant prompt returns nothing |
| --- | --- | --- | --- | --- | --- |
| Unasked, top 3 | 100% | 56% | 58% | 73% | 84% |
| Asked, top 5 | 100% | 56% | 83% | 80% | 69% |
| Asked, memories without cues | 100% | 25% | 58% | 61% | 72% |

Cues more than double what is found for rephrased questions. A new memory that silently reverses an old one is caught 75%
of the time (12 cases), at the price of a needless question for 8% of unrelated ones (12 cases).

Two harder cases for staying quiet, unasked: 94% when a whole source file is pasted as the prompt, and 99% for irrelevant
prompts in projects of three memories.

This is synthetic data: small, generated, and not collected from real projects. It is good for comparing settings and catching regressions. It is
not evidence of how MENO does on your project.

**Vectors.** Measured before the review fixes below, which moved the first row to 73% and 84%. On the same data, each at the lowest floor that keeps at least 93% of irrelevant "shop" prompts quiet:

| Approach | Found, held out | Quiet, held out |
| --- | --- | --- |
| Words and cues | 73% | 88% |
| `potion-retrieval-32M` alone | 64% | 94% |
| `bge-small-en-v1.5` alone | 48% | 100% |
| Words and cues plus `bge-small-en-v1.5` | 73% | 91% |

With no floor `bge-small` finds 98%, so its weakness is not finding things but knowing when to stay quiet, which is what
this product needs. It would also add a model download and a runtime. The comparison was a one-off script and is not in
the repository.

**What it puts in the context.** Measured in characters with `uv run python evals/context.py`. "Every note" is each current
memory printed in full, which is what reading the whole pile would cost. "Per prompt" is everything the prompt hook adds:
the notes, the text around them and the reminder to save.

| Project | Notes | Every note | At session start | Per prompt, on average | Prompts that got nothing |
| --- | --- | --- | --- | --- | --- |
| shop | 17 | 6,601 | 1,469 | 312 | 20 of 38 |
| mobile | 17 | 6,242 | 1,436 | 400 | 18 of 38 |
| infra | 17 | 6,082 | 1,468 | 373 | 18 of 38 |
| all three together | 51 | 18,925 | 1,737 | 366 | 55 of 114 |

The tools and server instructions add about 4,700 characters whatever the size of the project, so with 17 notes MENO costs
about as much as reading all of them. The start stops growing at 20 titles and the pile does not. Each prompt is counted
as if it opened a session, although a memory is sent once per session, so the averages are upper bounds.

**Speed.** On the Windows 11 machine it was built on, a hook takes about 0.15 s with 20 memories and 0.2 to 0.4 s with
500, most of it starting Python. That is why there is no index and no daemon.

## What the first build got wrong

Watching a real Claude Code session changed the design:

- **It saved nothing.** Told "let's keep the todos in SQLite, because…", Claude did the work and stored no memory.
  Server instructions were not enough. The nudge on the prompt and the end-of-turn question exist because of this.
- **It called the tool blind.** Claude Code hides MCP tools behind a search step, so the first call had no arguments.
  `meno_recall` and `meno_remember` now ask to be loaded up front.
- **It quoted a whole file as evidence**, which any edit would flag. Quotes are now limited to 12 lines.
- **It lost a reversal.** "Let's return errors as plain text, the mobile app is gone" was shown the old decision, obeyed the
  user and left the old decision standing. Injected memory now says what to do if the message changes it.

These were single sessions, not a measured rate. An agent can still ignore all of it.

A review that set out to break it then reproduced 15 faults. All are fixed, each with a test. The ones that say most
about the design:

- A merge conflict in a replacement's file brought the replaced decision back as current.
- "Still matches" was shown for a line that had changed, because the same text stood elsewhere in the file. Evidence must
  now be unique in its file.
- `confirm` skipped the credential check that `remember` had. Every write now goes through one function.
- Two agents writing at once both passed the same-subject check. Writes now take a lock.
- Setup removed users' own hooks that merely mentioned `meno hook`.

## What has been watched, and what has not

Watched with the real tool: Claude Code 2.1.332 on Windows 11. Setup, saving and recalling without being told to, a flag
raised by an edit, a decision replaced in the same turn, and a decision saved in one session answering a question in
another. The MCP Inspector recalled what Claude Code stored, and Codex listed the server from the config that setup wrote.

Not watched: Codex hooks, VS Code Copilot and Cursor. They follow the vendors' documentation and are tested against sample
input only.

The first hook after a large checkout can be much slower on Windows than the times above: 3.6 s once with 500 memories, and
14 s once with 1000. Claude Code drops a hook after 10 s.
