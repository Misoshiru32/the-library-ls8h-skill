#!/usr/bin/env python3
"""Convert an image to ASCII-art book text (80x40 page) for the-library.

Grayscale is mapped to a character ramp using only the library alphabet.
Rows default to 20 (half of 40) because book characters are about twice
as tall as wide; the art is centered vertically on the page.
"""
import argparse
import sys

# Light to dark, by approximate ink coverage in a monospace font.
RAMP = [" ", ".", ",", ":", "i", "c", "o", "m", "w"]


def image_to_lines(path, width=80, rows=20, invert=False, ramp=RAMP,
                   threshold=0.75, zoom=1.0, offset_x=0, offset_y=0,
                   trim=True):
    from PIL import Image
    import numpy as np

    raw = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", raw.size, (255, 255, 255, 255))
    im = Image.alpha_composite(bg, raw).convert("L")
    if trim:
        # Crop surrounding white margin so the art fills the page.
        import numpy as _np
        a0 = _np.array(im)
        mask = a0 < 250
        if mask.any():
            ys, xs = _np.where(mask)
            im = im.crop((xs.min(), ys.min(),
                          xs.max() + 1, ys.max() + 1))
    # Fit inside width x rows*2 dots (2 dots per character row vertically),
    # preserving aspect, then center.
    dot_h = rows * 2
    # Leave a small margin so the art does not touch the page edges.
    scale = min((width - 2) / im.width,
                (dot_h - 2) / im.height) * zoom
    w = max(1, round(im.width * scale))
    h = max(1, round(im.height * scale))
    # Never crop: cap zoom so the whole art stays on the page.
    if w > width or h > dot_h:
        shrink = min(width / w, dot_h / h)
        w = max(1, int(w * shrink))
        h = max(1, int(h * shrink))
    small = im.resize((w, h), Image.LANCZOS)
    # Place on a full-page canvas; offset is clamped inside.
    canvas = Image.new("L", (width, dot_h), 255)
    ox = min(max(offset_x, -((width - w) // 2)), (width - w) // 2)
    canvas.paste(small, ((width - w) // 2 + ox,
                         (dot_h - h) // 2 + offset_y))
    small = canvas
    w, h = width, dot_h
    a = np.array(small, dtype=float) / 255.0
    # Contrast stretch so light-gray art on white still reads as dark.
    lo, hi = np.percentile(a, 1), np.percentile(a, 99)
    if hi > lo:
        a = np.clip((a - lo) / (hi - lo), 0.0, 1.0)
    # Threshold shifts the midpoint: higher makes more of the image
    # read as dark (denser characters), lower makes it lighter.
    a = a ** (threshold / 0.75)
    if invert:
        a = 1.0 - a
    # Average vertical pairs into one character row.
    if h % 2:
        a = np.vstack([a, np.ones((1, w))])
    a = a.reshape(-1, 2, w).mean(axis=1)
    lines = []
    for row in a:
        chars = []
        for v in row:
            idx = int(round((1.0 - v) * (len(ramp) - 1)))
            chars.append(ramp[idx])
        lines.append("".join(chars))
    return lines


def page_text(lines, width=80, page_rows=40, top_offset=0):
    top = min(max(0, (page_rows - len(lines)) // 2 + top_offset),
              max(0, page_rows - len(lines)))
    page = [" " * width] * top + lines
    page = page[:page_rows]
    page += [" " * width] * (page_rows - len(page))
    return "".join(line.ljust(width)[:width] for line in page)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("image")
    p.add_argument("--width", type=int, default=80)
    p.add_argument("--rows", type=int, default=20,
                   help="character rows for the art (default 20)")
    p.add_argument("--invert", action="store_true",
                   help="invert light/dark")
    p.add_argument("--out", help="write page text to file")
    args = p.parse_args(argv)
    lines = image_to_lines(args.image, args.width, args.rows, args.invert)
    text = page_text(lines, args.width)
    if args.out:
        with open(args.out, "w") as f:
            f.write(text)
    else:
        for line in lines:
            print(line.rstrip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
