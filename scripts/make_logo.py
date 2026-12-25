"""Cut the logo out of its white JPEG, for light and dark pages.

    uv run --with pillow --with numpy --with scipy python scripts/make_logo.py

The shapes come from the JPEG's own edges at four times its size, and the colours are
taken from inside those edges, so no white fringe is left on a dark page. Nothing is redrawn.
"""

from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ASSETS = Path(__file__).parents[1] / "assets"
SITE = Path(__file__).parents[1] / "site"
WORD_STARTS = 645  # the first column of the wordmark in the JPEG
ON_DARK = (0xF2, 0xF4, 0xF8)

pixels = np.asarray(Image.open(ASSETS / "logo-source.jpeg").convert("RGB")).astype(float)
ink = 255 - pixels.min(axis=2)
nearby = ndimage.maximum_filter(ink, 9)
covered = np.where(nearby > 60, ink / np.maximum(nearby, 1), 0)

big = ndimage.gaussian_filter(ndimage.zoom(covered, 4, order=1), 2.2)
shape = np.clip((big - 0.5) * 6 + 0.5, 0, 1)
alpha = np.asarray(
    Image.fromarray((shape * 255).astype("uint8")).resize((ink.shape[1] * 2, ink.shape[0] * 2), Image.BOX)
)

inside = ndimage.binary_erosion(covered > 0.9, iterations=3)
nearest = ndimage.distance_transform_edt(~inside, return_distances=False, return_indices=True)
filled = pixels[nearest[0], nearest[1]].astype("uint8")
colour = np.asarray(Image.fromarray(filled).resize((alpha.shape[1], alpha.shape[0]), Image.BICUBIC)).copy()


def save(folder: Path, name: str, alpha: np.ndarray, colour: np.ndarray, square: int = 0) -> None:
    ys, xs = np.where(alpha > 20)
    left, top, right, bottom = xs.min() - 4, ys.min() - 4, xs.max() + 5, ys.max() + 5
    if square:
        half = max(right - left, bottom - top) // 2
        cx, cy = (left + right) // 2, (top + bottom) // 2
        left, top, right, bottom = cx - half, cy - half, cx + half, cy + half
    image = Image.fromarray(np.dstack([colour, alpha]), "RGBA").crop((left, top, right, bottom))
    if square:
        image = image.resize((square, square), Image.LANCZOS)
    else:
        image = image.resize((900, round(900 * image.size[1] / image.size[0])), Image.LANCZOS)
    image.save(folder / name, optimize=True)
    print(f"{folder.name}/{name} {image.size[0]}x{image.size[1]}")


word = np.arange(alpha.shape[1]) >= WORD_STARTS * 2
dark_ink = colour.copy()
dark_ink[:, word] = (0x15, 0x19, 0x22)
light_ink = colour.copy()
light_ink[:, word] = ON_DARK
mark = np.where(word, 0, alpha).astype("uint8")
for folder in (ASSETS, SITE):
    save(folder, "logo-light.png", alpha, dark_ink)
    save(folder, "logo-dark.png", alpha, light_ink)
save(SITE, "mark.png", mark, colour, square=128)
