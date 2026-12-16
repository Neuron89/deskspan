"""Fitting a set to monitors it was not made for (another desk, a monitor added or swapped).

A set is cut for the monitors it was made on. When those are not the ones attached now,
the set is made again for the current layout, the same way the Create tab makes it:

  span    the source image is laid over the current desk at physical scale (cover, centred
          as recorded) and cut again
  same    the source image is fitted to every current monitor with the recorded fit
  each    each monitor's image is fitted again; a monitor the set had no slot for gets
          the image of the monitor that was in the most similar place
  color   the pattern is generated again across the current desk

When the source images are gone, the set's own per-monitor images are used instead:
each current monitor gets the tile from the most similar place, cropped to cover its
screen (never stretched, never with bars).

The fitted images are kept in the set's folder under fitted/, one folder per monitor
arrangement, so rotating back to the set later is instant.
"""
import hashlib
import json
import os
import shutil

from . import compose, cut

FITTED_DIR = "fitted"
KEEP_FITTED = 3          # arrangements remembered per set


def layout_key(layout):
    """Short id of a monitor arrangement: rectangles, pixels and physical placement."""
    lay = layout.normalised()
    parts = sorted([list(m.rect), m.px_w, m.px_h, round(m.ppi, 2), round(m.x_in, 2), round(m.y_in, 2)]
                   for m in lay.monitors)
    return hashlib.sha1(json.dumps(parts).encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- where monitors sit

def _fractions(boxes):
    """Horizontal centre of each (left, right) box as a fraction of the whole row (0 left .. 1 right)."""
    if not boxes:
        return []
    lo, hi = min(b[0] for b in boxes), max(b[1] for b in boxes)
    if hi - lo <= 0:
        return [0.5 for _ in boxes]
    return [((b[0] + b[1]) / 2 - lo) / (hi - lo) for b in boxes]


def nearest_old(old_rects, layout):
    """{new monitor key: index of the old monitor that sat in the most similar place}."""
    old = _fractions([(r[0], r[2]) for r in old_rects])
    new = _fractions([(m.x_in, m.x_in + m.w_in) for m in layout.monitors])
    out = {}
    for m, f in zip(layout.monitors, new):
        out[m.key] = min(range(len(old)), key=lambda i: (abs(old[i] - f), i)) if old else None
    return out


# ---------------------------------------------------------------- making the tiles

def _adjust(recipe):
    a = compose.Adjust.from_dict(recipe.get("adjust"))
    return None if a.is_identity() else a


def _crop(recipe):
    c = recipe.get("crop") or {}
    try:
        return cut.Crop(float(c.get("zoom", 1)), float(c.get("fx", .5)), float(c.get("fy", .5)))
    except (TypeError, ValueError):
        return cut.Crop()


def _usable(path):
    return bool(path) and os.path.isfile(path)


def _each_slots(info, layout):
    """Slots for the current monitors from an 'each' set, or None when none of its images exist."""
    saved = {k: compose.Slot.from_dict(v) for k, v in (info.recipe.get("slots") or {}).items()}
    saved = {k: s for k, s in saved.items() if _usable(s.path)}
    if not saved:
        return None
    old_keys = [m.get("key") for m in info.monitors]
    near = nearest_old([m["rect"] for m in info.monitors], layout)
    slots = {}
    for m in layout.monitors:
        if m.key in saved:
            slots[m.key] = saved[m.key]
            continue
        i = near.get(m.key)
        pick = saved.get(old_keys[i]) if i is not None else None
        slots[m.key] = pick or next(iter(saved.values()))
    return slots


def from_recipe(info, layout):
    """Tiles made again from how the set was made, or None when its sources are gone."""
    r = info.recipe or {}
    if info.kind == "color":
        colors, style, angle, seed = compose.pattern_from_recipe(r)
        return compose.tiles_pattern(layout, colors, style, angle, seed, _adjust(r))
    if info.kind == "each":
        slots = _each_slots(info, layout)
        return compose.tiles_each(slots, layout, _adjust(r)) if slots else None
    if not _usable(info.source_path):
        return None
    image = cut.open_image(info.source_path)
    if info.kind == "same":
        return compose.tiles_same(image, layout, r.get("fit", "fill"), r.get("background", "#000000"), _adjust(r))
    return compose.tiles_span(image, layout, _crop(r), _adjust(r))


def from_tiles(info, layout):
    """Tiles cropped from the set's own images: each monitor gets the one from the most similar place."""
    files = [os.path.join(info.folder, m["file"]) for m in info.monitors]
    near = nearest_old([m["rect"] for m in info.monitors], layout)
    cache, out = {}, {}
    for m in layout.monitors:
        i = near.get(m.key)
        if i is None:
            raise ValueError("the set has no images")
        if i not in cache:
            cache[i] = cut.open_image(files[i])
        out[m.key] = compose.fit_image(cache[i], (m.px_w, m.px_h), "fill")
    return out


def fitted_tiles(info, layout):
    return from_recipe(info, layout) or from_tiles(info, layout)


# ---------------------------------------------------------------- on disk

def fitted_files(info, layout):
    """[(rect, file)] of the set fitted to this layout, making the images if needed."""
    if not layout or not layout.monitors:
        raise ValueError("no monitors found")
    root = os.path.join(info.folder, FITTED_DIR)
    folder = os.path.join(root, layout_key(layout))
    wanted = [(tuple(m.rect), os.path.join(folder, "%s.jpg" % m.key)) for m in layout.monitors]
    if all(os.path.isfile(f) for _, f in wanted):
        os.utime(folder, None)
        return wanted
    tiles = fitted_tiles(info, layout)
    tmp = folder + ".part"
    shutil.rmtree(tmp, ignore_errors=True)
    cut.save_tiles(tiles, tmp)
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(tmp, folder)
    _prune(root)
    return wanted


def _prune(root, keep=KEEP_FITTED):
    try:
        folders = sorted((os.path.join(root, f) for f in os.listdir(root)), key=os.path.getmtime, reverse=True)
    except OSError:
        return
    for f in folders[keep:]:
        shutil.rmtree(f, ignore_errors=True)
