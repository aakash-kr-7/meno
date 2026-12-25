"""Copy what the playground shares with the package into site/.

    uv run python scripts/build_site.py

The playground ranks with the same rank.js as `meno view`, and with the settings of search.py.
tests/test_web.py fails when these copies are out of date.
"""

from pathlib import Path

from meno import view

SITE = Path(__file__).parents[1] / "site"


def build() -> dict[str, str]:
    made = "Made by scripts/build_site.py. Edit src/meno/web instead."
    engine = f"// {made}\n{view.asset('rank.js')}\n{view.asset('ruler.js')}\n"
    return {
        "engine.js": engine + f"const MENO_SETTINGS = {view.script_json(view.settings())};\n",
        "base.css": f"/* {made} */\n{view.asset('base.css')}",
    }


if __name__ == "__main__":
    for name, text in build().items():
        (SITE / name).write_text(text, "utf-8", newline="\n")
        print(f"site/{name}")
