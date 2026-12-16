"""Daily image feeds that need no account: Bing's image of the day, NASA's Astronomy
Picture of the Day and Wikimedia Commons' Picture of the Day. Each gives one picture a
day; DeskSpan cuts it for the desk once and keeps it in the library (tag 'daily').

Only the feed's public address is contacted, with a generic DeskSpan User-Agent (with
the project's address, as Wikimedia asks of tools).
"""
import datetime
import json
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .. import APP_NAME, __version__
from . import paths

USER_AGENT = "%s/%s (desktop wallpaper tool; https://github.com/Neuron89/deskspan)" % (APP_NAME, __version__)
TIMEOUT = 20
FEEDS = [("bing", "Bing image of the day"), ("apod", "NASA Astronomy Picture of the Day"),
         ("wikimedia", "Wikimedia Commons picture of the day")]
FEED_KEYS = tuple(k for k, _ in FEEDS)
DAILY_TAG = "daily"
_HOSTS = {"bing": ("www.bing.com", "bing.com"), "apod": ("api.nasa.gov", "apod.nasa.gov"),
          "wikimedia": ("api.wikimedia.org", "upload.wikimedia.org")}


class FeedError(Exception):
    pass


@dataclass
class Daily:
    feed: str
    date: str          # YYYY-MM-DD
    title: str
    image_url: str
    page_url: str

    @property
    def set_name(self):
        return "%s-%s" % (self.feed, self.date)


def _get(url, feed, limit=4 * 1024 * 1024):
    host = urllib.parse.urlsplit(url).hostname or ""
    if urllib.parse.urlsplit(url).scheme != "https" or not any(host == h or host.endswith("." + h) for h in _HOSTS[feed]):
        raise FeedError("Refusing to fetch %s for the %s feed." % (host or url, feed))
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    from .wallhaven import _CheckedRedirects
    opener = urllib.request.build_opener(_CheckedRedirects(_HOSTS[feed]))   # redirects stay on the feed's hosts
    try:
        with opener.open(req, timeout=TIMEOUT) as r:
            data = r.read(limit + 1)
    except Exception as e:
        raise FeedError("Cannot reach %s: %s" % (host, e))
    if len(data) > limit:
        raise FeedError("The answer from %s was larger than expected." % host)
    return data


# ---------------------------------------------------------------- parsing (separate so it can be tested)

def parse_bing(data, today=None):
    try:
        img = json.loads(data)["images"][0]
        base = img["urlbase"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise FeedError("Bing sent an answer this version does not understand.")
    if not re.fullmatch(r"/th\?id=[\w.\-]+", base):
        raise FeedError("Bing sent an unexpected image address.")
    start = str(img.get("startdate") or "")
    date = "%s-%s-%s" % (start[:4], start[4:6], start[6:8]) if re.fullmatch(r"\d{8}", start) else \
        (today or datetime.date.today()).isoformat()
    page = img.get("copyrightlink") or "https://www.bing.com"
    if not str(page).startswith("https://"):
        page = "https://www.bing.com"
    return Daily("bing", date, str(img.get("title") or img.get("copyright") or "Bing"),
                 "https://www.bing.com%s_UHD.jpg" % base, page)


def parse_apod(data):
    try:
        d = json.loads(data)
    except ValueError:
        raise FeedError("NASA sent an answer this version does not understand.")
    if d.get("media_type") != "image":
        raise FeedError("Today's NASA picture is a video, so there is no image today.")
    url = d.get("hdurl") or d.get("url") or ""
    date = str(d.get("date") or "")
    if not url.startswith("https://") or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise FeedError("NASA sent an unexpected answer.")
    page = "https://apod.nasa.gov/apod/ap%s%s%s.html" % (date[2:4], date[5:7], date[8:10])
    return Daily("apod", date, str(d.get("title") or "Astronomy Picture of the Day"), url, page)


def parse_wikimedia(data, day):
    """The Commons Picture of the Day from Wikimedia's featured-content feed for a date."""
    try:
        img = json.loads(data)["image"]
        src = img["image"]["source"]
    except (ValueError, KeyError, TypeError):
        raise FeedError("Wikimedia has no picture of the day for %s yet." % day.isoformat())
    parts = urllib.parse.urlsplit(str(src))
    if parts.scheme != "https" or parts.hostname != "upload.wikimedia.org" or \
            not parts.path.lower().endswith((".jpg", ".jpeg", ".png")):
        raise FeedError("Today's Wikimedia picture is not a photo DeskSpan can use.")
    src = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))   # drop tracking parameters
    page = str(img.get("file_page") or "")
    if not page.startswith("https://commons.wikimedia.org/"):
        page = "https://commons.wikimedia.org/wiki/Commons:Picture_of_the_day"
    desc = img.get("description") if isinstance(img.get("description"), dict) else {}
    title = re.sub(r"<[^>]+>", "", str(desc.get("text") or img.get("title") or "Picture of the day"))[:200]
    return Daily("wikimedia", day.isoformat(), title.strip() or "Picture of the day", src, page)


def _wikimedia(day):
    url = "https://api.wikimedia.org/feed/v1/wikipedia/en/featured/%04d/%02d/%02d" % (day.year, day.month, day.day)
    return parse_wikimedia(_get(url, "wikimedia"), day)


# ---------------------------------------------------------------- fetching

def today(feed, nasa_key=""):
    if feed == "bing":
        return parse_bing(_get("https://www.bing.com/HPImageArchive.aspx?format=js&idx=0&n=1&mkt=en-US", "bing"))
    if feed == "apod":
        key = urllib.parse.quote(nasa_key or "DEMO_KEY")
        return parse_apod(_get("https://api.nasa.gov/planetary/apod?api_key=%s" % key, "apod"))
    if feed == "wikimedia":
        day = datetime.date.today()
        try:
            return _wikimedia(day)
        except FeedError:          # early in the day the feed may not have today's yet
            return _wikimedia(day - datetime.timedelta(days=1))
    raise FeedError("unknown feed '%s'" % feed)


def download(daily):
    folder = os.path.join(paths.data_dir(), "cache", "daily")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "%s.jpg" % daily.set_name)
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        return path
    data = _get(daily.image_url, daily.feed, limit=60 * 1024 * 1024)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    # keep the cache small: the library holds the cut sets
    files = sorted((os.path.join(folder, f) for f in os.listdir(folder)), key=os.path.getmtime)
    for old in files[:-10]:
        try:
            os.remove(old)
        except OSError:
            pass
    return path
