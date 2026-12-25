# MENO

Project memory for coding agents that notices when it has gone stale.

MENO keeps a project's decisions as Markdown files in the repository, where Claude Code, Codex, VS Code Copilot and Cursor
can all reach them. Each one can quote the few lines of code it rests on. When those lines disappear, the memory is marked
CHECK FIRST. No database, API key or background service.

```sh
uv tool install meno-memory
meno demo
```

Then run `meno setup` in a project folder.

The [README](https://github.com/aakash-kr-7/meno#readme) shows it working, says which agents it has been tried with, and
lists the limits.
