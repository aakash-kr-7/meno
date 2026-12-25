# Notes for the second pass

Delete this file when it is done.

## State

- Version 0.3.0. Nothing is pushed or published. The install command in the README works only once this branch is on the
  default branch of the GitHub repository. Until then: `uv tool install <path to this folder>`.
- `meno-memory` was free on PyPI on 2026-12-25, and is the package name in `pyproject.toml`. The command is `meno`, which the
  unrelated `meno` package may also install. `meno doctor` detects that.

## Seen working with the real tool

Claude Code 2.1.332 on Windows 11: setup, recall and storing without being asked, a flag raised by an edit, and a decision
replaced in the same turn. The MCP Inspector recalled what Claude Code stored. Codex listed the server from the project
config that setup wrote.

## Not seen working

- Codex hooks, VS Code Copilot and Cursor. They follow the vendors' documentation and are tested against sample input only.
- macOS. The suite has run on Windows and on Linux in a container.
- The symlink test skips on Windows accounts that may not create symlinks.

## Material for the README and a demo

- `evals/run.py` prints the numbers in `docs/DESIGN.md`. They are synthetic. Say so wherever they are quoted.
- The strongest story is real: decide on SQLite in one session, ask "would JSON be simpler?" in another and get the reason,
  move to Postgres and watch the old decision be flagged and replaced.
- `Hit.matched`, `Hit.score` and `Hit.via` hold what a view of "why did this rank here" needs.
- The old brief suggests watching relevance decay with time. There is no decay, on purpose. See `docs/DESIGN.md`.

## Loose ends

- No CI, changelog or contributor guide. `.github/ISSUE_TEMPLATE` still has the old header comments.
- `assets/` is untouched.
- Hook latency is mostly Python starting. The first hook after a large checkout can be much slower on Windows: once 3.6 s
  with 500 memories, and the reviewer once saw 14 s with 1000. Claude Code drops a hook after 10 s.
