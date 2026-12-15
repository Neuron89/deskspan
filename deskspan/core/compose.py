"""Building the per-monitor images of a set, whatever kind of set it is.

Every set ends up as one image per monitor at native resolution, so applying and
rotating never need to know how a set was made. The kinds:

  span      one image laid over the physical desk and cut (see cut.py)
  each      a separate image per monitor, each fitted to its own screen
  same      one image fitted to every monitor separately
  color     generated: solid colour, linear or radial gradient, aurora or noise,
            running across the whole physical desk

Adjustments are applied after fitting. Blur and sharpening are given in inches and
the vignette and grain are laid over the physical desk, so they look the same on
every monitor whatever its density, and a spanned image stays seamless.
"""
import math
import random
from dataclasses import asdict, dataclass, fields

from . import cut

KINDS = [("span", "Span one image across all monitors"),
         ("each", "A different image on each monitor"),
         ("same", "The same image on each monitor"),
         ("color", "Colours and patterns")]
FITS = [("fill", "Fill (crop to cover)"), ("fit", "Fit (show whole image)"),
        ("blurfill", "Fit, blurred image behind"), ("stretch", "Stretch"),
        ("center", "Centre (no scaling)"), ("tile", "Tile")]
STYLES = [("solid", "Solid colour"), ("linear", "Linear gradient"), ("radial", "Radial gradient"),
          ("aurora", "Aurora (soft colour blobs)"), ("noise", "Noise texture")]
# older sets stored a gradient direction; map it to the newer style + angle
_OLD_GRADIENTS = {"none": ("solid", 90), "vertical": ("linear", 90), "horizontal": ("linear", 0),
                  "diagonal": ("linear", 45), "radial": ("radial", 0)}
PRESETS = [
    ("Midnight", ["#0f2027", "#203a43", "#2c5364"]), ("Sunset", ["#ff7e5f", "#feb47b", "#6a3093"]),
    ("Ocean", ["#1a2980", "#26d0ce", "#0b486b"]), ("Forest", ["#134e5e", "#71b280", "#0b3d2e"]),
    ("Dusk", ["#2c3e50", "#4ca1af", "#c471ed"]), ("Ember", ["#200122", "#6f0000", "#f12711"]),
    ("Slate", ["#232526", "#414345", "#6b6e70"]), ("Peach", ["#ffd1b3", "#ee9ca7", "#8e6c88"]),
    ("Aurora", ["#00c9a7", "#845ec2", "#0b132b"]), ("Mono", ["#0d0d0d", "#262626", "#3d3d3d"]),
]


@dataclass
class Adjust:
    brightness: float = 1.0   # 1 = unchanged, 0.5 = half as bright
    saturation: float = 1.0   # 0 = grey, 1 = unchanged, 2 = vivid
    contrast: float = 1.0
    warmth: float = 0.0       # -1 cool (blue) .. +1 warm (orange)
    blur_in: float = 0.0      # blur radius in inches
    sharpen: float = 0.0      # 0 .. 2
    grayscale: bool = False
    tint: str = "#000000"     # colour laid over the picture ...
    tint_amount: float = 0.0  # ... this strongly (0 .. 1)
    vignette: float = 0.0     # darken towards the edges of the desk (0 .. 1)
    grain: float = 0.0        # film grain (0 .. 1)
    mirror: bool = False      # flip left to right

    def is_identity(self):
        return self == Adjust()

    def to_dict(self):
        return {k: v for k, v in asdict(self).items() if v != getattr(Adjust, k)}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        out = cls()
        for f in fields(cls):
            if f.name in d:
                default = getattr(cls, f.name)
                try:
                    value = type(default)(d[f.name]) if not isinstance(default, bool) else bool(d[f.name])
                except (TypeError, ValueError):
                    continue
                setattr(out, f.name, value)
        return out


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
    fit and blurfill show all of it; stretch ignores the shape; center is 1:1.
    """
    iw, ih = image_size
    tw, th = target_size
    if mode == "stretch":
        return (0, 0, iw, ih), (0, 0, tw, th)
    if mode in ("fit", "blurfill"):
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
    # fill (and tile, which is handled separately)
    s = max(tw / iw, th / ih)
    w, h = tw / s, th / s
    sx, sy = (iw - w) * fx, (ih - h) * fy
    return (sx, sy, sx + w, sy + h), (0, 0, tw, th)


def fit_image(image, target_size, mode="fill", background=(0, 0, 0), fx=0.5, fy=0.5):
    from PIL import Image, ImageFilter
    target_size = tuple(target_size)
    if mode == "tile":
        canvas = Image.new("RGB", target_size)
        for y in range(0, target_size[1], image.height):
            for x in range(0, target_size[0], image.width):
                canvas.paste(image, (x, y))
        return canvas
    src, dst = fit_box(image.size, target_size, mode, fx, fy)
    dw, dh = dst[2] - dst[0], dst[3] - dst[1]
    if (dw, dh) == target_size and dst[:2] == (0, 0):
        return image.resize(target_size, Image.LANCZOS, box=src)
    if mode == "blurfill":
        # the same picture, filled and heavily blurred and dimmed, behind the fitted copy
        small = (max(1, target_size[0] // 8), max(1, target_size[1] // 8))
        fb, _ = fit_box(image.size, small, "fill")
        back = image.resize(small, Image.BILINEAR, box=fb).filter(ImageFilter.GaussianBlur(max(2, small[0] // 25)))
        from PIL import ImageEnhance
        canvas = ImageEnhance.Brightness(back).enhance(0.7).resize(target_size, Image.BICUBIC)
    else:
        canvas = Image.new("RGB", target_size, tuple(background))
    if dw > 0 and dh > 0:
        canvas.paste(image.resize((dw, dh), Image.LANCZOS, box=src), dst[:2])
    return canvas


def fit_upscale(image_size, target_size, mode):
    """How much a fitted image is enlarged on that screen (> 1.3 looks soft)."""
    iw, ih = image_size
    tw, th = target_size
    if mode in ("fill", "stretch"):
        return max(tw / iw, th / ih)
    if mode in ("fit", "blurfill"):
        return min(tw / iw, th / ih)
    return 1.0


# ---------------------------------------------------------------- generated backgrounds

def _ramp(colors):
    """256-step palette through the given colours, as three channel lookup tables."""
    cols = [parse_color(c) for c in colors] or [(0, 0, 0)]
    if len(cols) == 1:
        cols = cols * 2
    lut = [[], [], []]
    for i in range(256):
        t = i / 255 * (len(cols) - 1)
        k = min(int(t), len(cols) - 2)
        f = t - k
        for ch in range(3):
            lut[ch].append(int(round(cols[k][ch] + (cols[k + 1][ch] - cols[k][ch]) * f)))
    return lut


def _colorize(mask, colors):
    from PIL import Image
    lut = _ramp(colors)
    return Image.merge("RGB", [mask.point(lut[ch]) for ch in range(3)])


def _linear_mask(w, h, angle):
    """0 at one side, 255 at the other, along angle degrees (0 = left to right, 90 = top to bottom)."""
    from PIL import Image
    diag = int(math.ceil(math.hypot(w, h))) + 2
    ramp = Image.linear_gradient("L").rotate(90, expand=True).resize((diag, diag))   # left (0) to right (255)
    ramp = ramp.rotate(-angle, resample=Image.BICUBIC, expand=False, fillcolor=None)
    l, t = (diag - w) // 2, (diag - h) // 2
    return ramp.crop((l, t, l + w, t + h))


def pattern_canvas(layout, colors, style="linear", angle=90, seed=0, px_per_in=12):
    """A generated background across the whole physical desk, at low resolution (it is smooth)."""
    from PIL import Image, ImageDraw, ImageFilter
    w_in, h_in = layout.canvas_size()
    w = max(2, int(round(w_in * px_per_in)))
    h = max(2, int(round(h_in * px_per_in)))
    colors = list(colors) or ["#000000"]
    if style == "solid":
        return Image.new("RGB", (w, h), parse_color(colors[0]))
    if style == "radial":
        size = int(max(w, h) * 1.45)
        mask = Image.radial_gradient("L").resize((size, size))
        mask = mask.crop(((size - w) // 2, (size - h) // 2, (size - w) // 2 + w, (size - h) // 2 + h))
        return _colorize(mask, colors)
    if style == "aurora":
        rng = random.Random(seed)
        img = Image.new("RGB", (w, h), parse_color(colors[-1]))
        draw = ImageDraw.Draw(img)
        for _ in range(7 + rng.randrange(5)):
            c = parse_color(rng.choice(colors[:-1] or colors))
            rx, ry = rng.uniform(0.15, 0.45) * w, rng.uniform(0.15, 0.5) * h
            cx, cy = rng.uniform(0, w), rng.uniform(0, h)
            draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=c)
        return img.filter(ImageFilter.GaussianBlur(max(w, h) / 9))
    if style == "noise":
        rng = random.Random(seed)
        cw, ch = max(4, w // 10), max(4, h // 10)
        small = Image.new("L", (cw, ch))
        small.putdata([rng.randrange(256) for _ in range(cw * ch)])
        mask = small.resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(px_per_in / 2))
        from PIL import ImageOps
        return _colorize(ImageOps.autocontrast(mask), colors)
    return _colorize(_linear_mask(w, h, angle), colors)


def gradient_canvas(layout, color1, color2, direction="vertical", px_per_in=12):
    """Two-colour gradient (kept for older sets): direction none | vertical | horizontal | diagonal | radial."""
    style, angle = _OLD_GRADIENTS.get(direction, ("linear", 90))
    return pattern_canvas(layout, [color_hex(color1), color_hex(color2)], style, angle, 0, px_per_in)


# ---------------------------------------------------------------- adjustments

class Place:
    """Where a tile sits on the desk, so desk-wide effects (vignette, grain) line up across seams."""

    def __init__(self, x_in, y_in, w_in, h_in, desk_w_in, desk_h_in):
        self.x, self.y, self.w, self.h = x_in, y_in, w_in, h_in
        self.dw, self.dh = desk_w_in, desk_h_in


def _desk_vignette(place, size, amount):
    """Darkening mask (L, 255 = keep) for this tile's part of a desk-wide vignette."""
    from PIL import Image
    px = 16
    dw, dh = max(2, int(math.ceil(place.dw * px))), max(2, int(math.ceil(place.dh * px)))
    # Pillow's radial gradient is 0 in the middle and 255 in its corners: stretched to the desk, the
    # desk's corners get the full effect and the shape follows the desk
    radial = Image.radial_gradient("L").resize((dw, dh), Image.BICUBIC)
    lut = [int(255 - amount * 255 * max(0.0, (v / 255 - 0.35) / 0.65) ** 1.6) for v in range(256)]
    mask = radial.point(lut)
    box = (min(place.x * px, dw - 1), min(place.y * px, dh - 1),
           min((place.x + place.w) * px, dw), min((place.y + place.h) * px, dh))
    return mask.resize(size, Image.BICUBIC, box=box)


def adjust_tile(tile, adjust, ppi, place=None):
    """Apply adjustments to one monitor's image. place: the tile's spot on the desk (for vignette)."""
    if adjust is None or adjust.is_identity():
        return tile
    from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps
    a = adjust
    if a.mirror and place is None:
        tile = ImageOps.mirror(tile)            # spans are mirrored before cutting instead
    if a.blur_in > 0:
        tile = tile.filter(ImageFilter.GaussianBlur(radius=max(0.5, a.blur_in * ppi)))
    if a.grayscale:
        tile = ImageOps.grayscale(tile).convert("RGB")
    elif a.saturation != 1.0:
        tile = ImageEnhance.Color(tile).enhance(a.saturation)
    if a.contrast != 1.0:
        tile = ImageEnhance.Contrast(tile).enhance(a.contrast)
    if a.brightness != 1.0:
        tile = ImageEnhance.Brightness(tile).enhance(a.brightness)
    if a.warmth:
        r, g, b = tile.split()
        k = 0.18 * max(-1.0, min(1.0, a.warmth))
        r = r.point(lambda v: min(255, int(v * (1 + k))))
        b = b.point(lambda v: min(255, int(v * (1 - k))))
        tile = Image.merge("RGB", (r, g, b))
    if a.tint_amount > 0:
        tile = Image.blend(tile, Image.new("RGB", tile.size, parse_color(a.tint)), min(1.0, a.tint_amount) * 0.7)
    if a.sharpen > 0:
        tile = tile.filter(ImageFilter.UnsharpMask(radius=max(1.0, 0.012 * ppi), percent=int(60 * a.sharpen), threshold=2))
    if a.vignette > 0:
        if place is None:
            place = Place(0, 0, 1, 1, 1, 1)     # per monitor
        mask = _desk_vignette(place, tile.size, min(1.0, a.vignette))
        tile = Image.composite(tile, Image.new("RGB", tile.size), mask)
    if a.grain > 0:
        noise = Image.effect_noise(tile.size, 64).convert("RGB")      # mid-grey film grain
        tile = Image.blend(tile, ImageChops.overlay(tile, noise), min(1.0, a.grain) * 0.5)
    return tile


def adjust_preview(image, adjust, px_per_in):
    """The same adjustment on a preview image (treated as the whole desk) shown at px_per_in."""
    if adjust is None or adjust.is_identity():
        return image
    from PIL import ImageOps
    if adjust.mirror:
        image = ImageOps.mirror(image)
    w_in, h_in = image.width / px_per_in, image.height / px_per_in
    return adjust_tile(image, adjust, px_per_in, Place(0, 0, w_in, h_in, w_in, h_in))


def _places(layout):
    lay = layout.normalised()
    dw, dh = lay.canvas_size()
    return {m.key: Place(m.x_in, m.y_in, m.w_in, m.h_in, dw, dh) for m in lay.monitors}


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


def _mirror_source(image, adjust):
    if adjust is not None and adjust.mirror:
        from PIL import ImageOps
        return ImageOps.mirror(image)
    return image


def tiles_span(image, layout, crop=None, adjust=None, scale=1.0):
    """scale < 1 renders smaller tiles for previews."""
    image = _mirror_source(image, adjust)
    tiles = cut.cut_image(image, layout, crop) if scale == 1.0 else _scaled_span(image, layout, crop, scale)
    return _adjust_desk(tiles, layout, adjust, scale)


def _adjust_desk(tiles, layout, adjust, scale):
    if adjust is None or adjust.is_identity():
        return tiles
    places = _places(layout)
    return {k: adjust_tile(t, adjust, layout.get(k).ppi * scale, places[k]) for k, t in tiles.items()}


def _scaled_span(image, layout, crop, scale):
    from PIL import Image
    out = {}
    for p in cut.crop_rects(layout, image.size, crop):
        size = (max(1, int(p.size[0] * scale)), max(1, int(p.size[1] * scale)))
        out[p.key] = image.resize(size, Image.BILINEAR, box=p.box)
    return out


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
                cache[slot.path] = _mirror_source(open_image(slot.path), adjust)
            tile = fit_image(cache[slot.path], size, slot.fit, bg, slot.fx, slot.fy)
        else:
            tile = Image.new("RGB", size, bg)
        out[m.key] = tile
    return _adjust_desk(out, layout, adjust, scale)


def tiles_same(image, layout, fit="fill", background="#000000", adjust=None, scale=1.0):
    image = _mirror_source(image, adjust)
    out = {}
    for m in layout.monitors:
        size = (max(1, int(m.px_w * scale)), max(1, int(m.px_h * scale)))
        out[m.key] = fit_image(image, size, fit, parse_color(background))
    return _adjust_desk(out, layout, adjust, scale)


def tiles_pattern(layout, colors, style="linear", angle=90, seed=0, adjust=None, scale=1.0):
    from PIL import Image
    if style == "solid":
        c = parse_color(colors[0] if colors else "#000000")
        out = {m.key: Image.new("RGB", (max(1, int(m.px_w * scale)), max(1, int(m.px_h * scale))), c)
               for m in layout.monitors}
    else:
        canvas = pattern_canvas(layout, colors, style, angle, seed)
        out = cut.cut_image(canvas, layout, cut.Crop()) if scale == 1.0 else _scaled_span(canvas, layout, cut.Crop(), scale)
    return _adjust_desk(out, layout, adjust, scale)


def tiles_color(layout, color1, color2, direction, adjust=None, scale=1.0):
    """Two-colour form kept for older callers."""
    style, angle = _OLD_GRADIENTS.get(direction, ("linear", 90))
    return tiles_pattern(layout, [color1, color2] if style != "solid" else [color1], style, angle, 0, adjust, scale)


def pattern_from_recipe(r):
    """(colors, style, angle, seed) from a set recipe, including older two-colour ones."""
    if r.get("style"):
        return (list(r.get("colors") or ["#1e2a3a", "#5a3a6e"]), r["style"], float(r.get("angle", 90)),
                int(r.get("seed", 0)))
    style, angle = _OLD_GRADIENTS.get(r.get("gradient", "vertical"), ("linear", 90))
    return [r.get("color1", "#1e2a3a"), r.get("color2", "#5a3a6e")], style, angle, 0
