"""Draw the moving picture at the top of the README, wide and for phones.

    uv run --with fonttools --with brotli --with pillow --with scikit-image python scripts/draw_hero.py

GitHub shows an SVG as a picture: CSS inside it runs, scripts and web fonts don't. So every word is drawn as outlines
from the fonts in site/fonts, and looks the same everywhere. The code and both notes are the ones `meno demo` uses.

Whoever asked for less motion gets one still frame, and `--at SECONDS` writes any other frame to look at.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image
from skimage.measure import approximate_polygon, find_contours

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "src"))
from meno.demo import AFTER, BEFORE, POSTGRES, SQLITE  # noqa: E402

VIOLET, INK, SHEET, QUIET = "#4a1fe0", "#170b45", "#ffffff", "#8d84b5"
YELLOW, MINT, ALARM = "#ffd84a", "#7df0c4", "#ff4a26"
LOOP, STILL = 16.0, 10.0  # seconds; the still is the note hanging loose
OUT = "cubic-bezier(.2,.9,.3,1)"


class Type:
    """One font at one weight. Glyphs are defined once and reused."""

    def __init__(self, key: str, file: str, weight: int | None = None):
        font = TTFont(ROOT / "site" / "fonts" / file)
        if weight:
            font = instantiateVariableFont(font, {"wght": weight})
        self.key, self.set, self.map = key, font.getGlyphSet(), font.getBestCmap()
        self.em = font["head"].unitsPerEm
        self.used: dict[str, str] = {}

    def width(self, text: str, size: float) -> float:
        return sum(self.set[self.map[ord(c)]].width for c in text) * size / self.em

    def write(self, text: str, x: float, y: float, size: float, fill: str) -> str:
        out, at = [], 0
        for c in text:
            name = self.map[ord(c)]
            glyph = f"{self.key}{ord(c):x}"
            if glyph not in self.used:
                pen = SVGPathPen(self.set, ntos=lambda v: f"{v:.0f}")
                self.set[name].draw(pen)
                self.used[glyph] = pen.getCommands()
            if self.used[glyph]:
                out.append(f'<use href="#{glyph}" x="{at:.0f}"/>')
            at += self.set[name].width
        k = size / self.em
        return f'<g fill="{fill}" transform="translate({x:.1f} {y:.1f}) scale({k:.5f} {-k:.5f})">{"".join(out)}</g>'

    def wrap(self, text: str, size: float, room: float) -> list[str]:
        lines = [""]
        for word in text.split():
            longer = f"{lines[-1]} {word}".strip()
            if self.width(longer, size) > room and lines[-1]:
                lines.append(word)
            else:
                lines[-1] = longer
        return lines


class Film:
    """Things that move. Each is written as CSS keyframes, or as it stands at one moment."""

    def __init__(self, at: float | None):
        self.at, self.css, self.n = at, [], 0

    def move(self, body: str, *, seen=None, pose=None, ease: str = "ease-in-out") -> str:
        """`seen` is [(second, opacity)]. `pose` is [(second, x, y, degrees, scale-x, scale-y)]."""
        self.n += 1
        moment = STILL if self.at is None else self.at
        style, frames = [], {}
        if seen:
            style.append(f"opacity:{between(seen, moment)[0]:.3g}")
            for t, v in seen:
                frames.setdefault(t, []).append(f"opacity:{v:g}")
        if pose:
            style.append(f"transform:{posed(between(pose, moment))}")
            for t, *v in pose:
                frames.setdefault(t, []).append(f"transform:{posed(v)}")
        if self.at is None:
            steps = "".join(f"{t / LOOP:.2%}{{{';'.join(v)}}}" for t, v in sorted(frames.items()))
            plays = f"animation:k{self.n} {LOOP:g}s {ease} infinite"
            self.css.append(f"@keyframes k{self.n}{{{steps}}}#m{self.n}{{{plays}}}")
        attributes = still(style)
        return f'<g id="m{self.n}" {attributes}>{body}</g>'


def still(style: list[str]) -> str:
    """The resting state as plain attributes, which every renderer understands."""
    out = []
    for s in style:
        name, value = s.split(":", 1)
        value = re.sub(r"px|deg", "", value).replace(",", " ")
        out.append(f'{name}="{value}"')
    return " ".join(out)


def posed(v: list[float]) -> str:
    x, y, turn, sx, sy = v
    return f"translate({x:.4g}px,{y:.4g}px) rotate({turn:.4g}deg) scale({sx:.4g},{sy:.4g})"


def between(track: list[tuple], t: float) -> list[float]:
    before = max((k for k in track if k[0] <= t), default=track[0], key=lambda k: k[0])
    after = min((k for k in track if k[0] > t), default=track[-1], key=lambda k: k[0])
    if after[0] <= before[0]:
        return list(before[1:])
    part = (t - before[0]) / (after[0] - before[0])
    part = part * part * (3 - 2 * part)
    return [a + (b - a) * part for a, b in zip(before[1:], after[1:], strict=True)]


def shown(start: float, end: float, fade: float = 0.25) -> list[tuple]:
    """Opacity for something on screen from `start` to `end`. A start of 0 wraps round the loop."""
    track = [(0, 1), (start + 0.001, 1)] if start <= 0 else [(0, 0), (start, 0), (start + fade, 1)]
    track += [(end, 1), (end + fade, 0)]
    if start <= 0:
        return [*track, (LOOP - fade, 0), (LOOP, 1)]
    return [k for k in track if k[0] < LOOP] + [(LOOP, 0)]


def mark(x: float, y: float, height: float) -> str:
    """The M of the logo in one colour, traced from the picture. The bracket in it stays a hole."""
    rgba = np.asarray(Image.open(ROOT / "assets" / "logo-dark.png").convert("RGBA")).astype(float)[:, :352]
    solid = (rgba[..., 3] / 255) * (rgba[..., :3].min(axis=2) < 170)
    paths = []
    for c in find_contours(np.pad(solid, 1), 0.5):
        if len(c) < 40:
            continue
        points = approximate_polygon(c, 0.5)[:-1] - 1
        paths.append("M" + "L".join(f"{px:.1f} {py:.1f}" for py, px in points) + "Z")
    place = f"translate({x} {y}) scale({height / 208:.4f})"
    return f'<path fill="#fff" fill-rule="evenodd" transform="{place}" d="{"".join(paths)}"/>'


def sheet(f: Film, mono: Type, x: float, y: float, w: float, size: float, lead: float, band_to: float) -> str:
    """The source file, before and after, with the quoted lines marked in the colour of their note."""
    top, gutter = y + 34, x + 20 + size * 1.5
    row = lambda n: top + (n - 1) * lead  # noqa: E731
    h = 8 * lead + 42
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h:.0f}" rx="6" fill="{SHEET}"/>']

    def band(first: int, last: int, colour: str, start: float, end: float) -> str:
        dims = f'width="{band_to - gutter + 10:.0f}" height="{(last - first + 1) * lead:.1f}"'
        box = f'<rect y="{-lead * 0.72:.1f}" {dims} fill="{colour}"/>'
        wipe = [(0, 0, 0, 0, 0, 1), (start, 0, 0, 0, 0, 1), (start + 0.4, 0, 0, 0, 1, 1), (LOOP, 0, 0, 0, 1, 1)]
        moving = f.move(box, seen=shown(start - 0.01, end, 0.01 if start < 2 else 0.2), pose=wipe, ease=OUT)
        return f'<g transform="translate({gutter - 10:.1f} {row(first):.1f})">{moving}</g>'

    name = "src/storage.py"
    out.append(mono.write(name, x + w - 20 - mono.width(name, size), row(1), size, QUIET))
    out += [band(5, 6, YELLOW, 0.7, 5.5), band(7, 7, MINT, 12.0, 15.4)]
    for n in range(1, 9):
        number = str(n)
        out.append(mono.write(number, gutter - 22 - mono.width(number, size), row(n), size, QUIET))
    for code, start, end in ((BEFORE, 0, 5.3), (AFTER, 5.7, 15.5)):
        for n, line in enumerate(code.rstrip().split("\n"), 1):
            if line:
                text = mono.write(line, gutter, row(n), size, INK)
                late = n * 0.07
                out.append(f.move(text, seen=shown(start and start + late, end + (late if end < 10 else 0))))
    return "".join(out)


def note(bold: Type, plain: Type, words: dict, colour: str, w: float, h: float, big: float, small: float) -> str:
    """A square of paper whose top left corner is 0,0: it is stuck there and turns around it."""
    fold = 34
    out = [
        f'<path d="M8 12H{w + 5}V{h - fold + 10}L{w - fold + 8} {h + 11}H8Z" fill="{INK}" opacity=".22"/>',
        f'<path d="M0 0H{w}V{h - fold}L{w - fold} {h}H0Z" fill="{colour}"/>',
        f'<path d="M{w} {h - fold}L{w - fold} {h}V{h - fold}Z" fill="{INK}" opacity=".28"/>',
    ]
    y = 24 + big * 0.78
    for line in bold.wrap(words["title"], big, w - 48):
        out.append(bold.write(line, 24, y, big, INK))
        y += big * 1.08
    y += small * 0.55
    for line in plain.wrap(words["body"], small, w - 48):
        out.append(plain.write(line, 24, y, small, INK))
        y += small * 1.32
    return "".join(out)


def draw(phone: bool, at: float | None) -> str:
    f = Film(at)
    heavy, bold, plain = (Type(k, "figtree.woff2", w) for k, w in (("h", 850), ("b", 800), ("p", 550)))
    mono = Type("m", "commit-mono.woff2")
    if phone:
        W, H, left = 640, 1064, 36
        head, size, lead = ["Sticky notes", "for coding agents.", "They peel off when", "the code changes."], 62, 66
        head_y, code = 190, dict(x=22, y=462, w=596, size=16, lead=25, band_to=600)
        spot, paper, tag = (292, 660), dict(w=306, h=236, big=36, small=20.5), (70, 208)
        caption_y, caption_size, room = 1002, 28, 570
    else:
        W, H, left = 1200, 716, 56
        head, size, lead = ["Sticky notes for coding agents.", "They peel off when the code changes."], 61, 70
        head_y, code = 176, dict(x=56, y=300, w=664, size=18.4, lead=32, band_to=716)
        spot, paper, tag = (708, 352), dict(w=372, h=258, big=44, small=23.5), (104, 238)
        caption_y, caption_size, room = 660, 27, 1090

    out = [f'<rect width="{W}" height="{H}" rx="14" fill="{VIOLET}"/>', mark(left, 44, 50)]
    out.append(heavy.write("MENO", left + 102, 44 + 39, 40, "#fff"))
    for i, line in enumerate(head):
        out.append(heavy.write(line, left - 3, head_y + i * lead, size, "#fff"))
    out.append(sheet(f, mono, **code))

    off = H - spot[1] + 120

    def drop(t: float, turn: float) -> list[tuple]:
        above = (0, -60, turn - 8, 1.25, 1.25)
        return [(0, *above), (t, *above), (t + 0.28, 0, 0, turn, 1, 1)]

    old = [*drop(1.0, 3), (6.6, 0, 0, 3, 1, 1)]
    old += [(t, 14, 8, turn, 1, 1) for t, turn in ((7.0, 21), (7.35, 10), (7.7, 17), (8.0, 14))]
    old += [(11.4, 14, 8, 14, 1, 1), (12.1, -30, off, 48, 1, 1), (LOOP, -30, off, 48, 1, 1)]
    tag_size = 27 if phone else 29
    said = "Check first"
    tw = bold.width(said, tag_size) + 40
    label = f'<rect width="{tw:.0f}" height="{tag_size * 1.75:.0f}" rx="4" fill="{ALARM}"/>' + bold.write(
        said, 20, tag_size * 1.22, tag_size, "#fff"
    )
    slap = [(0, 0, 0, -20, 1.6, 1.6), (8.2, 0, 0, -20, 1.6, 1.6), (8.42, 0, 0, -9, 1, 1), (LOOP, 0, 0, -9, 1, 1)]
    stuck = f.move(label, seen=[(0, 0), (8.2, 0), (8.3, 1), (LOOP, 1)], pose=slap, ease=OUT)
    first = note(bold, plain, SQLITE, YELLOW, **paper) + f'<g transform="translate({tag[0]} {tag[1]})">{stuck}</g>'
    second = note(bold, plain, POSTGRES, MINT, **paper)
    x, y = spot
    new = [*drop(12.3, -2), (LOOP, 0, 0, -2, 1, 1)]
    first = f.move(first, seen=[(0, 0), (1.0, 0), (1.12, 1), (LOOP, 1)], pose=old)
    out.append(f'<g transform="translate({x} {y})">{first}</g>')
    out.append(f'<g transform="translate({x} {y})">{f.move(second, seen=shown(12.3, 15.5, 0.12), pose=new)}</g>')

    captions = [
        ("An agent saves what you decided, and quotes the lines it rests on.", 0.4, 4.9),
        ("Later, somebody changes those lines.", 5.2, 7.7),
        ("The next agent still gets the note, marked check first.", 8.0, 11.2),
        ("The new decision takes its place.", 11.6, 15.5),
    ]
    for words, start, end in captions:
        lines = plain.wrap(words, caption_size, room)
        down = caption_size * 1.25
        body = "".join(plain.write(s, left, caption_y + i * down, caption_size, "#fff") for i, s in enumerate(lines))
        out.append(f.move(body, seen=shown(start, end, 0.2)))

    glyphs = "".join(f'<path id="{k}" d="{d}"/>' for t in (heavy, bold, plain, mono) for k, d in t.used.items() if d)
    css = f"<style>@media (prefers-reduced-motion:no-preference){{{''.join(f.css)}}}</style>" if at is None else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">{css}'
        f'<defs>{glyphs}<clipPath id="stage"><rect width="{W}" height="{H}" rx="14"/></clipPath></defs>'
        f'<g clip-path="url(#stage)">{"".join(out)}</g></svg>\n'
    )


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--at", type=float, help="write the picture as it stands at this second")
    args.add_argument("--to", type=Path, default=ROOT / "assets")
    a = args.parse_args()
    for name, phone in (("hero", False), ("hero-phone", True)):
        file = a.to / (f"{name}.svg" if a.at is None else f"{name}-{a.at:05.2f}.svg")
        file.write_text(draw(phone, a.at), "utf-8", newline="\n")
        print(file)


if __name__ == "__main__":
    main()
