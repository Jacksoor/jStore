#!/usr/bin/env python3
"""Draw the jStore repo icon: a pixel "j" of coloured tiles set into a dark
mosaic, in the same style as Tessera's icon. The letter's tiles sit on the
same grid as the background tiles, so the "j" is part of the mosaic.

Usage: python3 -I scripts/make_icon.py icon.png   (needs Pillow)
"""
import random
import sys

from PIL import Image, ImageDraw

SIZE = 512
SCALE = 4  # draw large, then downsample for smooth edges
GRID = 11  # tiles per side
BG = (22, 32, 60)
FAINT = [(36, 50, 88), (32, 45, 80), (40, 56, 97), (34, 47, 84)]
# Tessera's palette
ORANGE = (255, 107, 74)
YELLOW = (251, 191, 36)
TEAL = (20, 184, 166)
BLUE = (14, 165, 233)
PURPLE = (168, 85, 247)

# The letter on the 11 x 11 grid, as rows of text: "#" is a tile.
J = [
    "...........",
    "......##...",
    "......##...",
    "...........",
    ".....###...",
    "......##...",
    "......##...",
    "......##...",
    "..##..##...",
    "...####....",
    "...........",
]
DOT_ROWS = (1, 2)
# Colours along the stroke, from the top of the stem round the hook.
STROKE = [TEAL, BLUE, PURPLE, ORANGE]


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def along(stops, t):
    t = min(max(t, 0.0), 1.0) * (len(stops) - 1)
    i = min(int(t), len(stops) - 2)
    return mix(stops[i], stops[i + 1], t - i)


def shade(c, f):
    return tuple(min(255, max(0, round(x * f))) for x in c)


def stroke_order(tiles):
    """0..1 for each stroke tile: down the stem, then left along the hook."""
    def key(rc):
        r, c = rc
        if r == 8 and c < 5:   # the hook's tip comes last
            return 200 - c
        if r == 9:             # the bottom runs leftwards
            return 100 - c
        return r * 10 + c
    ordered = sorted(tiles, key=key)
    n = max(len(ordered) - 1, 1)
    return {rc: i / n for i, rc in enumerate(ordered)}


def main(out):
    s = SIZE * SCALE
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.18), fill=255)

    img = Image.new("RGBA", (s, s), BG + (255,))
    d = ImageDraw.Draw(img)
    rnd = random.Random(7)
    cell = s / GRID
    pad = cell * 0.07
    radius = cell * 0.16

    letter = {(r, c) for r, row in enumerate(J) for c, ch in enumerate(row) if ch == "#"}
    stroke = stroke_order([rc for rc in letter if rc[0] not in DOT_ROWS])

    for r in range(GRID):
        for c in range(GRID):
            x0, y0 = c * cell + pad, r * cell + pad
            x1, y1 = (c + 1) * cell - pad, (r + 1) * cell - pad
            if (r, c) not in letter:
                d.rounded_rectangle((x0, y0, x1, y1), radius=radius, fill=rnd.choice(FAINT) + (255,))
                continue
            if r in DOT_ROWS:
                colour = mix(YELLOW, ORANGE, 0.15 * ((r - 1) + (c - 6)))
            else:
                colour = along(STROKE, stroke[(r, c)])
            colour = shade(colour, rnd.uniform(0.96, 1.04))
            # A soft shadow below, the tile, then a light top edge: each tile reads as a raised piece.
            d.rounded_rectangle((x0, y0 + cell * 0.05, x1, y1 + cell * 0.05), radius=radius,
                                fill=shade(BG, 0.6) + (255,))
            d.rounded_rectangle((x0, y0, x1, y1), radius=radius, fill=colour + (255,))
            d.rounded_rectangle((x0 + cell * 0.08, y0 + cell * 0.06, x1 - cell * 0.08, y0 + cell * 0.2),
                                radius=cell * 0.07, fill=shade(colour, 1.18) + (255,))

    out_img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out_img.paste(img, (0, 0), mask)
    out_img.resize((SIZE, SIZE), Image.LANCZOS).save(out, optimize=True)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "icon.png")
