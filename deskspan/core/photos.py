"""Photo sites besides Wallhaven for the Find tab: Unsplash, Pexels, Lorem Picsum and Bing.

Every site gives the same kind of results (wallhaven.Wallpaper) through a client with the
same methods as wallhaven.Client (find, thumbnail, download), so the Find and Create tabs
treat them all alike. No UI imports.

The rules are the same as for Wallhaven: only https addresses on each site's own hosts
are fetched (redirects included), requests carry a generic User-Agent naming DeskSpan,
calls are rate limited with a back-off when a site asks us to slow down, and nothing
about the user is sent: only the search words, and the user's own API key where a site
needs one. Only safe-for-work results are asked for where a site has such a setting
(Unsplash: content_filter=high); Pexels, Lorem Picsum and Bing only publish curated,
family-friendly photos.

  wallhaven  no key needed (optional key)       search, sort, categories, size and shape filters
  unsplash   free access key needed             search, or random photos without search words
  pexels     free API key needed                search, or curated photos without search words
  picsum     no key                             a browsable list of Unsplash photos, no search
  bing       no key                             Bing's images of the last two weeks, no search
"""
import re
import urllib.parse

from . import wallhaven
from .wallhaven import Page, Wallpaper, WallhavenError as PhotoError

PER_PAGE = 30
# (key, name shown, needs a key, can search, settings key for the API key, where to get a key)
SOURCES = [
    ("wallhaven", "Wallhaven", False, True, "wallhaven_api_key", "https://wallhaven.cc/settings/account"),
    ("unsplash", "Unsplash", True, True, "unsplash_access_key", "https://unsplash.com/oauth/applications"),
    ("pexels", "Pexels", True, True, "pexels_api_key", "https://www.pexels.com/api/"),
    ("picsum", "Lorem Picsum", False, False, "", ""),
    ("bing", "Bing (last two weeks)", False, False, "", ""),
]
_ID = re.compile(r"[A-Za-z0-9._\-]{1,64}")


def source_info(key):
    """{"key", "name", "needs_key", "search", "setting", "key_url"} for a source key."""
    for k, name, needs, search, setting, url in SOURCES:
        if k == key:
            return {"key": k, "name": name, "needs_key": needs, "search": search, "setting": setting, "key_url": url}
    raise KeyError(key)


def source_name(key):
    try:
        return source_info(key)["name"].split(" (")[0]
    except KeyError:
        return key


def make_client(key, settings, **kw):
    """The client for a source, with the user's API key for it from settings (if any)."""
    info = source_info(key)
    api_key = settings.get(info["setting"], "") if info["setting"] else ""
    return CLIENTS[key](api_key, **kw)


# ---------------------------------------------------------------- filtering by size and shape

def orientation(shape):
    """Desk shape (width / height) as a site's orientation word."""
    if not shape:
        return ""
    return "landscape" if shape > 1.15 else "portrait" if shape < 0.87 else "squarish"


def suits(size, atleast=None, shape=None, tolerance=0.3):
    """Is an image of this size big enough and close enough to the desk's shape?"""
    w, h = size
    if w <= 0 or h <= 0:
        return False
    if atleast and (w < atleast[0] or h < atleast[1]):
        return False
    if shape:
        r = (w / h) / shape
        return 1 / (1 + tolerance) <= r <= 1 + tolerance
    return True


def _filtered(items, opts):
    o = opts or {}
    return [w for w in items if suits(w.size, o.get("atleast"), o.get("shape"))]


def _clean_id(value):
    text = str(value or "")
    return text if _ID.fullmatch(text) else ""


def _usable(w, hosts, page_hosts):
    return (bool(w.id) and w.size[0] > 0 and w.size[1] > 0
            and all(wallhaven.url_on(u, hosts) for u in (w.image_url, w.thumb_url, w.preview_url))
            and wallhaven.url_on(w.page_url, page_hosts))


# ---------------------------------------------------------------- Unsplash

UNSPLASH_UTM = "utm_source=DeskSpan&utm_medium=referral"


def parse_unsplash(data):
    """Unsplash photos (a list, or a search answer with "results") as Wallpapers."""
    photos = data.get("results") if isinstance(data, dict) else data
    if not isinstance(photos, list):
        raise PhotoError("Unsplash sent an answer this version does not understand.")
    out = []
    for d in photos:
        try:
            urls, links = d.get("urls") or {}, d.get("links") or {}
            page = links.get("html") or ""
            w = Wallpaper(id=_clean_id(d["id"]), page_url=page + ("&" if "?" in page else "?") + UNSPLASH_UTM,
                          image_url=urls["full"], thumb_url=urls.get("small") or urls["thumb"],
                          preview_url=urls.get("regular") or urls["small"],
                          size=(int(d["width"]), int(d["height"])), source="unsplash",
                          author=str((d.get("user") or {}).get("name") or ""),
                          ping_url=str(links.get("download_location") or ""))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if d.get("premium") or d.get("plus"):
            continue                      # Unsplash+ photos are not free to use
        if w.ping_url and not wallhaven.url_on(w.ping_url, ("api.unsplash.com",)):
            w.ping_url = ""
        if _usable(w, ("images.unsplash.com",), ("unsplash.com",)):
            out.append(w)
    return out


class UnsplashClient(wallhaven.Client):
    NAME = "Unsplash"
    HOSTS = ("api.unsplash.com", "images.unsplash.com")
    KEY_HEADER = "Authorization"
    KEY_FORMAT = "Client-ID %s"

    def find(self, query="", page=1, opts=None):
        if not self.api_key:
            raise PhotoError("Unsplash needs a free access key. Click 'API key...' to add one.")
        o = opts or {}
        params = {"per_page": str(PER_PAGE), "content_filter": "high"}
        if o.get("shape"):
            params["orientation"] = orientation(o["shape"])
        query = (query or "").strip()
        if query:
            params.update(query=query, page=str(max(1, int(page))))
            data = self.get_json("https://api.unsplash.com/search/photos?" + urllib.parse.urlencode(params))
            last = int(data.get("total_pages") or 1) if isinstance(data, dict) else 1
            items = parse_unsplash(data)
            return Page(items=_filtered(items, o), current=int(page), last=last,
                        total=int(data.get("total") or len(items)) if isinstance(data, dict) else len(items))
        params["count"] = params.pop("per_page")       # no search words: a random selection each time
        items = parse_unsplash(self.get_json("https://api.unsplash.com/photos/random?" + urllib.parse.urlencode(params)))
        return Page(items=_filtered(items, o), current=int(page), last=int(page) + 1, total=0)

    def pinged(self, wallpaper):
        """Unsplash's rules: report each download (no image data, just a count for the photographer)."""
        if wallpaper.ping_url and self.api_key:
            self._fetch(wallpaper.ping_url, api=True).close()


# ---------------------------------------------------------------- Pexels

def parse_pexels(data):
    photos = data.get("photos") if isinstance(data, dict) else None
    if not isinstance(photos, list):
        raise PhotoError("Pexels sent an answer this version does not understand.")
    out = []
    for d in photos:
        try:
            src = d.get("src") or {}
            w = Wallpaper(id=_clean_id(d["id"]), page_url=str(d.get("url") or ""), image_url=src["original"],
                          thumb_url=src.get("medium") or src["small"], preview_url=src.get("large2x") or src["large"],
                          size=(int(d["width"]), int(d["height"])), source="pexels",
                          author=str(d.get("photographer") or ""))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if _usable(w, ("images.pexels.com",), ("www.pexels.com", "pexels.com")):
            out.append(w)
    return out


class PexelsClient(wallhaven.Client):
    NAME = "Pexels"
    HOSTS = ("api.pexels.com", "images.pexels.com")
    KEY_HEADER = "Authorization"

    def find(self, query="", page=1, opts=None):
        if not self.api_key:
            raise PhotoError("Pexels needs a free API key. Click 'API key...' to add one.")
        o = opts or {}
        page = max(1, int(page))
        params = {"per_page": str(PER_PAGE), "page": str(page)}
        query = (query or "").strip()
        if query:
            params["query"] = query
            if o.get("shape"):
                params["orientation"] = {"squarish": "square"}.get(orientation(o["shape"]), orientation(o["shape"]))
            url = "https://api.pexels.com/v1/search?"
        else:
            url = "https://api.pexels.com/v1/curated?"
        data = self.get_json(url + urllib.parse.urlencode(params))
        items = parse_pexels(data)
        return Page(items=_filtered(items, o), current=page, last=page + 1 if data.get("next_page") else page,
                    total=int(data.get("total_results") or len(items)))


# ---------------------------------------------------------------- Lorem Picsum

def parse_picsum(data):
    if not isinstance(data, list):
        raise PhotoError("Lorem Picsum sent an answer this version does not understand.")
    out = []
    for d in data:
        try:
            pid, w_, h_ = _clean_id(d["id"]), int(d["width"]), int(d["height"])
            th = max(1, round(400 * h_ / w_)) if w_ > 0 else 267
            pv = max(1, round(1600 * h_ / w_)) if w_ > 0 else 1067
            w = Wallpaper(id=pid, page_url=str(d.get("url") or ""),
                          image_url="https://picsum.photos/id/%s/%d/%d.jpg" % (pid, w_, h_),
                          thumb_url="https://picsum.photos/id/%s/400/%d.jpg" % (pid, th),
                          preview_url="https://picsum.photos/id/%s/1600/%d.jpg" % (pid, pv),
                          size=(w_, h_), source="picsum", author=str(d.get("author") or ""))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if _usable(w, ("picsum.photos",), ("unsplash.com", "picsum.photos")):
            out.append(w)
    return out


class PicsumClient(wallhaven.Client):
    NAME = "Lorem Picsum"
    HOSTS = ("picsum.photos", "fastly.picsum.photos")

    def find(self, query="", page=1, opts=None):
        page = max(1, int(page))
        data = self.get_json("https://picsum.photos/v2/list?" + urllib.parse.urlencode({"page": page, "limit": PER_PAGE}))
        items = parse_picsum(data)
        return Page(items=_filtered(items, opts), current=page, last=page + 1 if len(data) >= PER_PAGE else page,
                    total=0)


# ---------------------------------------------------------------- Bing

BING_UHD = (3840, 2160)         # Bing's _UHD files; the answer does not say their size


def parse_bing_list(data):
    images = data.get("images") if isinstance(data, dict) else None
    if not isinstance(images, list):
        raise PhotoError("Bing sent an answer this version does not understand.")
    out = []
    for d in images:
        if not isinstance(d, dict):
            continue
        base = str(d.get("urlbase") or "")
        if not re.fullmatch(r"/th\?id=[\w.\-]+", base):
            continue
        page = str(d.get("copyrightlink") or "")
        if not wallhaven.url_on(page, ("www.bing.com", "bing.com")):
            page = "https://www.bing.com/"
        out.append(Wallpaper(id=_clean_id(base[len("/th?id="):])[:64], page_url=page,
                             image_url="https://www.bing.com%s_UHD.jpg" % base,
                             thumb_url="https://www.bing.com%s_400x240.jpg" % base,
                             preview_url="https://www.bing.com%s_1920x1080.jpg" % base,
                             size=BING_UHD, source="bing", author=str(d.get("copyright") or "")))
    return [w for w in out if w.id]


class BingClient(wallhaven.Client):
    NAME = "Bing"
    HOSTS = ("www.bing.com",)

    def find(self, query="", page=1, opts=None):
        page = 1 if int(page) <= 1 else 2      # Bing keeps about two weeks: days 0-7, then 7-14
        url = "https://www.bing.com/HPImageArchive.aspx?format=js&n=8&mkt=en-US&idx=%d" % (0 if page == 1 else 7)
        items = parse_bing_list(self.get_json(url))
        return Page(items=items, current=page, last=2, total=0)


CLIENTS = {"wallhaven": wallhaven.Client, "unsplash": UnsplashClient, "pexels": PexelsClient,
           "picsum": PicsumClient, "bing": BingClient}
