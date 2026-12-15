"""Library of cut sets: one folder per set under %LOCALAPPDATA%\\DeskSpan\\sets.

A set holds one JPEG per monitor at native resolution, a small preview of the whole
desk and set.json, which records the desktop rectangle each file was cut for.
"""
import datetime
import os
import shutil
from dataclasses import dataclass, field

from . import cut, paths, wallpaper

SET_FILE = "set.json"
PREVIEW_FILE = "preview.jpg"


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

    @property
    def preview(self):
        return os.path.join(self.folder, PREVIEW_FILE)

    def wanted(self):
        """[(rect, absolute file)] for wallpaper.apply_files."""
        return [(tuple(m["rect"]), os.path.join(self.folder, m["file"])) for m in self.monitors]

    def complete(self):
        return bool(self.monitors) and all(os.path.isfile(f) for _, f in self.wanted())


def _unique_folder(name):
    base = paths.safe_name(name, "set")
    root = paths.sets_dir()
    candidate, n = base, 2
    while os.path.exists(os.path.join(root, candidate)):
        candidate = "%s (%d)" % (base, n)
        n += 1
    return candidate


def create_set(name, tiles, layout, crop=None, source="", source_url="", source_size=None):
    """Save cut tiles as a new set and return its SetInfo."""
    folder_name = _unique_folder(name)
    folder = os.path.join(paths.sets_dir(), folder_name)
    files = cut.save_tiles(tiles, folder)
    cut.make_preview(tiles, layout).save(os.path.join(folder, PREVIEW_FILE), quality=88)
    info = SetInfo(
        name=folder_name, folder=folder, source=os.path.basename(source or ""), profile=layout.name,
        created=datetime.datetime.now().isoformat(timespec="seconds"),
        source_url=source_url or "", source_size=tuple(source_size) if source_size else None,
        monitors=[{"key": m.key, "label": m.label, "file": files[m.key], "rect": list(m.rect),
                   "pixels": [m.px_w, m.px_h]} for m in layout.monitors if m.key in files],
    )
    data = {"name": info.name, "created": info.created, "source": info.source, "profile": info.profile,
            "monitors": info.monitors}
    if info.source_url:
        data["source_url"] = info.source_url
    if info.source_size:
        data["source_resolution"] = list(info.source_size)
    if crop is not None:
        data["crop"] = {"zoom": crop.zoom, "fx": crop.fx, "fy": crop.fy}
    paths.write_json(os.path.join(folder, SET_FILE), data)
    return info


def load_set(name):
    folder = os.path.join(paths.sets_dir(), name)
    data = paths.read_json(os.path.join(folder, SET_FILE))
    if not isinstance(data, dict) or not isinstance(data.get("monitors"), list):
        return None
    return SetInfo(name=name, folder=folder, monitors=data["monitors"], source=data.get("source", ""),
                   profile=data.get("profile", ""), created=data.get("created", ""),
                   source_url=str(data.get("source_url") or ""),
                   source_size=tuple(data["source_resolution"]) if data.get("source_resolution") else None)


def list_sets():
    out = []
    root = paths.sets_dir()
    for name in sorted(os.listdir(root), key=str.lower):
        if os.path.isdir(os.path.join(root, name)):
            info = load_set(name)
            if info and info.complete():
                out.append(info)
    return out


def delete_set(name):
    folder = os.path.join(paths.sets_dir(), name)
    # only ever remove a folder that is one of ours
    if os.path.isfile(os.path.join(folder, SET_FILE)):
        shutil.rmtree(folder, ignore_errors=True)


def current_set():
    return (paths.read_json(paths.state_path(), {}) or {}).get("current", "")


def _remember(name):
    state = paths.read_json(paths.state_path(), {}) or {}
    state["current"] = name
    paths.write_json(paths.state_path(), state)


def apply_set(name):
    """Put a set on the desktop (all monitors in one go). Returns report lines."""
    info = load_set(name)
    if info is None or not info.complete():
        raise wallpaper.WallpaperError("set '%s' is missing or incomplete" % name)
    report = wallpaper.apply_files(info.wanted())
    _remember(name)
    return report


def next_name(names, current):
    """The name after current in the list, wrapping; the first one if current is unknown."""
    if not names:
        return None
    try:
        return names[(names.index(current) + 1) % len(names)]
    except ValueError:
        return names[0]


def rotate():
    """Apply the next set that fits the attached monitors. Returns (name, report)."""
    names = [s.name for s in list_sets()]
    if not names:
        raise wallpaper.WallpaperError("the library is empty")
    current = current_set()
    last_error = None
    for _ in range(len(names)):
        current = next_name(names, current)
        try:
            return current, apply_set(current)
        except wallpaper.WallpaperError as e:  # set cut for another arrangement: try the next
            last_error = e
    raise last_error


def log_run(text):
    try:
        with open(paths.log_path(), "w", encoding="utf-8") as f:
            f.write("%s %s\n" % (datetime.datetime.now().isoformat(timespec="seconds"), text))
    except OSError:
        pass
