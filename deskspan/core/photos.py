"""Image sites besides Wallhaven for the Find tab, and "All sources", which asks them all at once.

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
  commons    no key                             search Wikimedia Commons (freely licensed)
  nasa       no key                             search NASA's image library (needs search words)
  artic      no key                             public-domain art, Art Institute of Chicago
  cleveland  no key                             open-access art, Cleveland Museum of Art
  picsum     no key                             a browsable list of Unsplash photos, no search
  bing       no key                             Bing's images of the last two weeks, no search
  all        -                                  every source above that can search and is usable now
"""
import html
import json
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from . import wallhaven
from .wallhaven import Page, Wallpaper, WallhavenError as PhotoError

PER_PAGE = 30
# (key, name shown, needs a key, can search, settings key for the API key, where to get a key)
ALL = "all"
SOURCES = [
    (ALL, "All sources", False, True, "", ""),
    ("wallhaven", "Wallhaven", False, True, "wallhaven_api_key", "https://wallhaven.cc/settings/account"),
    ("unsplash", "Unsplash", True, True, "unsplash_access_key", "https://unsplash.com/oauth/applications"),
    ("pexels", "Pexels", True, True, "pexels_api_key", "https://www.pexels.com/api/"),
    ("commons", "Wikimedia Commons", False, True, "", ""),
    ("nasa", "NASA", False, True, "", ""),
    ("artic", "Art Institute of Chicago", False, True, "", ""),
    ("cleveland", "Cleveland Museum of Art", False, True, "", ""),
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
    if key == ALL:
        return AllClient(settings, **kw)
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


# ---------------------------------------------------------------- Wikimedia Commons

_TAG = re.compile(r"<[^>]*>")
_IMAGE_TYPES = {"image/jpeg": "image/jpeg", "image/png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                "png": "image/png"}


def _plain(text, limit=120):
    """Text a site sent as HTML, as plain words."""
    return " ".join(html.unescape(_TAG.sub(" ", str(text or ""))).split())[:limit]


def _type_of(url):
    """Image type from a file address's ending, or "" for a kind DeskSpan does not open."""
    ending = urllib.parse.urlsplit(url).path.rsplit(".", 1)[-1].lower()
    return _IMAGE_TYPES.get(ending, "")


def parse_commons(data):
    """Wikimedia Commons search answer (files with imageinfo) as Wallpapers, in the site's order."""
    if not isinstance(data, dict):
        raise PhotoError("Wikimedia Commons sent an answer this version does not understand.")
    if isinstance(data.get("error"), dict):
        raise PhotoError("Wikimedia Commons is busy right now. Try again in a moment.")
    pages = (data.get("query") or {}).get("pages") or {}
    if not isinstance(pages, dict):
        raise PhotoError("Wikimedia Commons sent an answer this version does not understand.")
    out = []
    for d in sorted((p for p in pages.values() if isinstance(p, dict)), key=lambda p: p.get("index") or 0):
        try:
            info = d["imageinfo"][0]
            kind = _IMAGE_TYPES.get(str(info.get("mime") or ""))
            if not kind:
                continue                      # SVG, TIFF, PDF, video...
            meta = info.get("extmetadata") or {}
            thumb = info["thumburl"]
            w = Wallpaper(id=_clean_id(d["pageid"]), page_url=str(info.get("descriptionurl") or ""),
                          image_url=info["url"], thumb_url=thumb,
                          preview_url=(info.get("responsiveUrls") or {}).get("2") or thumb,
                          size=(int(info["width"]), int(info["height"])), file_type=kind,
                          file_size=int(info.get("size") or 0), source="commons",
                          author=_plain((meta.get("Artist") or {}).get("value")))
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            continue
        if _usable(w, CommonsClient.HOSTS, ("commons.wikimedia.org",)):
            out.append(w)
    return out


class CommonsClient(wallhaven.Client):
    NAME = "Wikimedia Commons"
    HOSTS = ("commons.wikimedia.org", "upload.wikimedia.org", "thumb.wikimedia.org")
    NEEDS_WORDS = True

    def find(self, query="", page=1, opts=None):
        page = max(1, int(page))
        query = (query or "").strip()
        if not query:
            return Page(items=[], current=page, last=page, total=0)
        params = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": "6",
                  "gsrsearch": query, "gsrlimit": str(PER_PAGE), "gsroffset": str((page - 1) * PER_PAGE),
                  "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
                  "iiextmetadatafilter": "Artist|LicenseShortName", "iiurlwidth": "500"}
        url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
        data = self.get_json(url)
        for wait in (1.5, 3):                  # its search often answers "too busy"; a moment later it is fine
            if not (isinstance(data, dict) and isinstance(data.get("error"), dict)):
                break
            self._sleep(wait)
            data = self.get_json(url)
        items = parse_commons(data)
        more = isinstance(data.get("continue"), dict)
        return Page(items=_filtered(items, opts), current=page, last=page + 1 if more else page, total=0)


# ---------------------------------------------------------------- NASA

def parse_nasa(data):
    """NASA image library search answer as Wallpapers (only items whose original's size is given)."""
    coll = data.get("collection") if isinstance(data, dict) else None
    items = coll.get("items") if isinstance(coll, dict) else None
    if not isinstance(items, list):
        raise PhotoError("NASA sent an answer this version does not understand.")
    out = []
    for d in items:
        try:
            meta = d["data"][0]
            links = {str(l.get("href") or "").rsplit("~", 1)[-1].split(".")[0]: l for l in d.get("links") or []
                     if isinstance(l, dict)}
            orig = links["orig"]
            small = (links.get("small") or links.get("thumb") or links["medium"])["href"]
            preview = (links.get("large") or links.get("medium") or links.get("small") or links["thumb"])["href"]
            kind = _type_of(orig["href"])
            pid = _clean_id(meta["nasa_id"])
            w = Wallpaper(id=pid, page_url="https://images.nasa.gov/details/%s" % pid, image_url=orig["href"],
                          thumb_url=small, preview_url=preview, size=(int(orig["width"]), int(orig["height"])),
                          file_type=kind or "image/jpeg", file_size=int(orig.get("size") or 0), source="nasa",
                          author=_plain(_nasa_credit(meta)))
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            continue
        if kind and _usable(w, ("images-assets.nasa.gov",), ("images.nasa.gov",)):
            out.append(w)
    return out


def _nasa_credit(meta):
    for name in (meta.get("photographer"), meta.get("secondary_creator")):
        if name and not re.search(r"\.\w{3,4}$", str(name)):       # some entries hold a file name here
            return name
    return "NASA/%s" % meta["center"] if meta.get("center") else "NASA"


class NasaClient(wallhaven.Client):
    NAME = "NASA"
    HOSTS = ("images-api.nasa.gov", "images-assets.nasa.gov")
    NEEDS_WORDS = True

    def find(self, query="", page=1, opts=None):
        page = max(1, int(page))
        query = (query or "").strip()
        if not query:
            return Page(items=[], current=page, last=page, total=0)
        params = {"q": query, "media_type": "image", "page": str(page), "page_size": str(PER_PAGE)}
        data = self.get_json("https://images-api.nasa.gov/search?" + urllib.parse.urlencode(params))
        items = parse_nasa(data)
        coll = data.get("collection") or {}
        more = any(isinstance(l, dict) and l.get("rel") == "next" for l in coll.get("links") or [])
        return Page(items=_filtered(items, opts), current=page, last=page + 1 if more else page,
                    total=int((coll.get("metadata") or {}).get("total_hits") or 0))


# ---------------------------------------------------------------- Art Institute of Chicago

ARTIC_WIDEST = 3000            # the widest picture its image server hands out
ARTIC_FIELDS = ["title^3", "subject_titles^2", "term_titles", "thumbnail.alt_text", "description"]
_UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def parse_artic(data):
    """Art Institute of Chicago artwork search answer as Wallpapers."""
    works = data.get("data") if isinstance(data, dict) else None
    if not isinstance(works, list):
        raise PhotoError("The Art Institute of Chicago sent an answer this version does not understand.")
    out = []
    for d in works:
        try:
            image, thumb = str(d["image_id"]), d["thumbnail"]
            if not _UUID.fullmatch(image):
                continue
            w_, h_ = int(thumb["width"]), int(thumb["height"])
            width = min(w_, ARTIC_WIDEST)
            base = "https://www.artic.edu/iiif/2/%s/full/%%d,/0/default.jpg" % image
            w = Wallpaper(id=_clean_id(d["id"]), page_url="https://www.artic.edu/artworks/%s" % _clean_id(d["id"]),
                          image_url=base % width, thumb_url=base % min(w_, 400), preview_url=base % min(w_, 1686),
                          size=(width, max(1, round(h_ * width / w_))), source="artic",
                          author=_plain(d.get("artist_title") or d.get("title")))
        except (KeyError, TypeError, ValueError, AttributeError, ZeroDivisionError):
            continue
        if _usable(w, ("www.artic.edu",), ("www.artic.edu",)):
            out.append(w)
    return out


class ArticClient(wallhaven.Client):
    NAME = "The Art Institute of Chicago"
    HOSTS = ("api.artic.edu", "www.artic.edu")

    def find(self, query="", page=1, opts=None):
        page = max(1, int(page))
        query = (query or "").strip()
        # its plain q= matches everything loosely; ask for works that have every search word
        must = [{"multi_match": {"query": query, "operator": "and", "fields": ARTIC_FIELDS}}] if query else []
        body = {"query": {"bool": {"must": must, "filter": [{"term": {"is_public_domain": True}},
                                                            {"exists": {"field": "image_id"}}]}},
                "fields": ["id", "title", "image_id", "artist_title", "thumbnail"], "limit": PER_PAGE, "page": page}
        data = self.get_json("https://api.artic.edu/api/v1/artworks/search?" + urllib.parse.urlencode(
            {"params": json.dumps(body, separators=(",", ":"))}))
        items = parse_artic(data)
        pg = data.get("pagination") or {}
        last = min(int(pg.get("total_pages") or page), 1000 // PER_PAGE)      # it serves the first 1000 results
        return Page(items=_filtered(items, opts), current=page, last=max(page, last), total=int(pg.get("total") or 0))


# ---------------------------------------------------------------- Cleveland Museum of Art

def parse_cleveland(data):
    """Cleveland Museum of Art open-access search answer as Wallpapers (its "print" JPEG, about 3400 px)."""
    works = data.get("data") if isinstance(data, dict) else None
    if not isinstance(works, list):
        raise PhotoError("The Cleveland Museum of Art sent an answer this version does not understand.")
    out = []
    for d in works:
        try:
            images = d["images"]
            full, web = images["print"], images["web"]
            makers = d.get("creators") or []
            w = Wallpaper(id=_clean_id(d["id"]), page_url=str(d.get("url") or ""), image_url=full["url"],
                          thumb_url=web["url"], preview_url=web["url"],
                          size=(int(full["width"]), int(full["height"])), file_size=int(full.get("filesize") or 0),
                          source="cleveland",
                          author=_plain((makers[0].get("description") if makers else "") or d.get("title")))
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            continue
        if _type_of(w.image_url) and _usable(w, ("openaccess-cdn.clevelandart.org",),
                                             ("clevelandart.org", "www.clevelandart.org")):
            out.append(w)
    return out


class ClevelandClient(wallhaven.Client):
    NAME = "The Cleveland Museum of Art"
    HOSTS = ("openaccess-api.clevelandart.org", "openaccess-cdn.clevelandart.org")

    def find(self, query="", page=1, opts=None):
        page = max(1, int(page))
        params = {"has_image": "1", "cc0": "1", "limit": str(PER_PAGE), "skip": str((page - 1) * PER_PAGE)}
        query = (query or "").strip()
        if query:
            params["q"] = query
        data = self.get_json("https://openaccess-api.clevelandart.org/api/artworks/?" + urllib.parse.urlencode(params))
        items = parse_cleveland(data)
        total = int(((data.get("info") or {}).get("total")) or 0)
        return Page(items=_filtered(items, opts), current=page, last=page + 1 if page * PER_PAGE < total else page,
                    total=total)


# ---------------------------------------------------------------- all sources at once

def searchable(settings):
    """Keys of the sources "All sources" can ask now: they search, and need no key or have one saved."""
    return [k for k, _name, needs, search, setting, _url in SOURCES
            if k != ALL and search and (not needs or settings.get(setting))]


def waiting_for_key(settings):
    """Names of the sources left out of "All sources" until the user adds a free key."""
    return [name for k, name, needs, search, setting, _url in SOURCES if needs and search and not settings.get(setting)]


def interleave(lists):
    """One item from each list in turn, so no single site fills the top of the results."""
    out, lists = [], [list(x) for x in lists if x]
    while lists:
        for x in lists:
            out.append(x.pop(0))
        lists = [x for x in lists if x]
    return out


class AllClient:
    """Asks every usable source for the same words at once and mixes the answers.

    A site that is down, busy or has nothing just contributes nothing: the search fails only
    when every site fails. thumbnail() and download() go to the site the image came from."""

    NAME = "All sources"
    api_key = ""
    TRIES = 2                     # failures in a row before a site is left out of the rest of a search

    def __init__(self, settings, clients=None, **kw):
        self.settings = settings
        self._kw = kw
        self._clients = dict(clients or {})
        self._search = None           # (words, option values) of the search being paged through
        self._next = {}               # source key -> the page of it to ask for next
        self._failed = {}             # source key -> failures in a row
        self._finished = set()        # sources with no more pages for that search
        self.problems = {}            # source key -> message, from the latest find()

    def client_for(self, key):
        if key not in self._clients:
            self._clients[key] = make_client(key, self.settings, **self._kw)
        return self._clients[key]

    def sources(self, query=""):
        keys = searchable(self.settings)
        if not (query or "").strip():
            keys = [k for k in keys if not getattr(CLIENTS[k], "NEEDS_WORDS", False)]
        return keys

    def find(self, query="", page=1, opts=None):
        page = max(1, int(page))
        o = dict(opts or {})
        if (query or "").strip() and o.get("sorting") in (None, "toplist"):
            o["sorting"] = "relevance"          # Wallhaven: best matches for the words, not this month's top
        search = (query, repr(sorted((k, repr(v)) for k, v in o.items() if k != "seed")))
        if page == 1 or search != self._search:
            self._search, self._next, self._failed, self._finished = search, {}, {}, set()
        keys = [k for k in self.sources(query) if k not in self._finished]
        self.problems = {}
        if not keys:
            return Page(items=[], current=page, last=page, total=0)

        def ask(key):
            try:
                return key, self.client_for(key).find(query, self._next.get(key, 1), o), None
            except PhotoError as e:
                return key, None, e

        with ThreadPoolExecutor(max_workers=len(keys)) as pool:
            answers = list(pool.map(ask, keys))
        lists, total, seed, errors = [], 0, None, []
        for key, result, error in answers:
            if error is not None:
                errors.append(error)
                self.problems[key] = str(error)
                self._failed[key] = self._failed.get(key, 0) + 1
                if self._failed[key] >= self.TRIES:
                    self._finished.add(key)             # otherwise the same page of it is asked for next time
                continue
            self._failed.pop(key, None)
            self._next[key] = self._next.get(key, 1) + 1
            lists.append(result.items)
            total += result.total or len(result.items)
            seed = seed or result.seed
            if not result.has_more:
                self._finished.add(key)
        if errors and len(errors) == len(answers) and page == 1:
            raise errors[0]
        more = any(k not in self._finished for k in keys)
        return Page(items=interleave(lists), current=page, last=page + 1 if more else page, total=total, seed=seed)

    def thumbnail(self, wallpaper, kind="thumb"):
        return self.client_for(wallpaper.source).thumbnail(wallpaper, kind)

    def download(self, wallpaper, progress=None):
        return self.client_for(wallpaper.source).download(wallpaper, progress=progress)


CLIENTS = {"wallhaven": wallhaven.Client, "unsplash": UnsplashClient, "pexels": PexelsClient,
           "commons": CommonsClient, "nasa": NasaClient, "artic": ArticClient,
           "cleveland": ClevelandClient, "picsum": PicsumClient, "bing": BingClient}
