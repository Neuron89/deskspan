"""Background manager logic with no UI: rotation rules, the Wallhaven feed, bulk import,
start with Windows, and finding the calibrated layout for the monitors attached now.

Rotation settings live in settings.json under "rotation":

  enabled    switch wallpapers on a timer while DeskSpan runs (in the tray)
  minutes    how often
  source     all | favorites | untagged | tag:<name> | wallhaven
  order      sequence | shuffle
  on_start   switch once when DeskSpan starts
  schedule   [{"at": "07:00", "source": "tag:day"}, {"at": "19:30", "source": "tag:night"}]
             when present, the rule whose time was passed most recently picks the source
  wallhaven  {"query", "sorting", "top_range", "categories", "limit", "match_shape", "keep"}
"""
import datetime
import os
import sys

from . import cut, library, paths, wallpaper

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "DeskSpan"
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff")
_NO_WINDOW = 0x08000000

DEFAULT_ROTATION = {
    "enabled": False, "minutes": 30, "source": "all", "order": "shuffle", "on_start": False, "schedule": [],
    "wallhaven": {"query": "", "sorting": "toplist", "top_range": "1M", "categories": {"general": True},
                  "limit": cut.UPSCALE_WARN, "match_shape": True, "keep": 20},
}


def rotation_settings(settings):
    """settings["rotation"] with defaults filled in (and migrated from older versions)."""
    rot = dict(DEFAULT_ROTATION)
    saved = settings.get("rotation") if isinstance(settings.get("rotation"), dict) else {}
    rot.update({k: v for k, v in saved.items() if k in DEFAULT_ROTATION})
    if "minutes" not in saved and settings.get("rotation_minutes"):
        rot["minutes"] = int(settings["rotation_minutes"])
    wh = dict(DEFAULT_ROTATION["wallhaven"])
    wh.update(saved.get("wallhaven") or {})
    rot["wallhaven"] = wh
    rot["minutes"] = max(1, int(rot.get("minutes") or 30))
    rot["schedule"] = [r for r in (rot.get("schedule") or []) if isinstance(r, dict) and parse_hhmm(r.get("at"))]
    return rot


def parse_hhmm(text):
    try:
        h, m = str(text).strip().split(":")
        h, m = int(h), int(m)
        if 0 <= h < 24 and 0 <= m < 60:
            return datetime.time(h, m)
    except (ValueError, AttributeError):
        pass
    return None


def active_source(rot, now=None):
    """The source in force now: the schedule rule passed most recently, else the plain source."""
    rules = sorted(((parse_hhmm(r.get("at")), r.get("source") or "all") for r in rot.get("schedule") or []
                    if parse_hhmm(r.get("at"))), key=lambda x: x[0])
    if not rules:
        return rot.get("source") or "all"
    t = (now or datetime.datetime.now()).time()
    passed = [src for at, src in rules if at <= t]
    return passed[-1] if passed else rules[-1][1]     # before the first rule: yesterday's last one


def next_rule_time(rot, now=None):
    """datetime of the next schedule change, or None without a schedule."""
    now = now or datetime.datetime.now()
    times = sorted(parse_hhmm(r.get("at")) for r in rot.get("schedule") or [] if parse_hhmm(r.get("at")))
    for t in times:
        when = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        if when > now:
            return when
    if times:
        t = times[0]
        return (now + datetime.timedelta(days=1)).replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    return None


# ---------------------------------------------------------------- the layout for the monitors attached now

def current_layout(settings=None):
    """(layout, profile name or "") for the attached monitors, calibrated when a saved profile fits."""
    from . import detect, layout as L
    settings = settings if settings is not None else paths.load_settings()
    found = detect.detect_monitors()
    names = L.list_profiles()
    last = settings.get("last_profile", "")
    for name in ([last] if last in names else []) + [n for n in names if n != last]:
        try:
            saved = L.load_profile(name)
        except (OSError, ValueError, KeyError):
            continue
        if L.carry_over(found, saved):
            found.name = name
            return found, name
        found = detect.detect_monitors()
    return found, ""


def live_rects():
    try:
        return wallpaper.live_rects()
    except Exception:
        return None


# ---------------------------------------------------------------- one rotation step

def next_wallpaper(settings, layout=None, client=None, now=None, source=None):
    """Switch to the next wallpaper according to the rotation settings. Returns (name, report)."""
    rot = rotation_settings(settings)
    source = source or active_source(rot, now)
    if source == "wallhaven":
        if layout is None:
            layout, _ = current_layout(settings)
        info = fetch_from_wallhaven(layout, rot["wallhaven"], settings, client)
        report = library.apply_set(info.name)
        library.prune_auto(rot["wallhaven"].get("keep", 20))
        return info.name, report
    return library.rotate(source, rot.get("order", "sequence"), live_rects())


# ---------------------------------------------------------------- Wallhaven feed

def fetch_from_wallhaven(layout, opts, settings, client=None):
    """Find a Wallhaven image this desk has not had yet, cut it and add it to the library (tag 'auto')."""
    from . import wallhaven
    client = client or wallhaven.Client(settings.get("wallhaven_api_key", ""))
    limit = opts.get("limit")
    atleast = wallhaven.min_source_size(layout, float(limit)) if limit else None
    ratios = wallhaven.ratio_filter(layout) if opts.get("match_shape", True) else []
    state = paths.read_json(paths.state_path(), {}) or {}
    seen = list(state.get("wallhaven_seen") or [])
    pick = None
    for page in (1, 2, 3):
        params = wallhaven.build_params(opts.get("query", ""), opts.get("sorting", "toplist"),
                                        opts.get("top_range", "1M"), page, opts.get("categories"), atleast, ratios)
        result = client.search(params)
        pick = next((w for w in result.items if w.id not in seen), None)
        if pick or not result.has_more:
            break
    if pick is None:
        if not seen:
            raise wallhaven.WallhavenError("Wallhaven found nothing for this search. Loosen the size or shape filter.")
        seen = []                         # every result has been used: start over
        result = client.search(wallhaven.build_params(opts.get("query", ""), opts.get("sorting", "toplist"),
                                                      opts.get("top_range", "1M"), 1, opts.get("categories"),
                                                      atleast, ratios))
        if not result.items:
            raise wallhaven.WallhavenError("Wallhaven found nothing for this search.")
        pick = result.items[0]
    path = client.download(pick)
    image = cut.open_image(path)
    from . import compose
    tiles = compose.tiles_span(image, layout, cut.Crop())
    info = library.create_set("wallhaven-%s" % pick.id, tiles, layout, cut.Crop(), source=path,
                              source_url=pick.page_url, source_size=image.size, kind="span",
                              recipe={"crop": {"zoom": 1.0, "fx": 0.5, "fy": 0.5}},
                              tags=[library.AUTO_TAG, "wallhaven"])
    state = paths.read_json(paths.state_path(), {}) or {}
    state["wallhaven_seen"] = (seen + [pick.id])[-500:]
    paths.write_json(paths.state_path(), state)
    return info


# ---------------------------------------------------------------- bulk import

def image_files(folder, recursive=False):
    out = []
    if recursive:
        for root, _dirs, files in os.walk(folder):
            out += [os.path.join(root, f) for f in files if f.lower().endswith(IMAGE_EXTENSIONS)]
    else:
        out = [os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(IMAGE_EXTENSIONS)]
    return sorted(out, key=str.lower)


def import_images(files, layout, kind="span", fit="fill", tags=None, progress=None, cancelled=None):
    """Make one set per image. kind span cuts across the desk; same fits it to every monitor.

    Returns (created names, [(file, error)])."""
    from . import compose
    created, errors = [], []
    for i, f in enumerate(files):
        if cancelled and cancelled():
            break
        try:
            image = cut.open_image(f)
            if kind == "same":
                tiles = compose.tiles_same(image, layout, fit)
                recipe = {"fit": fit, "background": "#000000"}
            else:
                tiles = compose.tiles_span(image, layout, cut.Crop())
                recipe = {"crop": {"zoom": 1.0, "fx": 0.5, "fy": 0.5}}
            info = library.create_set(os.path.splitext(os.path.basename(f))[0], tiles, layout, source=f,
                                      source_path=os.path.abspath(f), source_size=image.size, kind=kind,
                                      recipe=recipe, tags=tags or [])
            created.append(info.name)
        except Exception as e:
            errors.append((f, str(e)))
        if progress:
            progress(i + 1, len(files))
    return created, errors


# ---------------------------------------------------------------- start with Windows

def launch_argv(*args):
    """[program, ...] that starts DeskSpan with args and no console window."""
    if getattr(sys, "frozen", False):
        return [sys.executable] + list(args)
    program = sys.executable
    if sys.platform == "win32":
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        program = pythonw if os.path.isfile(pythonw) else sys.executable
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "DeskSpan.pyw")
    return [program, script] + list(args)


def launch_command(*args):
    return " ".join('"%s"' % a if not a.startswith("--") else a for a in launch_argv(*args))


LAUNCH_AGENT_LABEL = "app.deskspan.login"


def _launch_agent_path():
    return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", LAUNCH_AGENT_LABEL + ".plist")


def startup_enabled():
    if sys.platform == "darwin":
        return os.path.isfile(_launch_agent_path())
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            value, _ = winreg.QueryValueEx(k, RUN_VALUE)
            return bool(value)
    except OSError:
        return False


def set_startup(enabled):
    if sys.platform == "darwin":
        import plistlib
        path = _launch_agent_path()
        if enabled:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                plistlib.dump({"Label": LAUNCH_AGENT_LABEL, "ProgramArguments": launch_argv("--tray"),
                               "RunAtLoad": True, "ProcessType": "Interactive"}, f)
        elif os.path.isfile(path):
            os.remove(path)
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, launch_command("--tray"))
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except OSError:
                pass


def refresh_startup():
    """Point the startup entry at this copy of DeskSpan (it may have been moved or updated)."""
    try:
        if startup_enabled():
            set_startup(True)
    except OSError:
        pass
