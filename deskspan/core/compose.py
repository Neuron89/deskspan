"""Building the per-monitor images of a set, whatever kind of set it is.

Every set ends up as one image per monitor at native resolution, so applying and
rotating never need to know how a set was made. The kinds:

  span      one image laid over the physical desk and cut (see cut.py)
  each      a separate image per monitor, each fitted to its own screen
  same      one image fitted to every monitor separately
  color     a solid colour or a gradient running across the whole physical desk

Adjustments (brightness, saturation, blur, greyscale) are applied after fitting.
Blur is given in inches so it looks the same on every monitor whatever its density.
"""
from dataclasses import asdict, dataclass

from . import cut

KINDS = [("span", "Span one image across all monitors"),
         ("each", "A different image on each monitor"),
         ("same", "The same image on each monitor"),
         ("color", "Solid colour or gradient")]
FITS = [("fill", "Fill (crop to cover)"), ("fit", "Fit (show whole image)"),
        ("stretch", "Stretch"), ("center", "Centre (no scaling)")]
GRADIENTS = [("none", "Solid colour"), ("vertical", "Top to bottom"), ("horizontal", "Left to right"),
             ("diagonal", "Diagonal"), ("radial", "Radial (from the middle)")]


@dataclass
class Adjust:
    brightness: float = 1.0   # 1 = unchanged, 0.5 = half as bright
    saturation: float = 1.0   # 0 = grey, 1 = unchanged, 2 = vivid
    blur_in: float = 0.0      # blur radius in inches
    grayscale: bool = False

    def is_identity(self):
        return self.brightness == 1.0 and self.saturation == 1.0 and self.blur_in <= 0 and not self.grayscale

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(brightness=float(d.get("brightness", 1.0)), saturation=float(d.get("saturation", 1.0)),
                   blur_in=float(d.get("blur_in", 0.0)), grayscale=bool(d.get("grayscale", False)))


def parse_color(text, default=(0, 0, 0)):
    """'#rrggbb' -> (r, g, b)."""
    try:
        t = str(text).strip().lstrip("#")
        if len(t) == 3:
            t = "".join(c * 2 for c in t)
        return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, TypeError):
        return default


def color_hex(rgb):
    return "#%02x%02x%02x" % tuple(int(c) for c in rgb[:3])


# ---------------------------------------------------------------- fitting one image to one screen

def fit_box(image_size, target_size, mode, fx=0.5, fy=0.5):
    """Where an image goes on a screen.

    Returns (source box (l, t, r, b) in image pixels, destination box (l, t, r, b) on
    the screen). fill crops the image to cover the screen (fx, fy choose which part);
    fit shows all of it with borders; stretch ignores the shape; center is 1:1.
    """
    iw, ih = image_size
    tw, th = target_size
    if mode == "stretch":
        return (0, 0, iw, ih), (0, 0, tw, th)
    if mode == "fit":
        s = min(tw / iw, th / ih)
        w, h = iw * s, ih * s
        x, y = (tw - w) / 2, (th - h) / 2
        return (0, 0, iw, ih), (int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h)))
    if mode == "center":
        # 1:1 pixels; crop the image if it is larger than the screen
        w, h = min(iw, tw), min(ih, th)
        sx, sy = (iw - w) * fx, (ih - h) * fy
        dx, dy = (tw - w) // 2, (th - h) // 2
        return (sx, sy, sx + w, sy + h), (dx, dy, dx + w, dy + h)
    # fill
    s = max(tw / iw, th / ih)
    w, h = tw / s, th / s
    sx, sy = (iw - w) * fx, (ih - h) * fy
    return (sx, sy, sx + w, sy + h), (0, 0, tw, th)


def fit_image(image, target_size, mode="fill", background=(0, 0, 0), fx=0.5, fy=0.5):
    from PIL import Image
    src, dst = fit_box(image.size, target_size, mode, fx, fy)
    dw, dh = dst[2] - dst[0], dst[3] - dst[1]
    if (dw, dh) == tuple(target_size) and dst[:2] == (0, 0):
        return image.resize(tuple(target_size), Image.LANCZOS, box=src)
    canvas = Image.new("RGB", tuple(target_size), tuple(background))
    if dw > 0 and dh > 0:
        canvas.paste(image.resize((dw, dh), Image.LANCZOS, box=src), dst[:2])
    return canvas


def fit_upscale(image_size, target_size, mode):
    """How much a fitted image is enlarged on that screen (> 1.3 looks soft)."""
    iw, ih = image_size
    tw, th = target_size
    if mode == "fill":
        return max(tw / iw, th / ih)
    if mode == "fit":
        return min(tw / iw, th / ih)
    if mode == "stretch":
        return max(tw / iw, th / ih)
    return 1.0


# ---------------------------------------------------------------- colour

def gradient_canvas(layout, color1, color2, direction="vertical", px_per_in=12):
    """A gradient across the whole physical desk at low resolution (it is smooth anyway)."""
    from PIL import Image
    w_in, h_in = layout.canvas_size()
    w = max(2, int(round(w_in * px_per_in)))
    h = max(2, int(round(h_in * px_per_in)))
    c1, c2 = tuple(color1), tuple(color2)
    if direction == "none":
        return Image.new("RGB", (w, h), c1)
    # build a greyscale mask of where we are between colour 1 (0) and colour 2 (255)
    if direction == "horizontal":
        mask = Image.linear_gradient("L").rotate(90, expand=True).resize((w, h))
    elif direction == "diagonal":
        size = max(w, h) * 2
        mask = Image.linear_gradient("L").resize((size, size)).rotate(45, resample=Image.BICUBIC, expand=False)
        mask = mask.crop(((size - w) // 2, (size - h) // 2, (size - w) // 2 + w, (size - h) // 2 + h))
    elif direction == "radial":
        size = int(max(w, h) * 1.45)
        mask = Image.radial_gradient("L").resize((size, size))
        mask = mask.crop(((size - w) // 2, (size - h) // 2, (size - w) // 2 + w, (size - h) // 2 + h))
    else:  # vertical
        mask = Image.linear_gradient("L").resize((w, h))
    return Image.composite(Image.new("RGB", (w, h), c2), Image.new("RGB", (w, h), c1), mask)


# ---------------------------------------------------------------- adjustments

def adjust_tile(tile, adjust, ppi):
    if adjust is None or adjust.is_identity():
        return tile
    from PIL import ImageEnhance, ImageFilter, ImageOps
    if adjust.blur_in > 0:
        tile = tile.filter(ImageFilter.GaussianBlur(radius=max(0.5, adjust.blur_in * ppi)))
    if adjust.grayscale:
        tile = ImageOps.grayscale(tile).convert("RGB")
    elif adjust.saturation != 1.0:
        tile = ImageEnhance.Color(tile).enhance(adjust.saturation)
    if adjust.brightness != 1.0:
        tile = ImageEnhance.Brightness(tile).enhance(adjust.brightness)
    return tile


def adjust_preview(image, adjust, px_per_in):
    """The same adjustment on a preview image shown at px_per_in."""
    return adjust_tile(image, adjust, px_per_in)


# ---------------------------------------------------------------- building tiles

@dataclass
class Slot:
    """One monitor's choice in an 'each' set."""
    path: str = ""
    fit: str = "fill"
    background: str = "#000000"
    fx: float = 0.5
    fy: float = 0.5

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(path=str(d.get("path", "")), fit=str(d.get("fit", "fill")),
                   background=str(d.get("background", "#000000")),
                   fx=float(d.get("fx", 0.5)), fy=float(d.get("fy", 0.5)))


def tiles_span(image, layout, crop=None, adjust=None, scale=1.0):
    """scale < 1 renders smaller tiles for previews."""
    tiles = cut.cut_image(image, layout, crop) if scale == 1.0 else _scaled_span(image, layout, crop, scale)
    return {k: adjust_tile(t, adjust, _ppi(layout, k) * scale) for k, t in tiles.items()}


def _scaled_span(image, layout, crop, scale):
    from PIL import Image
    out = {}
    for p in cut.crop_rects(layout, image.size, crop):
        size = (max(1, int(p.size[0] * scale)), max(1, int(p.size[1] * scale)))
        out[p.key] = image.resize(size, Image.BILINEAR, box=p.box)
    return out


def _ppi(layout, key):
    return layout.get(key).ppi


def tiles_each(slots, layout, adjust=None, scale=1.0, open_image=None):
    """slots = {key: Slot}. Monitors without an image get their background colour."""
    from PIL import Image
    open_image = open_image or cut.open_image
    cache = {}
    out = {}
    for m in layout.monitors:
        slot = slots.get(m.key) or Slot()
        size = (max(1, int(m.px_w * scale)), max(1, int(m.px_h * scale)))
        bg = parse_color(slot.background)
        if slot.path:
            if slot.path not in cache:
                cache[slot.path] = open_image(slot.path)
            tile = fit_image(cache[slot.path], size, slot.fit, bg, slot.fx, slot.fy)
        else:
            tile = Image.new("RGB", size, bg)
        out[m.key] = adjust_tile(tile, adjust, m.ppi * scale)
    return out


def tiles_same(image, layout, fit="fill", background="#000000", adjust=None, scale=1.0):
    out = {}
    for m in layout.monitors:
        size = (max(1, int(m.px_w * scale)), max(1, int(m.px_h * scale)))
        out[m.key] = adjust_tile(fit_image(image, size, fit, parse_color(background)), adjust, m.ppi * scale)
    return out


def tiles_color(layout, color1, color2, direction, adjust=None, scale=1.0):
    from PIL import Image
    canvas = gradient_canvas(layout, parse_color(color1), parse_color(color2), direction)
    if direction == "none":
        out = {m.key: Image.new("RGB", (max(1, int(m.px_w * scale)), max(1, int(m.px_h * scale))), parse_color(color1))
               for m in layout.monitors}
    elif scale == 1.0:
        out = cut.cut_image(canvas, layout, cut.Crop())
    else:
        out = _scaled_span(canvas, layout, cut.Crop(), scale)
    return {k: adjust_tile(t, adjust, _ppi(layout, k) * scale) for k, t in out.items()}
