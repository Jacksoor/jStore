#!/usr/bin/env python3
"""Draw the jStore repo icon: a lower-case "j" made of coloured tiles on a
dark mosaic, in the same style as Tessera's icon.

Usage: python3 -I scripts/make_icon.py icon.png   (needs Pillow)
"""
import random
import sys

from PIL import Image, ImageDraw

SIZE = 512
SCALE = 4  # draw large, then downsample for smooth edges
BG = (27, 39, 72)
FAINT = [(38, 53, 92), (34, 48, 85), (43, 59, 100)]
# Tessera's palette
ORANGE = (255, 107, 74)
YELLOW = (251, 191, 36)
TEAL = (20, 184, 166)
BLUE = (14, 165, 233)
PURPLE = (168, 85, 247)

# 3 x 5 grid; (col, row) -> colour. Dot, gap, stem, hook.
J_TILES = {
    (2, 0): YELLOW,
    (2, 2): TEAL,
    (2, 3): BLUE,
    (2, 4): PURPLE,
    (1, 4): ORANGE,
    (0, 4): YELLOW,
}


def main(out):
    s = SIZE * SCALE
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.18), fill=255)

    bg = Image.new("RGBA", (s, s), BG + (255,))
    d = ImageDraw.Draw(bg)
    rnd = random.Random(7)
    cell = s / 8
    for r in range(9):
        for c in range(9):
            jx, jy = rnd.uniform(-0.04, 0.04) * cell, rnd.uniform(-0.04, 0.04) * cell
            x0 = c * cell + cell * 0.08 + jx - cell * 0.5
            y0 = r * cell + cell * 0.08 + jy - cell * 0.5
            d.rounded_rectangle((x0, y0, x0 + cell * 0.84, y0 + cell * 0.84),
                                radius=cell * 0.1, fill=rnd.choice(FAINT) + (255,))

    tile = s * 0.135
    gap = s * 0.026
    grid_w = 3 * tile + 2 * gap
    grid_h = 5 * tile + 4 * gap
    ox = (s - grid_w) / 2 - tile * 0.15
    oy = (s - grid_h) / 2
    for (c, r), colour in J_TILES.items():
        x0 = ox + c * (tile + gap)
        y0 = oy + r * (tile + gap)
        d.rounded_rectangle((x0, y0, x0 + tile, y0 + tile), radius=tile * 0.1, fill=colour + (255,))

    img.paste(bg, (0, 0), mask)
    img.resize((SIZE, SIZE), Image.LANCZOS).save(out, optimize=True)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "icon.png")
