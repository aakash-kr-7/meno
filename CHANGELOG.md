# Changelog

Dates are when the version was finished. Nothing has been published to a package index yet.

## 0.4.0, 2026-12-25

### Added

- `meno demo` plays the whole loop with two real server processes in a throwaway folder, and exits with 1 if any reply is
  not what it should be.
- `meno view` writes one local page with every memory, its state, its history, and the words and floors behind its rank.
- A playground in `site/` that ranks in the browser. A test compares it with the Python on every evaluation prompt.
- CI on Linux, Windows and macOS.

### Fixed

- A new memory that quotes the same lines as a current one is held back even when the two share no words. "Use Postgres"
  used to be saved next to "Use SQLite for storage" without a question.
- `meno` without a command printed a usage error. It now prints the help and where to start.
- `meno setup` told people to commit the memory folder in projects that are not in git. It now says the memories stay on
  this machine.
- `meno setup` said nothing when the `meno` command was not on PATH, which leaves every agent unable to start it.
- `meno recall` with no result now says how many memories there are and how to list them.
- An unknown command listed the internal `hook` command among the choices.
- The install line in the README used `&&`, which Windows PowerShell 5.1 rejects.
- `meno setup claude` works as well as `meno setup --for claude`, in any capitals, and setup no longer fails when it finds
  no agent.
- `meno list` said there were no memories when all of them were replaced or retired.
- Counts read "1 memories".

## 0.3.0, 2026-12-25

A rebuild. Postgres, Redis, the web API and the embedding model are gone, along with the SDK and the data formats that
went with them. There is no migration from 0.2.

- Memories are Markdown files in `.meno/memory`, with the lines of code they rest on.
- State is worked out on every read: current, check first, contested, replaced or retired.
- A new memory on the same subject as an old one is not saved until the two are related.
- `meno setup` connects Claude Code, Codex, VS Code Copilot and Cursor, and `meno uninstall` reverses it.
- Search has two floors and returns nothing when nothing is relevant. `evals/` measures it.
