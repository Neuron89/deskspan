"""Library of wallpaper sets: one folder per set under %LOCALAPPDATA%\\DeskSpan\\sets.

A set holds one JPEG per monitor at native resolution, a small preview of the whole
desk and set.json. set.json records the desktop rectangle each file was cut for, how
the set was made (so it can be edited again) and library details: favourite, tags,
when it was last on the desktop.

state.json remembers what is on the desktop now, the recent history (for "previous")
and the shuffle bag (so shuffle plays every set once before repeating).
"""
import datetime
import os
import random
import shutil
from dataclasses import dataclass, field

from . import cut, paths, refit, wallpaper

SET_FILE = "set.json"
PREVIEW_FILE = "preview.jpg"
HISTORY_LIMIT = 50
AUTO_TAG = "auto"
FITTED_NOTE = "Fitted to this screen setup"


@dataclass
class SetInfo:
    name: str
    folder: str
    monitors: list = field(default_factory=list)   # [{"key", "label", "file", "rect", "pixels"}]
    source: str = ""
    profile: str = ""
    created: str = ""
    source_url: str = ""          # page the image came from (for credit), when known
    source_size: tuple = None     # (w, h) of the source image
    kind: str = "span"            # span | each | same | color
    favorite: bool = False
    tags: list = field(default_factory=list)
    last_used: str = ""
    source_path: str = ""         # full path of the source image, for editing the set again
    recipe: dict = field(default_factory=dict)   # how it was made: crop, adjust, slots, colours

    @property
    def preview(self):
        return os.path.join(self.folder, PREVIEW_FILE)

    def wanted(self):
        """[(rect, absolute file)] for wallpaper.apply_files."""
        return [(tuple(m["rect"]), os.path.join(self.folder, m["file"])) for m in self.monitors]

    def complete(self):
        return bool(self.monitors) and all(os.path.isfile(f) for _, f in self.wanted())

    def signature(self):
        return sorted(tuple(m["rect"]) for m in self.monitors)

    def fits(self, rects):
        """True when every monitor of this set is attached with exactly its rectangle."""
        return set(map(tuple, self.signature())) <= set(map(tuple, rects))

    def editable(self):
        """Can the set be opened again in the editor (its sources still exist)?"""
        if self.kind == "color":
            return True
        if self.kind == "each":
            return any(s.get("path") and os.path.isfile(s["path"]) for s in (self.recipe.get("slots") or {}).values())
        return bool(self.source_path) and os.path.isfile(self.source_path)


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _unique_folder(name, exclude=None):
    base = paths.safe_name(name, "set")
    root = paths.sets_dir()
    candidate, n = base, 2
    while os.path.exists(os.path.join(root, candidate)) and candidate != exclude:
        candidate = "%s (%d)" % (base, n)
        n += 1
    return candidate


def create_set(name, tiles, layout, crop=None, source="", source_url="", source_size=None,
               kind="span", source_path="", recipe=None, tags=None, favorite=False, replace=None):
    """Save tiles as a new set and return its SetInfo.

    replace: name of an existing set this one replaces (editing); its library details
    (favourite, tags, history position) are kept and its old files removed.
    """
    kept = load_set(replace) if replace else None
    if kept:
        tags = kept.tags if tags is None else tags
        favorite = kept.favorite or favorite
    folder_name = _unique_folder(name)
    folder = os.path.join(paths.sets_dir(), folder_name)
    files = cut.save_tiles(tiles, folder)
    cut.make_preview(tiles, layout).save(os.path.join(folder, PREVIEW_FILE), quality=88)
    recipe = dict(recipe or {})
    if crop is not None and "crop" not in recipe:
        recipe["crop"] = {"zoom": crop.zoom, "fx": crop.fx, "fy": crop.fy}
    info = SetInfo(
        name=folder_name, folder=folder, source=os.path.basename(source or source_path or ""), profile=layout.name,
        created=_now(), source_url=source_url or "", source_size=tuple(source_size) if source_size else None,
        monitors=[{"key": m.key, "label": m.label, "file": files[m.key], "rect": list(m.rect),
                   "pixels": [m.px_w, m.px_h]} for m in layout.monitors if m.key in files],
        kind=kind, favorite=bool(favorite), tags=sorted(set(tags or [])), source_path=source_path or "",
        recipe=recipe,
    )
    _write(info)
    if kept:
        # the new set is safely written: now drop the old one and take over its name
        delete_set(replace, forget=False)
        wanted = paths.safe_name(name, "set")
        if info.name != wanted and not os.path.exists(os.path.join(paths.sets_dir(), wanted)):
            new_folder = os.path.join(paths.sets_dir(), wanted)
            os.replace(info.folder, new_folder)
            info.name, info.folder = wanted, new_folder
            _write(info)
        _rename_in_state(replace, info.name)
    return info


def _write(info):
    data = {"name": info.name, "created": info.created, "source": info.source, "profile": info.profile,
            "kind": info.kind, "favorite": info.favorite, "tags": list(info.tags), "monitors": info.monitors}
    for key, value in (("source_url", info.source_url), ("source_path", info.source_path),
                       ("last_used", info.last_used), ("recipe", info.recipe)):
        if value:
            data[key] = value
    if info.source_size:
        data["source_resolution"] = list(info.source_size)
    if info.recipe.get("crop"):
        data["crop"] = info.recipe["crop"]      # older readers look here
    paths.write_json(os.path.join(info.folder, SET_FILE), data)


def load_set(name):
    if not name:
        return None
    folder = os.path.join(paths.sets_dir(), name)
    data = paths.read_json(os.path.join(folder, SET_FILE))
    if not isinstance(data, dict) or not isinstance(data.get("monitors"), list):
        return None
    recipe = data.get("recipe") if isinstance(data.get("recipe"), dict) else {}
    if not recipe and isinstance(data.get("crop"), dict):
        recipe = {"crop": data["crop"]}
    tags = data.get("tags") if isinstance(data.get("tags"), list) else []
    return SetInfo(name=name, folder=folder, monitors=data["monitors"], source=data.get("source", ""),
                   profile=data.get("profile", ""), created=data.get("created", ""),
                   source_url=str(data.get("source_url") or ""),
                   source_size=tuple(data["source_resolution"]) if data.get("source_resolution") else None,
                   kind=str(data.get("kind") or "span"), favorite=bool(data.get("favorite", False)),
                   tags=[str(t) for t in tags], last_used=str(data.get("last_used") or ""),
                   source_path=str(data.get("source_path") or ""), recipe=recipe)


def list_sets():
    out = []
    root = paths.sets_dir()
    for name in sorted(os.listdir(root), key=str.lower):
        if os.path.isdir(os.path.join(root, name)):
            info = load_set(name)
            if info and info.complete():
                out.append(info)
    return out


def all_tags(sets=None):
    tags = set()
    for s in (list_sets() if sets is None else sets):
        tags.update(s.tags)
    return sorted(tags, key=str.lower)


def delete_set(name, forget=True):
    folder = os.path.join(paths.sets_dir(), name)
    # only ever remove a folder that is one of ours
    if os.path.isfile(os.path.join(folder, SET_FILE)):
        shutil.rmtree(folder, ignore_errors=True)
    if forget:
        _rename_in_state(name, None)


def update_set(name, **changes):
    """Change library details of a set: favorite, tags, last_used."""
    info = load_set(name)
    if info is None:
        return None
    for key, value in changes.items():
        if key == "tags":
            value = sorted({str(t).strip() for t in value if str(t).strip()}, key=str.lower)
        setattr(info, key, value)
    _write(info)
    return info


def rename_set(old, new):
    """Rename a set (its folder). Returns the new name actually used."""
    info = load_set(old)
    if info is None:
        raise ValueError("no set called '%s'" % old)
    target = _unique_folder(new, exclude=old)
    if target == old:
        return old
    new_folder = os.path.join(paths.sets_dir(), target)
    os.replace(info.folder, new_folder)
    info.name, info.folder = target, new_folder
    _write(info)
    _rename_in_state(old, target)
    # the files on the desktop moved with the folder: put the set back if it was showing
    if current_set() == target:
        try:
            put_on_desktop(info)
        except wallpaper.WallpaperError:
            pass
    return target


# ---------------------------------------------------------------- filtering and sorting

def matches(info, source):
    """Is a set part of a rotation source: all | favorites | tag:<name> | untagged."""
    if not source or source == "all":
        return True
    if source == "favorites":
        return info.favorite
    if source == "untagged":
        return not info.tags
    if source.startswith("tag:"):
        return source[4:] in info.tags
    return True


def filter_sets(sets, source="all", text=""):
    text = (text or "").strip().lower()
    out = []
    for s in sets:
        if not matches(s, source):
            continue
        if text and text not in " ".join([s.name, s.source, s.source_url, " ".join(s.tags)]).lower():
            continue
        out.append(s)
    return out


SORTS = [("name", "Name"), ("newest", "Newest first"), ("used", "Recently on desktop"), ("favorites", "Favourites first")]


def sort_sets(sets, key="name"):
    if key == "newest":
        return sorted(sets, key=lambda s: s.created, reverse=True)
    if key == "used":
        return sorted(sets, key=lambda s: s.last_used, reverse=True)
    if key == "favorites":
        return sorted(sets, key=lambda s: (not s.favorite, s.name.lower()))
    return sorted(sets, key=lambda s: s.name.lower())


# ---------------------------------------------------------------- state: current, history, shuffle bag

def _state():
    data = paths.read_json(paths.state_path(), {}) or {}
    return data if isinstance(data, dict) else {}


def _save_state(state):
    paths.write_json(paths.state_path(), state)


def current_set():
    return _state().get("current", "")


def history():
    h = _state().get("history")
    return list(h) if isinstance(h, list) else []


def _rename_in_state(old, new):
    state = _state()
    changed = False
    if state.get("current") == old:
        state["current"] = new or ""
        changed = True
    for key in ("history", "bag"):
        items = state.get(key)
        if isinstance(items, list) and old in items:
            state[key] = [new if x == old else x for x in items if new or x != old]
            changed = True
    if changed:
        _save_state(state)


def _remember(name, push=True):
    state = _state()
    state["current"] = name
    if push:
        h = [x for x in (state.get("history") or []) if x != name]
        h.append(name)
        state["history"] = h[-HISTORY_LIMIT:]
    _save_state(state)
    info = load_set(name)
    if info:
        info.last_used = _now()
        _write(info)


def _live_rects():
    try:
        return wallpaper.live_rects()
    except Exception:
        return None


def covers(info, rects):
    """Would the set's own images reach every attached monitor (rects)?"""
    pairs, unmatched = wallpaper.match_files([(None, tuple(r)) for r in rects], info.wanted())
    return bool(pairs) and not unmatched


def _fitted(info, layout=None):
    """[(rect, file)] of the set fitted to the monitors attached now."""
    if layout is None:
        from . import manager
        layout, _ = manager.current_layout()
    try:
        return refit.fitted_files(info, layout)
    except (OSError, ValueError) as e:
        raise wallpaper.WallpaperError("could not fit '%s' to these monitors: %s" % (info.name, e))


def put_on_desktop(info, layout=None, rects=None):
    """Show a set: its own images when they match the monitors attached now, otherwise a
    copy fitted to these monitors (made once, then kept). Returns report lines; the last
    one is FITTED_NOTE when the set was fitted."""
    rects = _live_rects() if rects is None else rects
    if not rects or covers(info, rects):
        return wallpaper.apply_files(info.wanted())
    if layout is not None and sorted(tuple(m.rect) for m in layout.monitors) != sorted(map(tuple, rects)):
        layout = None            # a layout for other monitors than these: detect the real one
    return wallpaper.apply_files(_fitted(info, layout)) + [FITTED_NOTE]


def was_fitted(report):
    return bool(report) and report[-1] == FITTED_NOTE


def apply_set(name, push=True, layout=None):
    """Put a set on the desktop (all monitors in one go). Returns report lines.

    A set made for other monitors is fitted to the ones attached now (see refit.py)."""
    info = load_set(name)
    if info is None or not info.complete():
        raise wallpaper.WallpaperError("set '%s' is missing or incomplete" % name)
    report = put_on_desktop(info, layout)
    _remember(name, push)
    return report


def previous():
    """Go back to the set that was on the desktop before this one. Returns (name, report)."""
    state = _state()
    h = [x for x in (state.get("history") or []) if load_set(x)]
    current = state.get("current", "")
    if h and h[-1] == current:
        h.pop()
    while h:
        name = h.pop()
        try:
            report = apply_set(name, push=False)
        except wallpaper.WallpaperError:
            continue
        state = _state()
        state["history"] = h + [name]
        _save_state(state)
        return name, report
    raise wallpaper.WallpaperError("there is no earlier wallpaper to go back to")


def next_name(names, current):
    """The name after current in the list, wrapping; the first one if current is unknown."""
    if not names:
        return None
    try:
        return names[(names.index(current) + 1) % len(names)]
    except ValueError:
        return names[0]


def shuffle_pick(names, current, bag, rng=random):
    """Draw from a shuffle bag so every set is shown once before any repeats.

    Returns (name, new bag). The bag is refilled (without the current set first) when empty."""
    names = list(names)
    bag = [n for n in (bag or []) if n in names]
    if not bag:
        bag = [n for n in names if n != current] or names[:]
        rng.shuffle(bag)
    return bag[0], bag[1:]


def candidates(source="all", rects=None):
    """Names of the sets a rotation may use, in name order.

    Sets made for other monitors are included: they are fitted when applied. rects is
    accepted for older callers and not used."""
    sets = filter_sets(list_sets(), source)
    return [s.name for s in sort_sets(sets, "name")]


def rotate(source="all", order="sequence", rects=None, rng=random, layout=None):
    """Apply the next set from a source. Returns (name, report)."""
    names = candidates(source, rects)
    if not names:
        raise wallpaper.WallpaperError("no wallpapers to rotate through%s" % (
            "" if source in ("", "all") else " in '%s'" % source_label(source)))
    state = _state()
    current = state.get("current", "")
    last_error = None
    for _ in range(len(names)):
        if order == "shuffle":
            current, bag = shuffle_pick(names, current, state.get("bag"), rng)
            state["bag"] = bag
            _save_state(state)
        else:
            current = next_name(names, current)
        try:
            return current, apply_set(current, layout=layout)
        except wallpaper.WallpaperError as e:  # a set that cannot be shown: try the next
            last_error = e
            state = _state()
    raise last_error


def source_label(source):
    if not source or source == "all":
        return "All wallpapers"
    if source == "favorites":
        return "Favourites"
    if source == "untagged":
        return "Untagged"
    if source == "wallhaven":
        return "New from Wallhaven"
    if source == "bing":
        return "Bing image of the day"
    if source == "apod":
        return "NASA picture of the day"
    if source == "wikimedia":
        return "Wikimedia Commons picture of the day"
    if source.startswith("tag:"):
        return "Tag: " + source[4:]
    return source


def prune_auto(keep, tag=AUTO_TAG):
    """Delete the oldest automatic sets (tag 'auto' or 'daily') beyond `keep`; favourites are never removed."""
    current = current_set()
    auto = sorted((s for s in list_sets() if tag in s.tags and not s.favorite and s.name != current),
                  key=lambda s: (s.created, s.name))
    removed = []
    for s in auto[:max(0, len(auto) - max(1, int(keep)))]:
        delete_set(s.name)
        removed.append(s.name)
    return removed


def log_run(text):
    try:
        with open(paths.log_path(), "w", encoding="utf-8") as f:
            f.write("%s %s\n" % (_now(), text))
    except OSError:
        pass
