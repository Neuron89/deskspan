"""Background manager logic with no UI: rotation rules, the Wallhaven feed, bulk import,
start with Windows, and finding the calibrated layout for the monitors attached now.

Rotation settings live in settings.json under "rotation":

  enabled    switch wallpapers on a timer while DeskSpan runs (in the tray)
  minutes    how often
  source     all | favorites | untagged | tag:<name> | wallhaven | bing | apod | wikimedia
  order      sequence | shuffle
  on_start   switch once when DeskSpan starts
  schedule   [{"at": "07:00", "source": "tag:day"}, {"at": "sunset", "source": "tag:night"}]
             when present, the rule whose time was passed most recently picks the source;
             "sunrise" and "sunset" need settings["location"] = {"lat": .., "lon": ..}
  daily      {"mode": auto | span | same, "keep"}  how Bing / NASA / Wikimedia daily images are used
  wallhaven  {"query", "sorting", "top_range", "categories", "limit", "match_shape", "keep"}
"""
import datetime
import math
import os
import sys

from . import cut, feeds, library, paths, wallpaper

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "DeskSpan"
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff")
_NO_WINDOW = 0x08000000

DEFAULT_ROTATION = {
    "enabled": False, "minutes": 30, "source": "all", "order": "shuffle", "on_start": False, "schedule": [],
    "wallhaven": {"query": "", "sorting": "toplist", "top_range": "1M", "categories": {"general": True},
                  "limit": cut.UPSCALE_WARN, "match_shape": True, "keep": 20},
    "daily": {"mode": "auto", "keep": 30},
    "location": None,
}
SUN_WORDS = ("sunrise", "sunset")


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
    daily = dict(DEFAULT_ROTATION["daily"])
    daily.update(saved.get("daily") or {})
    rot["daily"] = daily
    rot["minutes"] = max(1, int(rot.get("minutes") or 30))
    rot["schedule"] = [r for r in (rot.get("schedule") or []) if isinstance(r, dict)
                       and (parse_hhmm(r.get("at")) or r.get("at") in SUN_WORDS)]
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


def sun_times(day, lat, lon):
    """(sunrise, sunset) as local naive datetimes for a date and place, or (None, None) in polar day/night.

    NOAA's approximate solar equations; good to a minute or two, which is plenty for wallpapers."""
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                       - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    phi = math.radians(lat)
    x = math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl)) - math.tan(phi) * math.tan(decl)
    if not -1.0 <= x <= 1.0:
        return None, None
    ha = math.degrees(math.acos(x))
    midnight = datetime.datetime(day.year, day.month, day.day, tzinfo=datetime.timezone.utc)

    def local(minutes):
        return (midnight + datetime.timedelta(minutes=minutes)).astimezone().replace(tzinfo=None)
    return local(720 - 4 * (lon + ha) - eqtime), local(720 - 4 * (lon - ha) - eqtime)


def _location(rot):
    loc = rot.get("location") if isinstance(rot.get("location"), dict) else None
    try:
        return (float(loc["lat"]), float(loc["lon"])) if loc else None
    except (KeyError, TypeError, ValueError):
        return None


def rule_time(at, day, location=None):
    """When a schedule rule starts on a given date: a datetime, or None if it cannot be worked out."""
    t = parse_hhmm(at)
    if t:
        return datetime.datetime.combine(day, t)
    if at in SUN_WORDS and location:
        rise, sset = sun_times(day, *location)
        return rise if at == "sunrise" else sset
    return None


def _rules_on(rot, day):
    loc = _location(rot)
    out = []
    for r in rot.get("schedule") or []:
        when = rule_time(r.get("at"), day, loc)
        if when:
            out.append((when, r.get("source") or "all"))
    return sorted(out, key=lambda x: x[0])


def active_source(rot, now=None):
    """The source in force now: the schedule rule passed most recently, else the plain source."""
    now = now or datetime.datetime.now()
    rules = _rules_on(rot, now.date())
    if not rules:
        return rot.get("source") or "all"
    passed = [src for when, src in rules if when <= now]
    if passed:
        return passed[-1]
    earlier = _rules_on(rot, now.date() - datetime.timedelta(days=1))   # before the first rule: yesterday's last
    return earlier[-1][1] if earlier else rules[-1][1]


def next_rule_time(rot, now=None):
    """datetime of the next schedule change, or None without a schedule."""
    now = now or datetime.datetime.now()
    for day in (now.date(), now.date() + datetime.timedelta(days=1)):
        for when, _src in _rules_on(rot, day):
            if when > now:
                return when.replace(second=0, microsecond=0)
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
        report = library.apply_set(info.name, layout=layout)
        library.prune_auto(rot["wallhaven"].get("keep", 20))
        return info.name, report
    if source in feeds.FEED_KEYS:
        if layout is None:
            layout, _ = current_layout(settings)
        info = fetch_daily(source, layout, rot["daily"], settings)
        report = library.apply_set(info.name, layout=layout)
        library.prune_auto(rot["daily"].get("keep", 30), tag=DAILY_TAG)
        return info.name, report
    return library.rotate(source, rot.get("order", "sequence"), layout=layout)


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
                              source_path=path, source_url=pick.page_url, source_size=image.size, kind="span",
                              recipe={"crop": {"zoom": 1.0, "fx": 0.5, "fy": 0.5}},
                              tags=[library.AUTO_TAG, "wallhaven"])
    state = paths.read_json(paths.state_path(), {}) or {}
    state["wallhaven_seen"] = (seen + [pick.id])[-500:]
    paths.write_json(paths.state_path(), state)
    return info


# ---------------------------------------------------------------- daily feeds (Bing, NASA, Wikimedia)

DAILY_TAG = "daily"


def fetch_daily(feed, layout, opts, settings):
    """Today's picture from a daily feed as a library set (made once a day, then reused)."""
    from . import compose, wallhaven
    day = feeds.today(feed, settings.get("nasa_api_key", ""))
    existing = library.load_set(day.set_name)
    if existing and existing.complete():
        return existing
    path = feeds.download(day)
    image = cut.open_image(path)
    mode = opts.get("mode", "auto")
    if mode == "auto":   # span when the picture is big enough for the whole desk, else one per screen
        mode = "span" if wallhaven.worst_upscale(layout, image.size) <= 2.0 else "same"
    if mode == "span":
        tiles = compose.tiles_span(image, layout, cut.Crop())
        recipe = {"crop": {"zoom": 1.0, "fx": 0.5, "fy": 0.5}}
    else:
        tiles = compose.tiles_same(image, layout, "blurfill")
        recipe = {"fit": "blurfill", "background": "#000000"}
    return library.create_set(day.set_name, tiles, layout, source=path, source_url=day.page_url,
                              source_size=image.size, kind=mode, source_path=path, recipe=recipe,
                              tags=[DAILY_TAG, feed])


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
