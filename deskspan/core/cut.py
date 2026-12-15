"""Cut maths: where each monitor's piece comes from in the source image.

The source image is laid over the inch canvas at one uniform density (source pixels
per inch), so every monitor shows its piece at true physical scale. Pure arithmetic
here; Pillow is only imported by the functions that touch pixels.
"""
import os
from dataclasses import dataclass

UPSCALE_WARN = 1.3
MAX_ZOOM = 8.0


@dataclass
class Crop:
    """How the canvas sits on the image.

    zoom 1.0 = the canvas is as large as it can be inside the image; larger zooms in.
    fx, fy (0..1) slide the canvas across the spare image: 0 = left/top, 1 = right/bottom.
    """
    zoom: float = 1.0
    fx: float = 0.5
    fy: float = 0.5

    def clamped(self):
        return Crop(min(max(self.zoom, 1.0), MAX_ZOOM), min(max(self.fx, 0.0), 1.0), min(max(self.fy, 0.0), 1.0))


@dataclass
class Piece:
    key: str
    box: tuple          # (left, top, right, bottom) in source pixels, floats
    size: tuple         # (px_w, px_h) of the monitor
    upscale: float      # monitor pixels per source pixel; > 1 means the image is enlarged

    @property
    def warn(self):
        return self.upscale > UPSCALE_WARN


def source_density(layout, image_size, crop=None):
    """Source pixels per canvas inch, and the canvas's top-left corner in source pixels."""
    crop = (crop or Crop()).clamped()
    iw, ih = image_size
    w_in, h_in = layout.canvas_size()
    if w_in <= 0 or h_in <= 0:
        raise ValueError("layout has no area")
    s = min(iw / w_in, ih / h_in) / crop.zoom
    ox = (iw - w_in * s) * crop.fx
    oy = (ih - h_in * s) * crop.fy
    return s, ox, oy


def crop_rects(layout, image_size, crop=None):
    """Return one Piece per monitor, in layout order."""
    s, ox, oy = source_density(layout, image_size, crop)
    bx, by, _, _ = layout.bounds()
    pieces = []
    for m in layout.monitors:
        x, y = m.x_in - bx, m.y_in - by
        box = (ox + x * s, oy + y * s, ox + (x + m.w_in) * s, oy + (y + m.h_in) * s)
        pieces.append(Piece(m.key, box, (m.px_w, m.px_h), m.ppi / s))
    return pieces


def upscale_warnings(pieces, limit=UPSCALE_WARN):
    return [p for p in pieces if p.upscale > limit]


def open_image(path):
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    return im.convert("RGB")


def cut_image(image, layout, crop=None, progress=None):
    """Return {monitor key: PIL image at the monitor's native resolution}."""
    from PIL import Image
    out = {}
    pieces = crop_rects(layout, image.size, crop)
    for i, p in enumerate(pieces):
        out[p.key] = image.resize(p.size, Image.LANCZOS, box=p.box)
        if progress:
            progress(i + 1, len(pieces))
    return out


def make_preview(tiles, layout, px_per_in=24, background=(40, 40, 44)):
    """Small picture of the whole desk: every tile pasted at its physical place."""
    from PIL import Image
    lay = layout.normalised()
    w_in, h_in = lay.canvas_size()
    prev = Image.new("RGB", (max(1, int(round(w_in * px_per_in))), max(1, int(round(h_in * px_per_in)))), background)
    for m in lay.monitors:
        tile = tiles.get(m.key)
        if tile is None:
            continue
        size = (max(1, int(round(m.w_in * px_per_in))), max(1, int(round(m.h_in * px_per_in))))
        prev.paste(tile.resize(size, Image.LANCZOS), (int(round(m.x_in * px_per_in)), int(round(m.y_in * px_per_in))))
    return prev


def save_tiles(tiles, folder, quality=95):
    """Write one JPEG per monitor; returns {key: file name}."""
    os.makedirs(folder, exist_ok=True)
    names = {}
    for key, tile in tiles.items():
        fn = "%s.jpg" % key
        tile.save(os.path.join(folder, fn), quality=quality, subsampling=0)
        names[key] = fn
    return names
