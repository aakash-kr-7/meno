# Contributing

## Where help is worth most

Codex, VS Code Copilot and Cursor are set up from their documentation and have not been watched working from start to
finish. If you use one, run `meno setup`, make a decision in one session, ask about it in another, and open an issue with
what happened and the output of `meno doctor`. "It worked" is a useful report.

After that: prompts where search found the wrong thing, or stayed quiet when it should not have. Paste the prompt and the
output of `meno recall`.

## Running it

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run meno demo
```

Tests only touch temporary folders and need no network. The ones that compare the browser ranking with the Python need
Node, and are skipped without it.

## Before you change something

Read [docs/DESIGN.md](docs/DESIGN.md) first if it concerns how memories are stored, ranked or flagged. It lists what was
tried and rejected, so you can argue with the reason instead of finding it again.

**Search.** Run `uv run python evals/run.py` before and after. Tune on the "shop" project only. The other two are held
out, and stop meaning anything once someone tunes on them. If the numbers move, update them in `docs/DESIGN.md`, the
README and `site/index.html`. `src/meno/web/rank.js` is the same algorithm for the browser, and the tests fail until it
agrees.

**Hooks.** They run on every prompt, so importing `mcp` there would be felt. They must never fail loudly either: an error
goes to `.meno/local/hook-errors.log`, where `meno doctor` finds it.

**Dependencies.** `mcp` is the only one at run time. Another needs a reason in the design notes.

**Pictures.** The moving picture on top of the README, the terminal recording, logos and playground copies are made by scripts:

```sh
uv run python scripts/record_demo.py
uv run --with fonttools --with brotli --with pillow --with scikit-image python scripts/draw_hero.py
uv run python scripts/build_site.py
uv run --with pillow --with numpy --with scipy python scripts/make_logo.py
```

## Releasing

Change `__version__` in `src/meno/__init__.py`, add the version to `CHANGELOG.md`, and push a tag such as `v0.4.0`.
`.github/workflows/release.yml` checks that the tag and the version agree, tests, builds and publishes. After the first one, change the install section of the README: it says MENO is not on PyPI.
