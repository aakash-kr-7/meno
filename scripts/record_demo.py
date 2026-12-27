"""Run `meno demo` and turn what it printed into the animated terminal in the README, wide and for phones.

    uv run python scripts/record_demo.py

GitHub strips scripts from a README but plays CSS inside an SVG image. The text is what the
command printed in this run. Only the pauses are invented, because the real thing takes two or three seconds.
"""

import html
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

ASSETS = Path(__file__).parents[1] / "assets"
THEMES = {
    "light": {"back": "#fafbfe", "edge": "#d5dbe8", "ink": "#151922", "1": "#151922", "2": "#525b6e", "36": "#0a56e0", "33": "#7d4a00"},
    "dark": {"back": "#0e121a", "edge": "#2c3444", "ink": "#dfe3ec", "1": "#ffffff", "2": "#a5aec0", "36": "#63adff", "33": "#f5c46a"},
}  # fmt: skip
SIZE, LEADING, PAD = 14, 21, 22
PHONE = 46  # characters in a line on a phone, where the wide one would be too small to read
CHAR = 8.43  # width of one character at this size; textLength holds every font to it


def record() -> list[tuple[str, str]]:
    """Lines of the demo, each with its colour code."""
    env = {**os.environ, "FORCE_COLOR": "1", "NO_COLOR": ""}
    done = subprocess.run([sys.executable, "-m", "meno", "demo"], capture_output=True, encoding="utf-8", env=env)
    if done.returncode:
        sys.exit(done.stderr)
    out, code = [], ""
    for raw in done.stdout.rstrip().split("\n"):
        if start := re.match(r"\x1b\[(\d+)m", raw):
            code = start[1]
        out.append((re.sub(r"\x1b\[\d+m", "", raw), code))
        if raw.endswith("\x1b[0m") or not code:
            code = ""
    return out


def wrapped(lines: list[tuple[str, str]], room: int) -> list[tuple[str, str]]:
    """Long lines broken to fit, with what runs over pushed in a little further."""
    out = []
    for text, code in lines:
        indent = " " * (len(text) - len(text.lstrip()))
        parts = textwrap.wrap(text, room, subsequent_indent=indent + "  ", break_on_hyphens=False)
        out += [(part, code) for part in parts or [""]]
    return out


def pauses(lines: list[tuple[str, str]]) -> list[float]:
    """When each line lights up: a beat before a scene, a shorter one before a reply.

    Lines are faint until then and never missing, for whoever looks at the wrong moment.
    """
    now, before, out = 0.2, "", []
    for text, code in lines:
        if code == "1":
            now += 0.55
        elif code == "36":
            now += 0.35
        elif before == "36":
            now += 0.4
        elif text:
            now += 0.08
        out.append(now)
        before = code
    return out


def draw(lines: list[tuple[str, str]], theme: dict[str, str]) -> str:
    lines = [("$ meno demo", "36"), ("", ""), *lines]
    width = round(max(len(t) for t, _ in lines) * CHAR + 2 * PAD)
    height = len(lines) * LEADING + 2 * PAD - 6
    rows = []
    for i, ((text, code), at) in enumerate(zip(lines, pauses(lines), strict=True)):
        if not text:
            continue
        indent = len(text) - len(text.lstrip())
        said = html.escape(text.strip())
        x, y = PAD + indent * CHAR, PAD + 12 + i * LEADING
        rows.append(
            f'<text class="c{code}" x="{x:.1f}" y="{y}" textLength="{len(text.strip()) * CHAR:.1f}" '
            f'style="animation-delay:{at:.2f}s">{said}</text>'
        )
    colours = "".join(f".c{k}{{fill:{v}}}" for k, v in theme.items() if k.isdigit())
    said = "A terminal running meno demo. The README describes the six steps in text."
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="{said}">
<style>
text{{font:{SIZE}px ui-monospace,"Cascadia Mono",Consolas,Menlo,"DejaVu Sans Mono",monospace;fill:{theme["ink"]};white-space:pre;animation:show .01s both}}
{colours}.c1{{font-weight:700}}
@keyframes show{{from{{opacity:.22}}to{{opacity:1}}}}
@media (prefers-reduced-motion:reduce){{text{{animation:none}}}}
</style>
<rect x=".5" y=".5" width="{width - 1}" height="{height - 1}" rx="10" fill="{theme["back"]}" stroke="{theme["edge"]}"/>
{chr(10).join(rows)}
</svg>
"""


if __name__ == "__main__":
    lines = record()
    for name, theme in THEMES.items():
        for suffix, said in (("", lines), ("-phone", wrapped(lines, PHONE))):
            (ASSETS / f"demo-{name}{suffix}.svg").write_text(draw(said, theme), "utf-8", newline="\n")
            print(f"assets/demo-{name}{suffix}.svg")
