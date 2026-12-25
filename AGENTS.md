MENO is a Python package in `src/meno`. Read `docs/DESIGN.md` before changing how memories are stored, ranked or flagged.

- `uv run pytest` and `uv run ruff check .` must pass. Tests use temporary folders and must stay that way.
- After changing `src/meno/search.py`, run `uv run python evals/run.py`. Tune on the "shop" project only; the other two
  are held out. If the numbers move, update `docs/DESIGN.md`, `README.md` and `site/index.html`.
- `src/meno/web/rank.js` is `search.py` for the browser. Change both, then run `uv run python scripts/build_site.py`.
- Hooks run on every prompt. Keep `mcp` out of their import path, and never let one fail loudly.
- Status is computed when a memory is read. Do not store it.
- The only runtime dependency is `mcp`. Adding another needs a reason in `docs/DESIGN.md`.
