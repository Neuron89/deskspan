"""Calibration grid as a list of drawing primitives in canvas inches.

Nothing here knows about pixels or a UI toolkit. A renderer (Qt in the app, Pillow in
grid_pil.py) maps inches to one monitor's pixels with
    px = (inch - monitor origin) * monitor ppi
so when the layout is right, a line leaving one screen arrives on the next exactly
where a ruler laid across the bezel says it should.

Two layers:
  shared items   the same physical drawing for every monitor: 1 in grid, diagonals, circles
  monitor items  per-screen furniture: edge rulers, identity label, selection frame
The seam markers (diagonals and circles) are built once per session with build_markers()
and then stay put on the canvas while monitors are nudged underneath them.
"""
import math
from dataclasses import dataclass, field

BG = (9, 13, 19)
FINE = (52, 70, 84)
HEAVY = (140, 180, 195)
LABEL = (235, 230, 150)
RULER = (255, 215, 120)
CIRCLE = (205, 205, 205)
WHITE = (240, 240, 240)
INFO = (190, 215, 225)
SELECT = (255, 170, 60)
PALETTE = [
    (225, 80, 80), (70, 200, 220), (220, 200, 70), (215, 90, 215),
    (90, 210, 110), (235, 150, 60), (150, 160, 255), (240, 130, 170),
]
MAX_SEAM_GAP_IN = 6.0   # monitors further apart than this are not treated as neighbours
FAR = 400.0             # diagonals run this far each way; renderers clip


@dataclass
class Line:
    x0: float
    y0: float
    x1: float
    y1: float
    color: tuple
    width: float  # inches


@dataclass
class Circle:
    cx: float
    cy: float
    r: float
    color: tuple
    width: float


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float
    color: tuple
    width: float


@dataclass
class Text:
    cx: float
    cy: float
    text: str
    em: float                 # text height in inches
    color: tuple
    boxed: bool = True        # dark backing box
    clip: tuple = None        # (x, y, w, h) inches to keep the text inside, or None


@dataclass
class Panel:
    """A centred block of text lines with a frame; lines = [(text, em, color)]."""
    cx: float
    cy: float
    lines: list
    clip: tuple = None


@dataclass
class Markers:
    diagonals: list = field(default_factory=list)   # (letter, color, (x0, y0), (x1, y1), (ax, ay))
    circles: list = field(default_factory=list)     # (cx, cy, r)


@dataclass
class Scene:
    shared: list = field(default_factory=list)
    per_monitor: dict = field(default_factory=dict)


def find_seams(layout, max_gap=MAX_SEAM_GAP_IN):
    """Neighbouring monitor pairs: [(key_a, key_b, kind, cx, cy, overlap_in)].

    kind is "side" (a vertical seam, monitors left/right of each other) or "stack".
    (cx, cy) is the middle of the gap, half-way along the edge span both monitors share.
    """
    seams = []
    mons = layout.monitors
    for i, a in enumerate(mons):
        for b in mons[i + 1:]:
            ax, ay, aw, ah = a.box_in
            bx, by, bw, bh = b.box_in
            ylo, yhi = max(ay, by), min(ay + ah, by + bh)
            xlo, xhi = max(ax, bx), min(ax + aw, bx + bw)
            if yhi - ylo > 1.0 and xhi - xlo <= 0.5:      # side by side
                left, right = (a, b) if ax < bx else (b, a)
                gap = right.x_in - (left.x_in + left.w_in)
                if gap <= max_gap:
                    seams.append((a.key, b.key, "side", left.x_in + left.w_in + gap / 2, (ylo + yhi) / 2, yhi - ylo))
            elif xhi - xlo > 1.0 and yhi - ylo <= 0.5:    # stacked
                top, bottom = (a, b) if ay < by else (b, a)
                gap = bottom.y_in - (top.y_in + top.h_in)
                if gap <= max_gap:
                    seams.append((a.key, b.key, "stack", (xlo + xhi) / 2, top.y_in + top.h_in + gap / 2, xhi - xlo))
    return seams


def _through(cx, cy, angle_deg):
    a = math.radians(angle_deg)
    dx, dy = math.cos(a), math.sin(a)
    return (cx - dx * FAR, cy - dy * FAR), (cx + dx * FAR, cy + dy * FAR)


def build_markers(layout):
    """Diagonals and circles that cross every seam of this layout."""
    markers = Markers()
    seams = find_seams(layout)
    angles = {"side": (22.0, -38.0), "stack": (62.0, -52.0)}
    n = 0
    for _, _, kind, cx, cy, overlap in seams:
        r = min(4.0, max(1.5, overlap * 0.35))
        markers.circles.append((cx, cy, r))
        for k, ang in enumerate(angles[kind]):
            # offset the second line a little so the pair does not cross exactly in the gap
            off = (overlap * 0.12) * (1 if k else -1)
            ox, oy = (0.0, off) if kind == "side" else (off, 0.0)
            p0, p1 = _through(cx + ox, cy + oy, ang)
            markers.diagonals.append((chr(ord("A") + n % 26), PALETTE[n % len(PALETTE)], p0, p1, (cx + ox, cy + oy)))
            n += 1
    x0, y0, x1, y1 = layout.bounds()
    if len(layout.monitors) > 1 and x1 > x0 and y1 > y0:
        # two long lines corner to corner so every screen carries at least one
        for (ax, ay), (bx, by) in (((x0, y0), (x1, y1)), ((x0, y1), (x1, y0))):
            ang = math.degrees(math.atan2(by - ay, bx - ax))
            mx, my = (ax + bx) / 2, (ay + by) / 2
            p0, p1 = _through(mx, my, ang)
            markers.diagonals.append((chr(ord("A") + n % 26), PALETTE[n % len(PALETTE)], p0, p1, (mx, my)))
            n += 1
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        markers.circles.append((cx, cy, max(3.0, min(x1 - x0, y1 - y0) * 0.42)))
    return markers


def _ruler(m, items):
    x, y, w, h = m.box_in
    clip = (x, y, w, h)
    for edge in ("top", "bottom", "left", "right"):
        horizontal = edge in ("top", "bottom")
        lo, hi = (x, x + w) if horizontal else (y, y + h)
        k = math.ceil(lo * 2 - 1e-9)
        while k / 2 <= hi + 1e-9:
            v = k / 2
            whole = k % 2 == 0
            ln = 0.34 if whole else 0.18
            if horizontal:
                ya = y if edge == "top" else y + h
                yb = ya + ln if edge == "top" else ya - ln
                items.append(Line(v, ya, v, yb, RULER, 0.035))
                if whole and x + 0.9 < v < x + w - 0.9:
                    ty = y + 0.55 if edge == "top" else y + h - 0.55
                    items.append(Text(v, ty, "%d" % round(v), 0.2, RULER, True, clip))
            else:
                xa = x if edge == "left" else x + w
                xb = xa + ln if edge == "left" else xa - ln
                items.append(Line(xa, v, xb, v, RULER, 0.035))
                if whole and y + 0.9 < v < y + h - 0.9:
                    tx = x + 0.6 if edge == "left" else x + w - 0.6
                    items.append(Text(tx, v, "%d" % round(v), 0.2, RULER, True, clip))
            k += 1


def build_scene(layout, markers, selected=None, note=None):
    """Return the Scene for the current layout. Cheap enough to call on every nudge."""
    scene = Scene()
    x0, y0, x1, y1 = layout.bounds()
    gx0, gy0 = math.floor(x0) - 2, math.floor(y0) - 2
    gx1, gy1 = math.ceil(x1) + 2, math.ceil(y1) + 2

    for i in range(gx0, gx1 + 1):
        heavy = i % 5 == 0
        scene.shared.append(Line(i, gy0, i, gy1, HEAVY if heavy else FINE, 0.05 if heavy else 0.025))
    for j in range(gy0, gy1 + 1):
        heavy = j % 5 == 0
        scene.shared.append(Line(gx0, j, gx1, j, HEAVY if heavy else FINE, 0.05 if heavy else 0.025))

    for cx, cy, r in markers.circles:
        scene.shared.append(Circle(cx, cy, r, CIRCLE, 0.05))
        scene.shared.append(Circle(cx, cy, r / 2, CIRCLE, 0.035))

    for letter, col, p0, p1, anchor in markers.diagonals:
        scene.shared.append(Line(p0[0], p0[1], p1[0], p1[1], col, 0.07))
        length = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        ux, uy = (p1[0] - p0[0]) / length, (p1[1] - p0[1]) / length
        nx, ny = -uy, ux
        # letters every 6 in along the line, both ways from its anchor, set off to one side
        for k in range(-40, 41):
            d = 3.0 + 6.0 * k
            lx, ly = anchor[0] + ux * d + nx * 0.55, anchor[1] + uy * d + ny * 0.55
            if gx0 <= lx <= gx1 and gy0 <= ly <= gy1:
                scene.shared.append(Text(lx, ly, letter, 0.5, col, True, None))

    for m in layout.monitors:
        items = []
        x, y, w, h = m.box_in
        _ruler(m, items)
        is_sel = m.key == selected
        if is_sel:
            items.append(Rect(x, y, w, h, SELECT, 0.09))
        lines = [
            (m.label or m.key, min(1.0, w / 14.0), WHITE),
            ("%d x %d px   %.2f PPI   %.2f x %.2f in   %.1f in diagonal" % (m.px_w, m.px_h, m.ppi, w, h, m.diagonal_in), 0.3, INFO),
            ("top-left at X %.2f  Y %.2f in" % (x, y), 0.3, LABEL),
        ]
        if is_sel:
            lines.append(("SELECTED", 0.34, SELECT))
        if note:
            lines.append((note, 0.24, INFO))
        items.append(Panel(x + w / 2, y + h * 0.3, lines, (x, y, w, h)))
        scene.per_monitor[m.key] = items
    return scene


def items_for(scene, key):
    """Everything one monitor draws, back to front."""
    return list(scene.shared) + list(scene.per_monitor.get(key, []))
