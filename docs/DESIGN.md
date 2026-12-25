# MENO design

Status: approved for build on 2026-12-25. Sections marked *measured* were filled in from runs, not estimates.

## The problem

Coding agents now remember things on their own. Claude Code has auto memory, Codex has local memories, and
claude-mem, Basic Memory, Beads and mem0 add more. Two gaps remain:

1. **Native memory stays in one tool, on one machine.** Claude Code's notes are not read by Codex, and the reverse.
2. **Nobody checks whether a memory is still true.** The usual answers are time decay, or adding only. mem0's April
   2026 algorithm is explicitly add-only: "Memories accumulate; nothing is overwritten." Graphiti does track
   validity, but it needs a graph database and an LLM, and it learns that a fact ended only when someone says so.

An agent that recalls "we use Postgres" three weeks after the move to SQLite is worse off than one that recalls
nothing, because it acts with confidence.

## The heart: a memory is a claim with evidence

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

- **When written.** If a new memory looks like it covers the same subject as a current one, MENO does not save it.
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
- **Clean merges.** `replaces` is written in the *new* file, so replacing never edits the old one. If two branches
  replace the same decision differently, git merges cleanly and MENO reports the pair as contested.

The project is the nearest `.meno` folder, otherwise the git root. No IDs for tenant or user are asked of the model.

## Overruling the brief: no SQLite

The brief suspected SQLite with hybrid keyword and vector search. This design keeps the single package and the
no-daemon part, and drops the database. A project has tens to hundreds of memories, so reading the files on each
call is cheap. An index would be one more thing that could be stale, locked, corrupt or need a rebuild, in a tool
whose whole point is not being stale. See "Measured results" for whether vectors earned a place.

## Retrieval

BM25 over title, cues, body and evidence paths, with stemming and identifier splitting (`parseHTTPUrl` matches
"parse url"). The writer is a language model, so MENO asks it for **cues**: the phrases someone would use when they
need this memory. That moves the semantic work to write time, where a strong model already has the full context.

A relevance floor means weak matches return nothing. Every result states which words matched and where.

## Reaching the agent without being asked

| Tool | Session start | Each prompt | After reading or editing a file | Otherwise |
| --- | --- | --- | --- | --- |
| Claude Code | hook | hook | hook | MCP |
| Codex | hook | hook | hook, edits only | MCP. Hooks must be trusted once in `/hooks` |
| VS Code Copilot | reads Claude's hook file, see below | see below | see below | MCP |
| Cursor | no | no | no | MCP plus an always-applied rule asking the agent to call `meno_recall` |

Cursor has a `sessionStart` hook that accepts context, but its forum has several staff-confirmed reports that the
context does not reach the model, and its prompt hook cannot add context at all. MENO does not claim it works.

A memory is injected once per session, and again after compaction. With nothing relevant, hooks print nothing.

## Trust boundary

- Memory in a cloned repository is written by strangers, like `AGENTS.md`. Injected text is labelled as project
  notes to weigh, not instructions to obey. This is a label, not a defence.
- Writes that look like they contain a credential are refused, and so is evidence from git-ignored files.
- Evidence paths cannot leave the project, including through symlinks.
- Nothing listens on a port. Nothing is sent anywhere.

## Alternatives rejected

| Alternative | Why not |
| --- | --- |
| Repair the existing stack (Postgres, Redis, FastAPI, PyTorch) | Every item on the known-broken list comes from having it |
| SQLite as truth | Not reviewable, not mergeable, wrong on branches |
| SQLite as cache over files | A second copy to invalidate, for no gain at this size |
| Record every session and summarise it (claude-mem) | Captures more, but noise is the enemy here, and it costs a second model |
| LLM extraction inside MENO | Needs an API key. The caller is already a better model with more context |
| Git commit distance as the staleness signal | Misses uncommitted edits and breaks on squash and shallow clones |
| Hash the whole file | Flags on any edit, so people learn to ignore it. Kept only as a fallback when no lines are given |
| Let the model declare staleness | It only knows about edits it saw |

## What this gives up

- Capture depends on the agent choosing to call `meno_remember`. MENO prompts for it and cannot force it.
- A claim can become false with its quoted lines untouched. MENO detects changed evidence, not falsehood.
- Uncommitted memories do not appear in other worktrees or on other machines.
