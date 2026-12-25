#!/usr/bin/env python3
"""Convert an image to ASCII-art book text (80x40 page) for the-library.

Grayscale is mapped to a character ramp using only the library alphabet.
Rows default to 20 (half of 40) because book characters are about twice
as tall as wide; the art is centered vertically on the page.

Zoom 1 fits the whole image inside the page band (80 chars x 20 rows)
with a small margin. Zooming past the fit crops the art instead of
stopping at the fit, and offset_x / offset_y then pan the cropped
view so either edge can be brought back. At or below the fit, the
offsets move the whole art and stop at the page edges, so nothing is
cut off unless the user zoomed in past the fit.
"""
import argparse
import sys

# Light to dark, by approximate ink coverage in a monospace font.
RAMP = [" ", ".", ",", ":", "i", "c", "o", "m", "w"]


def _clamp(value, low, high):
    return min(max(value, low), high)


def _placed_canvas(path, width, rows, zoom, offset_x, offset_y, trim):
    """Resize the image and place it on the page band.

    Returns (canvas, stats, top_offset): canvas is a float array of
    shape (rows*2, width) with values 0..255, stats is the pixel
    multiset contrast/threshold decisions are based on, and
    top_offset is the band's vertical shift in character rows for
    page_text.

    offset_x is in characters, offset_y in character rows. When the
    art is taller than the band (zoomed past the fit), offset_y pans
    inside the crop and the band itself stays centered; otherwise
    offset_y moves the whole band on the page.
    """
    from PIL import Image
    import numpy as np

    raw = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", raw.size, (255, 255, 255, 255))
    im = Image.alpha_composite(bg, raw).convert("L")
    if trim:
        # Crop surrounding white margin so the art fills the page.
        a0 = np.array(im)
        mask = a0 < 250
        if mask.any():
            ys, xs = np.where(mask)
            im = im.crop((xs.min(), ys.min(),
                          xs.max() + 1, ys.max() + 1))
    dot_h = rows * 2
    # Fit inside width x dot_h dots (2 dots per character row
    # vertically), preserving aspect, leaving a small margin at
    # zoom 1. Past the fit the art simply grows beyond the band
    # and is cropped by the placement below.
    scale = min((width - 2) / im.width,
                (dot_h - 2) / im.height) * zoom
    w = max(1, round(im.width * scale))
    h = max(1, round(im.height * scale))
    small = np.array(im.resize((w, h), Image.LANCZOS), dtype=float)
    # Center, then shift by the offset, clamped so the art never
    # leaves a blank gap on the side it moves away from: inside
    # the band it stops at the edge, cropped it pans until the
    # far edge shows.
    paste_x = _clamp((width - w) // 2 + offset_x,
                     min(0, width - w), max(0, width - w))
    if h <= dot_h:
        paste_y = (dot_h - h) // 2
        top_offset = offset_y
    else:
        paste_y = _clamp((dot_h - h) // 2 + offset_y * 2,
                         dot_h - h, 0)
        top_offset = 0
    canvas = np.full((dot_h, width), 255.0)
    src_x0, dst_x0 = max(0, -paste_x), max(0, paste_x)
    src_y0, dst_y0 = max(0, -paste_y), max(0, paste_y)
    copy_w = min(w - src_x0, width - dst_x0)
    copy_h = min(h - src_y0, dot_h - dst_y0)
    if copy_w > 0 and copy_h > 0:
        canvas[dst_y0:dst_y0 + copy_h, dst_x0:dst_x0 + copy_w] = \
            small[src_y0:src_y0 + copy_h, src_x0:src_x0 + copy_w]
    # Contrast/threshold stats come from the whole resized art plus
    # the white margin it would have on the band, not from the
    # visible crop, so panning or moving does not change brightness
    # and the rendering at or below the fit is unchanged.
    band_area = width * dot_h
    # Keep at least a sliver of white in the stats even when the
    # crop fills the band, or a solid dark image zoomed past the
    # fit would lose its white reference and vanish / fade.
    white = max(band_area - small.size, small.size // 50, 1)
    stats = np.concatenate(
        [small.ravel(), np.full(white, 255.0)])
    return canvas, stats, top_offset


def image_to_lines(path, width=80, rows=20, invert=False, ramp=RAMP,
                   threshold=0.75, zoom=1.0, offset_x=0, offset_y=0,
                   trim=True):
    """Grayscale art lines plus the band's top_offset for page_text."""
    import numpy as np

    canvas, stats, top_offset = _placed_canvas(
        path, width, rows, zoom, offset_x, offset_y, trim)
    a = canvas / 255.0
    # Contrast stretch so light-gray art on white still reads as dark.
    lo, hi = np.percentile(stats / 255.0, 1), np.percentile(
        stats / 255.0, 99)
    if hi > lo:
        a = np.clip((a - lo) / (hi - lo), 0.0, 1.0)
    # Threshold shifts the midpoint: higher makes more of the image
    # read as dark (denser characters), lower makes it lighter.
    a = a ** (threshold / 0.75)
    if invert:
        a = 1.0 - a
    # Average vertical pairs into one character row.
    if a.shape[0] % 2:
        a = np.vstack([a, np.ones((1, a.shape[1]))])
    a = a.reshape(-1, 2, a.shape[1]).mean(axis=1)
    lines = []
    for row in a:
        chars = []
        for v in row:
            idx = int(round((1.0 - v) * (len(ramp) - 1)))
            chars.append(ramp[idx])
        lines.append("".join(chars))
    return lines, top_offset


def binary_to_lines(path, width=80, rows=20, invert=False,
                    threshold=0.75, zoom=1.0, offset_x=0, offset_y=0,
                    trim=True):
    """Monochrome ('o' only) art lines plus top_offset for page_text.

    Same placement, zoom and pan geometry as image_to_lines.
    """
    import numpy as np

    canvas, stats, top_offset = _placed_canvas(
        path, width, rows, zoom, offset_x, offset_y, trim)
    # Adaptive threshold: light-gray dots on white need a high
    # cutoff or the shape thins out and breaks.
    cutoff = stats.min() + threshold * (stats.max() - stats.min())
    a = canvas < cutoff
    if invert:
        a = ~a
    if a.shape[0] % 2:
        a = np.vstack([a, np.zeros((1, a.shape[1]), dtype=bool)])
    # OR vertical pairs into one character row.
    a = a.reshape(-1, 2, a.shape[1]).any(axis=1)
    lines = ["".join("o" if v else " " for v in row) for row in a]
    return lines, top_offset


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
    lines, top_offset = image_to_lines(
        args.image, args.width, args.rows, args.invert)
    text = page_text(lines, args.width, top_offset=top_offset)
    if args.out:
        with open(args.out, "w") as f:
            f.write(text)
    else:
        for line in lines:
            print(line.rstrip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
