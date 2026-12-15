"""Pillow renderer for the calibration grid (files, tests and previews).

The live calibration screens use the Qt renderer in ui/grid_painter.py; both draw the
same primitives from grid.py.
"""
import os

from . import grid

_FONT_FILES = ("arialbd.ttf", "segoeuib.ttf", "arial.ttf")
_fonts = {}


def _font(px):
    from PIL import ImageFont
    px = max(6, int(round(px)))
    if px not in _fonts:
        font = None
        windir = os.environ.get("WINDIR", r"C:\Windows")
        for fn in _FONT_FILES:
            try:
                font = ImageFont.truetype(os.path.join(windir, "Fonts", fn), px)
                break
            except OSError:
                continue
        _fonts[px] = font or ImageFont.load_default()
    return _fonts[px]


def render(items, origin_in, px_per_in, size_px):
    """Draw primitives onto a new image. origin_in is the canvas point at pixel (0, 0)."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", size_px, grid.BG)
    d = ImageDraw.Draw(img)
    ox, oy = origin_in
    s = px_per_in

    def X(v):
        return (v - ox) * s

    def Y(v):
        return (v - oy) * s

    def W(v):
        return max(1, int(round(v * s)))

    def clamp_box(x0, y0, bw, bh, clip):
        if clip:
            cx0, cy0 = X(clip[0]) + 2, Y(clip[1]) + 2
            cx1, cy1 = X(clip[0] + clip[2]) - 2, Y(clip[1] + clip[3]) - 2
            x0 = min(max(x0, cx0), max(cx0, cx1 - bw))
            y0 = min(max(y0, cy0), max(cy0, cy1 - bh))
        return x0, y0

    def text(t):
        f = _font(t.em * s)
        l, tp, r, b = d.textbbox((0, 0), t.text, font=f)
        tw, th = r - l, b - tp
        pad = 0.06 * s if t.boxed else 0
        x0, y0 = clamp_box(X(t.cx) - tw / 2 - pad, Y(t.cy) - th / 2 - pad, tw + 2 * pad, th + 2 * pad, t.clip)
        if t.boxed:
            d.rectangle([x0, y0, x0 + tw + 2 * pad, y0 + th + 2 * pad], fill=(0, 0, 0))
        d.text((x0 + pad - l, y0 + pad - tp), t.text, font=f, fill=t.color)

    for it in items:
        if isinstance(it, grid.Line):
            d.line([X(it.x0), Y(it.y0), X(it.x1), Y(it.y1)], fill=it.color, width=W(it.width))
        elif isinstance(it, grid.Circle):
            d.ellipse([X(it.cx - it.r), Y(it.cy - it.r), X(it.cx + it.r), Y(it.cy + it.r)], outline=it.color, width=W(it.width))
        elif isinstance(it, grid.Rect):
            wd = W(it.width)
            d.rectangle([X(it.x), Y(it.y), X(it.x + it.w) - 1, Y(it.y + it.h) - 1], outline=it.color, width=wd)
        elif isinstance(it, grid.Text):
            text(it)
        elif isinstance(it, grid.Panel):
            sizes = []
            for s_, em, _ in it.lines:
                l, tp, r, b = d.textbbox((0, 0), s_, font=_font(em * s))
                sizes.append((r - l, em * s * 1.25))
            pad = 0.2 * s
            bw = max(w for w, _ in sizes) + 2 * pad
            bh = sum(h for _, h in sizes) + 2 * pad
            x0, y0 = clamp_box(X(it.cx) - bw / 2, Y(it.cy) - bh / 2, bw, bh, it.clip)
            d.rectangle([x0, y0, x0 + bw, y0 + bh], fill=(0, 0, 0), outline=grid.HEAVY, width=W(0.03))
            ty = y0 + pad
            for (s_, em, col), (tw, lh) in zip(it.lines, sizes):
                f = _font(em * s)
                l, tp, r, b = d.textbbox((0, 0), s_, font=f)
                d.text((x0 + (bw - tw) / 2 - l, ty + (lh - (b - tp)) / 2 - tp), s_, font=f, fill=col)
                ty += lh
    return img


def render_monitor(scene, monitor):
    """The grid exactly as one monitor shows it, at its native resolution."""
    return render(grid.items_for(scene, monitor.key), (monitor.x_in, monitor.y_in), monitor.ppi, (monitor.px_w, monitor.px_h))


def render_canvas(scene, layout, px_per_in=40):
    """The whole desk in one picture (every monitor's furniture included)."""
    x0, y0, x1, y1 = layout.bounds()
    items = list(scene.shared)
    for m in layout.monitors:
        items.append(grid.Rect(m.x_in, m.y_in, m.w_in, m.h_in, grid.WHITE, 0.04))
        items.extend(scene.per_monitor.get(m.key, []))
    size = (max(1, int(round((x1 - x0) * px_per_in))), max(1, int(round((y1 - y0) * px_per_in))))
    return render(items, (x0, y0), px_per_in, size)
