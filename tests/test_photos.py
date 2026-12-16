"""Tests for the photo sites besides Wallhaven, the Wikimedia daily feed and the theme chips.

No network: every client gets a fake opener that records the requests it is handed."""
import datetime
import json
import urllib.error
import urllib.request

import pytest

from deskspan.core import feeds, photos, wallhaven


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKSPAN_DATA_DIR", str(tmp_path / "data"))


class _Resp:
    def __init__(self, body):
        self._body = body

    def read(self, n=-1):
        out, self._body = (self._body, b"") if n < 0 else (self._body[:n], self._body[n:])
        return out

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def recorder(answer):
    """An opener answering every request with answer (bytes, or a function of the request)."""
    calls = []

    def opener(req, timeout=None):
        calls.append(req)
        body = answer(req) if callable(answer) else answer
        return _Resp(body if isinstance(body, bytes) else json.dumps(body).encode("utf-8"))
    return opener, calls


def unsplash_photo(pid="Ab_c-1", w=6000, h=4000, **extra):
    d = {"id": pid, "width": w, "height": h,
         "urls": {"full": "https://images.unsplash.com/photo-1?fm=jpg", "regular": "https://images.unsplash.com/photo-1?w=1080",
                  "small": "https://images.unsplash.com/photo-1?w=400", "thumb": "https://images.unsplash.com/photo-1?w=200"},
         "links": {"html": "https://unsplash.com/photos/abc", "download_location": "https://api.unsplash.com/photos/abc/download"},
         "user": {"name": "Ann Example"}}
    d.update(extra)
    return d


# ---------------------------------------------------------------- Unsplash

def test_unsplash_search_is_safe_and_sends_only_key_and_words():
    answer = {"total": 2, "total_pages": 1, "results": [
        unsplash_photo(), unsplash_photo("plus1", premium=True),
        unsplash_photo("evil", urls={"full": "https://evil.example/x.jpg", "small": "https://images.unsplash.com/a",
                                     "thumb": "https://images.unsplash.com/a"})]}
    opener, calls = recorder(answer)
    c = photos.UnsplashClient("k1", opener=opener)
    page = c.find("night city", 1, {"shape": 1.6})
    assert [w.id for w in page.items] == ["Ab_c-1"]          # Unsplash+ and off-site images are dropped
    w = page.items[0]
    assert w.source == "unsplash" and w.name == "unsplash-Ab_c-1" and w.site == "Unsplash"
    assert w.author == "Ann Example" and "utm_source=DeskSpan" in w.page_url
    req = calls[0]
    assert req.full_url.startswith("https://api.unsplash.com/search/photos?")
    assert "content_filter=high" in req.full_url and "orientation=landscape" in req.full_url
    assert "query=night+city" in req.full_url
    assert req.get_header("Authorization") == "Client-ID k1"
    assert set(k.lower() for k in req.headers) == {"user-agent", "authorization"}
    assert req.get_header("User-agent").startswith("DeskSpan/")


def test_unsplash_needs_a_key_and_reports_downloads(tmp_path):
    with pytest.raises(photos.PhotoError, match="key"):
        photos.UnsplashClient("").find("x")
    opener, calls = recorder(lambda req: b"JPEGDATA" if "images.unsplash.com" in req.full_url else b"{}")
    c = photos.UnsplashClient("k1", opener=opener)
    w = photos.parse_unsplash([unsplash_photo()])[0]
    path = c.download(w)
    assert open(path, "rb").read() == b"JPEGDATA" and path.endswith("unsplash-Ab_c-1.jpg")
    urls = [r.full_url for r in calls]
    assert urls == [w.image_url, "https://api.unsplash.com/photos/abc/download"]   # the download is reported
    assert calls[0].get_header("Authorization") is None                            # no key on image requests


def test_unsplash_random_when_no_words():
    opener, calls = recorder([unsplash_photo()])
    page = photos.UnsplashClient("k1", opener=opener).find("", 1)
    assert "/photos/random?" in calls[0].full_url and "count=30" in calls[0].full_url
    assert page.has_more and len(page.items) == 1


# ---------------------------------------------------------------- Pexels, Picsum, Bing

def test_pexels_search_and_curated():
    photo = {"id": 123, "width": 4000, "height": 4000, "url": "https://www.pexels.com/photo/x-123/",
             "photographer": "Bo", "src": {"original": "https://images.pexels.com/photos/123/a.jpeg",
                                           "large2x": "https://images.pexels.com/photos/123/a.jpeg?w=1880",
                                           "large": "https://images.pexels.com/photos/123/a.jpeg?h=650",
                                           "medium": "https://images.pexels.com/photos/123/a.jpeg?h=350",
                                           "small": "https://images.pexels.com/photos/123/a.jpeg?h=130"}}
    opener, calls = recorder({"photos": [photo], "total_results": 1, "next_page": "https://api.pexels.com/v1/x"})
    c = photos.PexelsClient("pk", opener=opener)
    page = c.find("ocean", 2, {"shape": 1.0})
    assert page.items[0].name == "pexels-123" and page.items[0].author == "Bo" and page.has_more
    assert calls[0].full_url.startswith("https://api.pexels.com/v1/search?") and "orientation=square" in calls[0].full_url
    assert calls[0].get_header("Authorization") == "pk"
    c.find("", 1)
    assert calls[1].full_url.startswith("https://api.pexels.com/v1/curated?")
    with pytest.raises(photos.PhotoError, match="key"):
        photos.PexelsClient("").find("ocean")


def test_picsum_list_and_size_filter():
    rows = [{"id": "10", "author": "Cy", "width": 6000, "height": 4000, "url": "https://unsplash.com/photos/x"},
            {"id": "11", "author": "Di", "width": 640, "height": 480, "url": "https://unsplash.com/photos/y"},
            {"id": "../12", "author": "x", "width": 6000, "height": 4000, "url": "https://unsplash.com/photos/z"}]
    opener, calls = recorder(rows)
    page = photos.PicsumClient(opener=opener).find("ignored", 3, {"atleast": (3000, 1500)})
    assert [w.id for w in page.items] == ["10"]               # too small and odd ids are dropped
    assert page.items[0].image_url == "https://picsum.photos/id/10/6000/4000.jpg"
    assert calls[0].full_url == "https://picsum.photos/v2/list?page=3&limit=30"
    assert not page.has_more                                  # fewer than a full page: the end


def test_bing_recent_days():
    data = {"images": [{"urlbase": "/th?id=OHR.Snow_EN-US123", "copyright": "Snow (c) Someone",
                        "copyrightlink": "https://www.bing.com/search?q=snow"},
                       {"urlbase": "https://evil.example/x"}]}
    opener, calls = recorder(data)
    c = photos.BingClient(opener=opener)
    page = c.find("", 1)
    assert [w.id for w in page.items] == ["OHR.Snow_EN-US123"] and page.has_more
    assert page.items[0].image_url == "https://www.bing.com/th?id=OHR.Snow_EN-US123_UHD.jpg"
    c.find("", 2)
    assert calls[1].full_url.endswith("idx=7")


def test_errors_and_rate_limits_are_readable():
    def forbidden(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
    with pytest.raises(wallhaven.RateLimitError, match="Unsplash"):
        photos.UnsplashClient("k", opener=forbidden).find("x")
    slept = []

    def busy(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
    with pytest.raises(wallhaven.RateLimitError, match="Pexels"):
        photos.PexelsClient("k", opener=busy, sleep=slept.append).find("x")
    assert slept == [2.0, 4.0, 8.0]
    with pytest.raises(photos.PhotoError):
        photos.PicsumClient()._request("https://example.com/x.jpg")


def test_redirects_stay_on_the_sites_hosts():
    handler = wallhaven._CheckedRedirects(photos.PicsumClient.HOSTS)
    req = urllib.request.Request("https://picsum.photos/id/1/10/10.jpg")
    ok = handler.redirect_request(req, None, 302, "Found", {}, "https://fastly.picsum.photos/id/1/10/10.jpg")
    assert ok.full_url.startswith("https://fastly.picsum.photos/")
    with pytest.raises(photos.PhotoError):
        handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/x.jpg")
    with pytest.raises(photos.PhotoError):
        handler.redirect_request(req, None, 302, "Found", {}, "http://picsum.photos/x.jpg")


def test_sources_and_helpers():
    keys = [k for k, *_ in photos.SOURCES]
    assert keys[0] == "wallhaven" and set(keys) == set(photos.CLIENTS)
    c = photos.make_client("unsplash", {"unsplash_access_key": "abc"})
    assert isinstance(c, photos.UnsplashClient) and c.api_key == "abc"
    assert photos.make_client("wallhaven", {}).api_key == ""
    assert photos.orientation(2.4) == "landscape" and photos.orientation(0.6) == "portrait"
    assert photos.suits((4000, 2000), (3000, 1500), 2.0)
    assert not photos.suits((4000, 2000), (5000, 1500))
    assert not photos.suits((1000, 1000), None, 2.4)
    assert wallhaven.Wallpaper("x1", "", "", "", "", (1, 1)).name == "wallhaven-x1"   # unchanged for Wallhaven


def test_themes():
    themes = wallhaven.THEMES
    assert len(themes) == len(set(themes)) >= 25
    for t in ("sci-fi", "fantasy", "cars", "cyberpunk", "landscape", "synthwave", "motorcycles"):
        assert t in themes


# ---------------------------------------------------------------- Wikimedia picture of the day

def test_wikimedia_daily(monkeypatch):
    day = datetime.date(2026, 12, 16)
    body = json.dumps({"image": {"title": "File:Lake.jpg", "file_page": "https://commons.wikimedia.org/wiki/File:Lake.jpg",
                                 "image": {"source": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Lake.jpg"},
                                 "description": {"text": "A <b>lake</b> at dawn"}}}).encode()
    d = feeds.parse_wikimedia(body, day)
    assert d.set_name == "wikimedia-2026-12-16" and d.title == "A lake at dawn"
    assert d.image_url.startswith("https://upload.wikimedia.org/")
    # the live feed adds tracking parameters to the file address (seen 2026-12-16)
    tracked = body.replace(b"Lake.jpg\"}", b"Lake.jpg?utm_source=commons.wikimedia.org&utm_content=original\"}")
    assert feeds.parse_wikimedia(tracked, day).image_url == "https://upload.wikimedia.org/wikipedia/commons/a/ab/Lake.jpg"
    with pytest.raises(feeds.FeedError):
        feeds.parse_wikimedia(b'{"image":{"image":{"source":"https://evil.example/x.jpg"}}}', day)
    with pytest.raises(feeds.FeedError):
        feeds.parse_wikimedia(b'{"image":{"image":{"source":"https://upload.wikimedia.org/x.webm"}}}', day)
    with pytest.raises(feeds.FeedError):
        feeds.parse_wikimedia(b"{}", day)
    with pytest.raises(feeds.FeedError):
        feeds._get("https://example.com/x.jpg", "wikimedia")     # only Wikimedia's own hosts
    asked = []

    def fake_get(url, feed, limit=0):
        asked.append(url)
        return b"{}" if len(asked) == 1 else body          # today's is not out yet: yesterday's is used
    monkeypatch.setattr(feeds, "_get", fake_get)
    got = feeds.today("wikimedia")
    assert got.feed == "wikimedia" and len(asked) == 2
    assert asked[0].startswith("https://api.wikimedia.org/feed/v1/wikipedia/en/featured/")


def test_wikimedia_is_a_rotation_source():
    from deskspan.core import library, manager
    assert "wikimedia" in feeds.FEED_KEYS
    assert library.source_label("wikimedia") == "Wikimedia Commons picture of the day"
    assert "wikimedia" in manager.__doc__
