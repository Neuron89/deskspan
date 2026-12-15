"""Wallhaven (wallhaven.cc) public API: search, thumbnails and downloads. No UI imports.

Only safe-for-work results are ever requested (purity=100) and anything else in a
response is dropped. Requests carry a generic User-Agent naming this tool and, if the
user has stored one, their API key; nothing else about the user or the PC is sent.
"""
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .. import APP_NAME, __version__
from . import cut, paths

API_SEARCH = "https://wallhaven.cc/api/v1/search"
USER_AGENT = "%s/%s (desktop wallpaper tool)" % (APP_NAME, __version__)
PURITY_SFW = "100"
THEMES = ["cyberpunk", "night city", "japan", "neon", "minimal", "nature", "space", "mountains", "abstract"]
SORTS = [("Top", "toplist"), ("Latest", "date_added"), ("Random", "random"), ("Relevance", "relevance")]
TOP_RANGES = [("last day", "1d"), ("last 3 days", "3d"), ("last week", "1w"), ("last month", "1M"),
              ("last 3 months", "3M"), ("last 6 months", "6M"), ("last year", "1y")]
CATEGORIES = ("general", "anime", "people")
# shapes Wallhaven can filter on, as (w, h)
RATIOS = [(1, 1), (5, 4), (4, 3), (3, 2), (16, 10), (16, 9), (21, 9), (32, 9), (48, 9),
          (4, 5), (3, 4), (2, 3), (10, 16), (9, 16), (9, 18)]
REQUESTS_PER_MINUTE = 40      # the API allows about 45
MAX_RETRIES = 3
TIMEOUT = 20
_ALLOWED_HOSTS = ("wallhaven.cc", "w.wallhaven.cc", "th.wallhaven.cc")
_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
THUMB_CACHE_LIMIT = 3000
FULL_CACHE_LIMIT = 15


class WallhavenError(Exception):
    """Something went wrong talking to Wallhaven; str() is fit to show to the user."""


class OfflineError(WallhavenError):
    pass


class RateLimitError(WallhavenError):
    pass


# ---------------------------------------------------------------- fitting results to a layout

def min_source_size(layout, limit=cut.UPSCALE_WARN):
    """Smallest image (w, h) that covers the canvas with no monitor enlarged beyond limit.

    The image is laid over the canvas at one density s (source pixels per inch) and a
    monitor of density ppi is enlarged ppi / s times, so s must be at least
    max(ppi) / limit, and the image at least canvas size times that."""
    w_in, h_in = layout.canvas_size()
    if not layout.monitors or w_in <= 0 or h_in <= 0:
        return (0, 0)
    s = max(m.ppi for m in layout.monitors) / limit
    return (int(math.ceil(w_in * s - 1e-6)), int(math.ceil(h_in * s - 1e-6)))


def canvas_ratio(layout):
    w_in, h_in = layout.canvas_size()
    return w_in / h_in if h_in > 0 else 0.0


def ratio_filter(layout, tolerance=0.3):
    """Wallhaven ratios near the canvas shape, e.g. ["16x9", "16x10"], nearest first.

    tolerance is how far (as a fraction) an image's shape may be from the canvas's.
    Returns [] when nothing is close, which means "do not filter by shape"."""
    target = canvas_ratio(layout)
    if target <= 0:
        return []
    scored = sorted((abs(math.log((w / h) / target)), w, h) for w, h in RATIOS)
    return ["%dx%d" % (w, h) for d, w, h in scored if d <= math.log(1 + tolerance)]


def worst_upscale(layout, size):
    """Largest enlargement any monitor would get from an image of this size, uncropped zoom."""
    if not layout.monitors or not size or size[0] <= 0 or size[1] <= 0:
        return 0.0
    return max(p.upscale for p in cut.crop_rects(layout, size))


def soft_monitors(layout, size, limit=cut.UPSCALE_WARN):
    """Keys of the monitors an image of this size would look soft on."""
    if not layout.monitors or not size or size[0] <= 0 or size[1] <= 0:
        return []
    return [p.key for p in cut.crop_rects(layout, size) if p.upscale > limit]


def categories_param(selected):
    """{"general": True, ...} -> "100". Falls back to general when nothing is ticked."""
    bits = "".join("1" if selected.get(c) else "0" for c in CATEGORIES)
    return bits if "1" in bits else "100"


def build_params(query="", sorting="toplist", top_range="1M", page=1, categories=None,
                 atleast=None, ratios=None, seed=None):
    """Query parameters for a search. Purity is always safe-for-work."""
    params = {"purity": PURITY_SFW, "categories": categories_param(categories or {"general": True}),
              "sorting": sorting, "order": "desc", "page": str(max(1, int(page)))}
    query = (query or "").strip()
    if query:
        params["q"] = query
    if sorting == "toplist":
        params["topRange"] = top_range
    if sorting == "random" and seed:
        params["seed"] = seed
    if atleast and atleast[0] > 0 and atleast[1] > 0:
        params["atleast"] = "%dx%d" % tuple(atleast)
    if ratios:
        params["ratios"] = ",".join(ratios)
    return params


# ---------------------------------------------------------------- parsing

@dataclass
class Wallpaper:
    id: str
    page_url: str      # the image's page on wallhaven.cc, for credit
    image_url: str     # full-size file
    thumb_url: str     # small cropped tile
    preview_url: str   # larger uncropped thumbnail
    size: tuple        # (w, h) of the full image
    file_type: str = "image/jpeg"
    file_size: int = 0
    category: str = ""

    @property
    def resolution(self):
        return "%d x %d" % self.size

    @property
    def file_name(self):
        return "wallhaven-%s%s" % (self.id, _EXTENSIONS.get(self.file_type, ".jpg"))


@dataclass
class Page:
    items: list
    current: int = 1
    last: int = 1
    total: int = 0
    seed: str = None

    @property
    def has_more(self):
        return self.current < self.last


def _safe_url(url):
    """True for an https URL on a Wallhaven host."""
    try:
        u = urllib.parse.urlsplit(url)
    except (ValueError, AttributeError):
        return False
    return u.scheme == "https" and u.hostname in _ALLOWED_HOSTS


def parse_search(data):
    """Turn a decoded search response into a Page. Malformed or non-SFW entries are skipped."""
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise WallhavenError("Wallhaven sent an answer this version does not understand.")
    items = []
    for d in data["data"]:
        try:
            if d.get("purity") != "sfw":
                continue
            wid = str(d["id"])
            thumbs = d.get("thumbs") or {}
            w = Wallpaper(id=wid, page_url=d.get("url") or "https://wallhaven.cc/w/%s" % wid, image_url=d["path"],
                          thumb_url=thumbs.get("small") or thumbs.get("large") or "",
                          preview_url=thumbs.get("original") or thumbs.get("large") or thumbs.get("small") or "",
                          size=(int(d["dimension_x"]), int(d["dimension_y"])),
                          file_type=str(d.get("file_type") or "image/jpeg"), file_size=int(d.get("file_size") or 0),
                          category=str(d.get("category") or ""))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not re.fullmatch(r"[A-Za-z0-9]{1,16}", wid) or w.size[0] <= 0 or w.size[1] <= 0:
            continue
        if not (_safe_url(w.image_url) and _safe_url(w.thumb_url) and _safe_url(w.preview_url) and _safe_url(w.page_url)):
            continue
        items.append(w)
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    seed = meta.get("seed")
    return Page(items=items, current=int(meta.get("current_page") or 1), last=int(meta.get("last_page") or 1),
                total=int(meta.get("total") or len(items)), seed=str(seed) if seed else None)


# ---------------------------------------------------------------- network

class RateLimiter:
    """At most `limit` calls in any `window` seconds; wait() sleeps until one is allowed."""

    def __init__(self, limit=REQUESTS_PER_MINUTE, window=60.0, clock=time.monotonic, sleep=time.sleep):
        self.limit, self.window, self._clock, self._sleep = limit, window, clock, sleep
        self._times = []
        self._lock = threading.Lock()

    def delay(self):
        """Seconds until the next call may start (0 if now); records the call when 0."""
        with self._lock:
            now = self._clock()
            self._times = [t for t in self._times if now - t < self.window]
            if len(self._times) < self.limit:
                self._times.append(now)
                return 0.0
            return self.window - (now - self._times[0])

    def wait(self):
        while True:
            d = self.delay()
            if d <= 0:
                return
            self._sleep(min(d, 1.0))


def backoff_seconds(attempt, retry_after=None):
    """How long to wait after a 429: the server's Retry-After if sane, else 2, 4, 8... seconds."""
    try:
        if retry_after is not None and 0 < float(retry_after) <= 120:
            return float(retry_after)
    except (TypeError, ValueError):
        pass
    return float(min(2 ** (attempt + 1), 30))


def cache_dir(kind):
    return paths.sub_dir(os.path.join("cache", kind))


def _prune(folder, keep):
    try:
        files = sorted((os.path.join(folder, f) for f in os.listdir(folder)), key=os.path.getmtime, reverse=True)
        for f in files[keep:]:
            os.remove(f)
    except OSError:
        pass


class Client:
    """Small blocking client; call it from worker threads."""

    def __init__(self, api_key="", opener=None, sleep=time.sleep):
        self.api_key = (api_key or "").strip()
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep
        self._limiter = RateLimiter(sleep=sleep)

    def _request(self, url, api=False):
        if not _safe_url(url):
            raise WallhavenError("Refusing to fetch an address that is not on wallhaven.cc.")
        headers = {"User-Agent": USER_AGENT}
        if api and self.api_key:
            headers["X-API-Key"] = self.api_key
        return urllib.request.Request(url, headers=headers)

    def _fetch(self, url, api=False):
        """Open url with rate limiting and 429 backoff; returns the response object."""
        for attempt in range(MAX_RETRIES + 1):
            if api:
                self._limiter.wait()
            try:
                return self._open(self._request(url, api), timeout=TIMEOUT)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    if attempt >= MAX_RETRIES:
                        raise RateLimitError("Wallhaven is asking us to slow down. Wait a minute and try again.")
                    self._sleep(backoff_seconds(attempt, e.headers.get("Retry-After") if e.headers else None))
                    continue
                if e.code == 401:
                    raise WallhavenError("Wallhaven rejected the API key. Check it in the settings, or clear it.")
                raise WallhavenError("Wallhaven answered with an error (HTTP %d)." % e.code)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
                raise OfflineError("Cannot reach Wallhaven. Check your internet connection and try again.")
        raise RateLimitError("Wallhaven is asking us to slow down. Wait a minute and try again.")

    def search(self, params):
        url = API_SEARCH + "?" + urllib.parse.urlencode(params)
        with self._fetch(url, api=True) as r:
            try:
                data = json.loads(r.read(8 * 1024 * 1024).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise WallhavenError("Wallhaven sent an answer this version does not understand.")
        return parse_search(data)

    def thumbnail(self, wallpaper, kind="thumb"):
        """Path of the cached thumbnail (kind "thumb" or "preview"), fetching it if needed."""
        url = wallpaper.thumb_url if kind == "thumb" else wallpaper.preview_url
        folder = cache_dir("thumbs")
        path = os.path.join(folder, "%s-%s.jpg" % (wallpaper.id, kind))
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
        self._download(url, path, limit=8 * 1024 * 1024)
        return path

    def download(self, wallpaper, progress=None):
        """Download the full image into the cache and return its path."""
        folder = cache_dir("full")
        path = os.path.join(folder, wallpaper.file_name)
        if os.path.isfile(path) and (not wallpaper.file_size or os.path.getsize(path) == wallpaper.file_size):
            os.utime(path, None)
            return path
        self._download(wallpaper.image_url, path, limit=200 * 1024 * 1024, progress=progress, total=wallpaper.file_size)
        _prune(folder, FULL_CACHE_LIMIT)
        return path

    def _download(self, url, path, limit, progress=None, total=0):
        tmp = "%s.%d.part" % (path, threading.get_ident())
        try:
            with self._fetch(url) as r, open(tmp, "wb") as f:
                done = 0
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    done += len(chunk)
                    if done > limit:
                        raise WallhavenError("The file is larger than expected; download stopped.")
                    f.write(chunk)
                    if progress:
                        progress(done, total)
            os.replace(tmp, path)
        except (OSError, TimeoutError) as e:
            if isinstance(e, WallhavenError):
                raise
            raise OfflineError("The download was interrupted. Check your internet connection and try again.")
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass


def prune_thumbnails():
    _prune(cache_dir("thumbs"), THUMB_CACHE_LIMIT)
