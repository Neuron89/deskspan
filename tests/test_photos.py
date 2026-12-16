"""Tests for the photo sites besides Wallhaven, the Wikimedia daily feed and the theme chips.

No network: every client gets a fake opener that records the requests it is handed."""
import datetime
import json
import urllib.error
import urllib.parse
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
    assert keys[:2] == ["all", "wallhaven"] and set(keys[1:]) == set(photos.CLIENTS)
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


# ---------------------------------------------------------------- Wikimedia Commons, NASA, museums

def commons_answer(n=1, more=True, **info):
    pages = {}
    for i in range(n):
        ii = {"url": "https://upload.wikimedia.org/wikipedia/commons/9/90/A%d.jpg?utm_source=x" % i, "width": 4032,
              "height": 2688, "size": 123, "mime": "image/jpeg",
              "thumburl": "https://thumb.wikimedia.org/wikipedia/commons/thumb/9/90/A.jpg/500px-A.jpg?utm_source=x",
              "responsiveUrls": {"2": "https://thumb.wikimedia.org/wikipedia/commons/thumb/9/90/A.jpg/960px-A.jpg"},
              "descriptionurl": "https://commons.wikimedia.org/wiki/File:A.jpg",
              "extmetadata": {"Artist": {"value": '<a href="//x">Ann &amp; Bob</a>'}}}
        ii.update(info)
        pages[str(100 + i)] = {"pageid": 100 + i, "index": n - i, "imageinfo": [ii]}
    d = {"query": {"pages": pages}}
    if more:
        d["continue"] = {"gsroffset": 30}
    return d


def test_commons_search_parses_orders_and_pages():
    opener, calls = recorder(commons_answer(3))
    page = photos.CommonsClient(opener=opener, sleep=lambda s: None).find("night city", 2, {})
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(calls[0].full_url).query)
    assert q["gsrsearch"] == ["night city"] and q["gsroffset"] == ["30"] and q["gsrnamespace"] == ["6"]
    assert [w.id for w in page.items] == ["102", "101", "100"]          # the site's own order (index)
    w = page.items[0]
    assert (w.source, w.site, w.size, w.author) == ("commons", "Wikimedia Commons", (4032, 2688), "Ann & Bob")
    assert w.preview_url.endswith("960px-A.jpg") and page.has_more


def test_commons_skips_other_kinds_and_other_hosts():
    assert photos.parse_commons(commons_answer(1, mime="image/svg+xml")) == []
    assert photos.parse_commons(commons_answer(1, url="https://evil.example/A.jpg")) == []
    assert photos.parse_commons(commons_answer(1, url="http://upload.wikimedia.org/A.jpg")) == []
    with pytest.raises(photos.PhotoError):
        photos.parse_commons({"error": {"code": "cirrussearch-too-busy-error"}})


def test_commons_tries_again_when_its_search_is_busy_and_needs_words():
    answers = [{"error": {"code": "cirrussearch-too-busy-error"}}, commons_answer(1, more=False)]
    waits = []
    opener, calls = recorder(lambda req: answers.pop(0))
    client = photos.CommonsClient(opener=opener, sleep=waits.append)
    page = client.find("moon", 1, {})
    assert len(page.items) == 1 and len(calls) == 2 and 1.5 in waits and not page.has_more
    assert client.find("  ", 1, {}).items == [] and len(calls) == 2      # no words: nothing is asked


def nasa_item(nid="PIA1", w=2800, h=1400, ending="jpg", **meta):
    base = "https://images-assets.nasa.gov/image/%s/%s~" % (nid, nid)
    data = {"nasa_id": nid, "center": "JPL", "secondary_creator": "NASA/JPL-Caltech"}
    data.update(meta)
    return {"data": [data], "links": [
        {"href": base + "medium.jpg", "rel": "alternate", "width": 1280, "height": 640},
        {"href": base + "thumb.jpg", "rel": "preview", "width": 640, "height": 320},
        {"href": base + "orig." + ending, "rel": "canonical", "width": w, "height": h, "size": 9}]}


def test_nasa_search_keeps_only_originals_with_a_known_size_and_kind():
    items = [nasa_item("PIA1"), nasa_item("PIA2", w=None, h=None), nasa_item("PIA3", ending="tif"),
             nasa_item("PIA4", secondary_creator="PIA4_file.jpg")]
    answer = {"collection": {"items": items, "metadata": {"total_hits": 318}, "links": [{"rel": "next"}]}}
    opener, calls = recorder(answer)
    page = photos.NasaClient(opener=opener).find("nebula", 1, {})
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(calls[0].full_url).query)
    assert q["q"] == ["nebula"] and q["media_type"] == ["image"]
    assert [w.id for w in page.items] == ["PIA1", "PIA4"] and page.has_more and page.total == 318
    w = page.items[0]
    assert (w.size, w.author, w.page_url) == ((2800, 1400), "NASA/JPL-Caltech", "https://images.nasa.gov/details/PIA1")
    assert w.image_url.endswith("~orig.jpg") and w.thumb_url.endswith("~thumb.jpg")
    assert page.items[1].author == "NASA/JPL"                             # a file name is not a credit
    assert photos.NasaClient(opener=opener).find("", 1, {}).items == []


def test_art_institute_asks_for_every_word_and_public_domain_and_caps_the_width():
    art = {"id": 8980, "title": "Landscape", "artist_title": "Vasily Kandinsky",
           "image_id": "9694ca0c-c4c4-e48d-566f-4d248990cff4", "thumbnail": {"width": 8496, "height": 6694}}
    small = dict(art, id=2, thumbnail={"width": 1000, "height": 500})
    bad = dict(art, id=3, image_id="../../etc")
    opener, calls = recorder({"data": [art, small, bad], "pagination": {"total": 424, "total_pages": 15}})
    page = photos.ArticClient(opener=opener).find("night city", 1, {})
    body = json.loads(urllib.parse.parse_qs(urllib.parse.urlsplit(calls[0].full_url).query)["params"][0])
    must = body["query"]["bool"]["must"][0]["multi_match"]
    assert must["query"] == "night city" and must["operator"] == "and"
    assert {"term": {"is_public_domain": True}} in body["query"]["bool"]["filter"]
    assert [w.id for w in page.items] == ["8980", "2"] and page.total == 424 and page.has_more
    w = page.items[0]
    assert w.size == (3000, 2364) and "/full/3000,/0/default.jpg" in w.image_url and "/full/400,/" in w.thumb_url
    assert page.items[1].size == (1000, 500) and "/full/1000,/" in page.items[1].image_url     # never enlarged
    photos.ArticClient(opener=opener).find("", 1, {})
    body = json.loads(urllib.parse.parse_qs(urllib.parse.urlsplit(calls[1].full_url).query)["params"][0])
    assert body["query"]["bool"]["must"] == []


def test_cleveland_uses_the_print_jpeg():
    def work(i, w="3400", h="2201"):
        base = "https://openaccess-cdn.clevelandart.org/1933.220/1933.220_"
        return {"id": i, "title": "Cloudy Mountains", "url": "https://clevelandart.org/art/1933.220",
                "creators": [{"description": "Mi Youren (Chinese, 1072-1151)"}],
                "images": {"web": {"url": base + "web.jpg", "width": "1263", "height": "817"},
                           "print": {"url": base + "print.jpg", "width": w, "height": h, "filesize": "1446852"},
                           "full": {"url": base + "full.tif", "width": "17333", "height": "11000"}}}
    no_image = {"id": 9, "images": {}}
    opener, calls = recorder({"info": {"total": 61}, "data": [work(1), no_image]})
    page = photos.ClevelandClient(opener=opener).find("mountains", 2, {})
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(calls[0].full_url).query)
    assert q["q"] == ["mountains"] and q["skip"] == ["30"] and q["cc0"] == ["1"]
    assert len(page.items) == 1 and page.has_more and page.total == 61
    w = page.items[0]
    assert w.size == (3400, 2201) and w.image_url.endswith("_print.jpg") and w.author.startswith("Mi Youren")
    assert w.site == "Cleveland Museum of Art"


# ---------------------------------------------------------------- all sources at once

class _Site:
    """A stand-in source: pages of Wallpapers, or errors, in the order asked for."""

    def __init__(self, key, pages):
        self.key, self.pages, self.asked = key, list(pages), []

    def find(self, query="", page=1, opts=None):
        self.asked.append((query, page, dict(opts or {})))
        answer = self.pages[page - 1] if page <= len(self.pages) else []
        if isinstance(answer, Exception):
            self.pages[page - 1] = ["again"]            # the next try of the same page works
            raise answer
        items = [wallhaven.Wallpaper(id="%s%d" % (n, page), page_url="", image_url="", thumb_url="", preview_url="",
                                     size=(4000, 2000), source=self.key) for n in answer]
        return wallhaven.Page(items=items, current=page, last=len(self.pages), total=10)

    def thumbnail(self, w, kind="thumb"):
        return "%s thumb %s" % (self.key, w.id)

    def download(self, w, progress=None):
        return "%s file %s" % (self.key, w.id)


def test_all_sources_lists_what_can_search_now():
    assert photos.searchable({}) == ["wallhaven", "commons", "nasa", "artic", "cleveland"]
    assert photos.searchable({"pexels_api_key": "k"}) == ["wallhaven", "pexels", "commons", "nasa", "artic", "cleveland"]
    assert photos.waiting_for_key({}) == ["Unsplash", "Pexels"]
    assert photos.waiting_for_key({"unsplash_access_key": "u", "pexels_api_key": "p"}) == []
    assert photos.interleave([[1, 2, 3], [], ["a"], ["x", "y"]]) == [1, "a", "x", 2, "y", 3]
    assert isinstance(photos.make_client("all", {}), photos.AllClient)
    # without search words only the sources that can browse are asked
    assert photos.AllClient({}).sources("") == ["wallhaven", "artic", "cleveland"]


def test_all_sources_mixes_results_and_pages_each_source_on_its_own():
    sites = {"wallhaven": _Site("wallhaven", [["a", "b"], ["c"]]), "commons": _Site("commons", [["k"]]),
             "nasa": _Site("nasa", [[]]), "artic": _Site("artic", [["p", "q"], ["r"], ["s"]]),
             "cleveland": _Site("cleveland", [photos.PhotoError("down"), ["z"]])}
    client = photos.AllClient({}, clients=sites)
    one = client.find("moon", 1, {"sorting": "toplist"})
    assert [w.name for w in one.items] == ["wallhaven-a1", "commons-k1", "artic-p1", "wallhaven-b1", "artic-q1"]
    assert one.has_more and client.problems == {"cleveland": "down"}
    assert sites["wallhaven"].asked[0][2]["sorting"] == "relevance"       # words given: best matches first
    two = client.find("moon", 2, {"sorting": "toplist"})
    assert [w.name for w in two.items] == ["wallhaven-c2", "artic-r2", "cleveland-again1"]
    assert sites["cleveland"].asked == [("moon", 1, {"sorting": "relevance"})] * 2     # its page 1 again
    assert len(sites["commons"].asked) == 1 and len(sites["nasa"].asked) == 1            # they had finished
    three = client.find("moon", 3, {"sorting": "toplist"})
    assert [w.name for w in three.items] == ["artic-s3", "cleveland-z2"] and not three.has_more
    # the image's own site serves its thumbnail and file
    assert client.thumbnail(one.items[1]) == "commons thumb k1" and client.download(one.items[2]) == "artic file p1"
    # a new search starts every source again
    assert client.find("sun", 1, {}).items and sites["commons"].asked[-1][:2] == ("sun", 1)


def test_all_sources_fails_only_when_every_source_fails():
    sites = {k: _Site(k, [photos.PhotoError("no %s" % k)]) for k in photos.searchable({})}
    client = photos.AllClient({}, clients=sites)
    with pytest.raises(photos.PhotoError):
        client.find("moon", 1, {})
    assert set(client.problems) == set(sites)
