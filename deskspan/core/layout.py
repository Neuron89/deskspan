"""Physical layout model.

The desk is one flat canvas measured in inches (origin top-left, X right, Y down).
Each monitor sits on it at its true physical size: width_in = pixels / ppi.
Only positions, gaps and pixel density matter; there is no perspective correction.
"""
import copy
import math
import os
from dataclasses import dataclass, field

from . import paths

DEFAULT_PPI = 96.0
DEFAULT_GAP_IN = 0.6  # starting guess for the bezel gap between neighbouring screens
PROFILE_VERSION = 1


def ppi_from_diagonal(px_w, px_h, diagonal_in):
    """Pixels per inch of a panel from its resolution and viewable diagonal."""
    if diagonal_in <= 0:
        raise ValueError("diagonal must be positive")
    return math.hypot(px_w, px_h) / diagonal_in


def ppi_from_size_mm(px_w, px_h, width_mm, height_mm):
    """Pixels per inch from a physical size in millimetres (EDID). Averages both axes."""
    if width_mm <= 0 or height_mm <= 0:
        raise ValueError("size must be positive")
    return (px_w / (width_mm / 25.4) + px_h / (height_mm / 25.4)) / 2.0


@dataclass
class Monitor:
    key: str
    px_w: int
    px_h: int
    ppi: float = DEFAULT_PPI
    x_in: float = 0.0
    y_in: float = 0.0
    label: str = ""
    rect: tuple = (0, 0, 0, 0)       # Windows desktop rectangle in true pixels: left, top, right, bottom
    device: str = ""                 # e.g. \\.\DISPLAY1
    device_path: str = ""            # monitor interface path, when known
    model: str = ""
    primary: bool = False
    ppi_source: str = "default"      # edid | diagonal | user | default
    edid_mm: tuple = None            # (width_mm, height_mm) as reported by the panel, already orientation-corrected

    @property
    def w_in(self):
        return self.px_w / self.ppi

    @property
    def h_in(self):
        return self.px_h / self.ppi

    @property
    def rect_ppi(self):
        """Desktop-coordinate units per inch.

        On Windows the desktop rectangle is in real pixels, so this is just ppi. On a Mac
        the rectangle is in points (a Retina screen has 2 pixels per point), so it is
        ppi divided by the backing scale."""
        rw = self.rect[2] - self.rect[0]
        return self.ppi * rw / self.px_w if rw > 0 and self.px_w > 0 else self.ppi

    @property
    def diagonal_in(self):
        return math.hypot(self.px_w, self.px_h) / self.ppi

    @property
    def box_in(self):
        """(x, y, w, h) in canvas inches."""
        return (self.x_in, self.y_in, self.w_in, self.h_in)

    def to_dict(self):
        d = {
            "key": self.key,
            "label": self.label,
            "pixels": [self.px_w, self.px_h],
            "ppi": round(self.ppi, 4),
            "x_in": round(self.x_in, 4),
            "y_in": round(self.y_in, 4),
            "windows_rect_px": list(self.rect),
            "device": self.device,
            "model": self.model,
            "primary": self.primary,
            "ppi_source": self.ppi_source,
        }
        if self.edid_mm:
            d["edid_mm"] = list(self.edid_mm)
        return d

    @classmethod
    def from_dict(cls, d, key=None):
        pw, ph = d["pixels"]
        rect = tuple(d.get("windows_rect_px") or (0, 0, pw, ph))
        return cls(
            key=str(d.get("key") or key or "monitor"),
            px_w=int(pw), px_h=int(ph),
            ppi=float(d.get("ppi") or DEFAULT_PPI),
            x_in=float(d.get("x_in", 0.0)), y_in=float(d.get("y_in", 0.0)),
            label=str(d.get("label") or key or ""),
            rect=tuple(int(v) for v in rect),
            device=str(d.get("device", "")),
            model=str(d.get("model", "")),
            primary=bool(d.get("primary", False)),
            ppi_source=str(d.get("ppi_source", "user")),
            edid_mm=tuple(d["edid_mm"]) if d.get("edid_mm") else None,
        )


@dataclass
class Layout:
    monitors: list = field(default_factory=list)
    name: str = ""

    def copy(self):
        return copy.deepcopy(self)

    def get(self, key):
        for m in self.monitors:
            if m.key == key:
                return m
        raise KeyError(key)

    def bounds(self):
        """(x0, y0, x1, y1) in inches around every monitor."""
        if not self.monitors:
            return (0.0, 0.0, 0.0, 0.0)
        return (
            min(m.x_in for m in self.monitors),
            min(m.y_in for m in self.monitors),
            max(m.x_in + m.w_in for m in self.monitors),
            max(m.y_in + m.h_in for m in self.monitors),
        )

    def canvas_size(self):
        x0, y0, x1, y1 = self.bounds()
        return (x1 - x0, y1 - y0)

    def normalise(self):
        """Shift everything so the canvas origin is the top-left of the bounding box."""
        x0, y0, _, _ = self.bounds()
        for m in self.monitors:
            m.x_in -= x0
            m.y_in -= y0
        return self

    def normalised(self):
        return self.copy().normalise()

    def signature(self):
        """What identifies the monitor arrangement this layout was made for."""
        return sorted((tuple(m.rect), m.px_w, m.px_h) for m in self.monitors)

    def matches(self, other):
        return self.signature() == other.signature()

    def to_dict(self):
        lay = self.normalised()
        w, h = lay.canvas_size()
        return {
            "app": "DeskSpan",
            "version": PROFILE_VERSION,
            "name": self.name,
            "units": "inches; canvas origin is top-left, X to the right, Y downward",
            "canvas_in": [round(w, 4), round(h, 4)],
            "monitors": [m.to_dict() for m in lay.monitors],
        }

    @classmethod
    def from_dict(cls, d):
        mons = d.get("monitors")
        if isinstance(mons, dict):  # also accept {key: {...}} keyed files
            monitors = [Monitor.from_dict(v, key=k) for k, v in mons.items()]
        elif isinstance(mons, list):
            monitors = [Monitor.from_dict(v, key="m%d" % (i + 1)) for i, v in enumerate(mons)]
        else:
            raise ValueError("layout has no monitors")
        if not monitors:
            raise ValueError("layout has no monitors")
        return cls(monitors=monitors, name=str(d.get("name", "")))


# ---------------------------------------------------------------- seeding

def _overlap(a0, a1, b0, b1):
    lo, hi = max(a0, b0), min(a1, b1)
    return (lo, hi) if hi > lo else None


ALIGN_TOLERANCE_PX = 40  # edges this close in the Windows arrangement are meant to line up


def _along(p_pos, p_len, p_lo, p_hi, p_ppi, m_len, m_lo, m_hi, m_ppi, mid):
    """Position of monitor m along an edge it shares with placed monitor p (inches).

    If the user lined up the near or far edges in Windows, line them up physically;
    otherwise make the middle of the shared pixel span the same physical point on both.
    """
    if abs(m_lo - p_lo) <= ALIGN_TOLERANCE_PX:
        return p_pos + (m_lo - p_lo) / p_ppi
    if abs(m_hi - p_hi) <= ALIGN_TOLERANCE_PX:
        return p_pos + p_len + (m_hi - p_hi) / p_ppi - m_len
    return p_pos + (mid - p_lo) / p_ppi - (mid - m_lo) / m_ppi


def seed_from_windows(layout, gap_in=DEFAULT_GAP_IN):
    """Place monitors on the inch canvas from the system's display arrangement (in place).

    Windows arranges monitors in pixels, so sizes do not agree across densities.
    Start from the primary (or first) monitor and attach each neighbour that
    shares an edge: put it gap_in away across the edge and slide it along the edge
    so that the middle of the shared pixel span is at the same physical place on both.
    Monitors that touch nothing are placed from their pixel offset at the mean density.
    """
    mons = layout.monitors
    if not mons:
        return layout
    start = next((m for m in mons if m.primary), mons[0])
    start.x_in, start.y_in = 0.0, 0.0
    placed = [start]
    todo = [m for m in mons if m is not start]
    while todo:
        best = None
        for p in placed:
            pl, pt, pr, pb = p.rect
            for m in todo:
                ml, mt, mr, mb = m.rect
                for side, touching, span in (
                    ("right", ml == pr, _overlap(pt, pb, mt, mb)),
                    ("left", mr == pl, _overlap(pt, pb, mt, mb)),
                    ("below", mt == pb, _overlap(pl, pr, ml, mr)),
                    ("above", mb == pt, _overlap(pl, pr, ml, mr)),
                ):
                    if touching and span and (best is None or span[1] - span[0] > best[3][1] - best[3][0]):
                        best = (p, m, side, span)
        if best is None:
            mean_ppi = sum(p.rect_ppi for p in mons) / len(mons)
            for m in todo:
                m.x_in = start.x_in + (m.rect[0] - start.rect[0]) / mean_ppi
                m.y_in = start.y_in + (m.rect[1] - start.rect[1]) / mean_ppi
            break
        p, m, side, span = best
        mid = (span[0] + span[1]) / 2.0
        if side in ("right", "left"):
            m.y_in = _along(p.y_in, p.h_in, p.rect[1], p.rect[3], p.rect_ppi, m.h_in, m.rect[1], m.rect[3], m.rect_ppi, mid)
            m.x_in = p.x_in + p.w_in + gap_in if side == "right" else p.x_in - gap_in - m.w_in
        else:
            m.x_in = _along(p.x_in, p.w_in, p.rect[0], p.rect[2], p.rect_ppi, m.w_in, m.rect[0], m.rect[2], m.rect_ppi, mid)
            m.y_in = p.y_in + p.h_in + gap_in if side == "below" else p.y_in - gap_in - m.h_in
        placed.append(m)
        todo.remove(m)
    return layout.normalise()


def carry_over(detected, saved):
    """Copy calibrated ppi and positions from a saved layout onto freshly detected monitors.

    Monitors are paired by Windows rectangle and resolution. Returns True when every
    detected monitor found its partner.
    """
    by_sig = {(tuple(m.rect), m.px_w, m.px_h): m for m in saved.monitors}
    hits = 0
    for m in detected.monitors:
        s = by_sig.get((tuple(m.rect), m.px_w, m.px_h))
        if s is None:
            continue
        m.ppi, m.x_in, m.y_in, m.ppi_source = s.ppi, s.x_in, s.y_in, s.ppi_source
        if s.label:
            m.label = s.label
        hits += 1
    return hits == len(detected.monitors) and hits == len(saved.monitors)


# ---------------------------------------------------------------- profiles

def profile_path(name):
    return os.path.join(paths.profiles_dir(), paths.safe_name(name) + ".json")


def save_profile(layout, name=None):
    if name:
        layout.name = name
    if not layout.name:
        raise ValueError("profile needs a name")
    path = profile_path(layout.name)
    paths.write_json(path, layout.to_dict())
    return path


def free_profile_name(base="My desk"):
    """A profile name not in use yet: "My desk", then "My desk 2", ..."""
    taken = {n.lower() for n in list_profiles()}
    name, n = base, 1
    while name.lower() in taken:
        n += 1
        name = "%s %d" % (base, n)
    return name


def load_layout_file(path):
    data = paths.read_json(path)
    if not isinstance(data, dict):
        raise ValueError("not a layout file: %s" % path)
    lay = Layout.from_dict(data)
    if not lay.name:
        lay.name = os.path.splitext(os.path.basename(path))[0]
    return lay


def load_profile(name):
    return load_layout_file(profile_path(name))


def list_profiles():
    names = []
    for fn in sorted(os.listdir(paths.profiles_dir()), key=str.lower):
        if fn.lower().endswith(".json"):
            names.append(os.path.splitext(fn)[0])
    return names


def delete_profile(name):
    try:
        os.remove(profile_path(name))
    except OSError:
        pass
