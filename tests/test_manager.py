"""Tests for set kinds, library details, history, rotation rules and the Wallhaven feed."""
import datetime
import os
import random

import pytest
from PIL import Image

from deskspan.core import compose, layout as L, library, manager, wallhaven, wallpaper

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENCE = os.path.join(HERE, "fixtures", "reference_layout.json")


@pytest.fixture()
def ref():
    return L.load_layout_file(REFERENCE)


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKSPAN_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture()
def applied(monkeypatch):
    """Record wallpaper applies instead of touching the desktop."""
    calls = []

    def fake_apply(wanted):
        calls.append(wanted)
        return ["set %s" % w[1] for w in wanted]
    monkeypatch.setattr(wallpaper, "apply_files", fake_apply)
    return calls


def make_set(ref, name, **kw):
    tiles = compose.tiles_color(ref, "#203040", "#203040", "none", scale=0.05)
    return library.create_set(name, tiles, ref, kind="color", **kw)


# ---------------------------------------------------------------- compose

def test_fit_box_modes():
    # 2000x1000 image on a 1000x1000 screen
    src, dst = compose.fit_box((2000, 1000), (1000, 1000), "fill")
    assert dst == (0, 0, 1000, 1000)
    assert src == pytest.approx((500, 0, 1500, 1000))
    src, dst = compose.fit_box((2000, 1000), (1000, 1000), "fit")
    assert src == (0, 0, 2000, 1000) and dst == (0, 250, 1000, 750)
    src, dst = compose.fit_box((2000, 1000), (1000, 1000), "fill", fx=0.0)
    assert src[0] == 0
    src, dst = compose.fit_box((400, 300), (1000, 1000), "center")
    assert dst == (300, 350, 700, 650)
    assert compose.fit_upscale((1000, 500), (2000, 2000), "fill") == 4.0


def test_tiles_each_same_and_color(ref, tmp_path):
    img = tmp_path / "a.png"
    Image.new("RGB", (800, 400), (255, 0, 0)).save(img)
    keys = [m.key for m in ref.monitors]
    slots = {keys[0]: compose.Slot(path=str(img), fit="fit", background="#00ff00")}
    tiles = compose.tiles_each(slots, ref, scale=0.1)
    assert set(tiles) == set(keys)
    for m in ref.monitors:
        assert tiles[m.key].size == (int(m.px_w * 0.1), int(m.px_h * 0.1))
    assert tiles[keys[1]].getpixel((1, 1)) == (0, 0, 0)          # no image: background
    same = compose.tiles_same(Image.open(img).convert("RGB"), ref, "fill", scale=0.1)
    assert all(t.getpixel((2, 2))[0] > 200 for t in same.values())
    grad = compose.tiles_color(ref, "#000000", "#ffffff", "vertical", scale=0.1)
    # the top-most monitor is darker at its top than the bottom-most monitor at its bottom
    top = min(ref.monitors, key=lambda m: m.y_in)
    bottom = max(ref.monitors, key=lambda m: m.y_in + m.h_in)
    t, b = grad[top.key], grad[bottom.key]
    assert t.getpixel((t.width // 2, 0))[0] < b.getpixel((b.width // 2, b.height - 1))[0]
    horiz = compose.gradient_canvas(ref, (0, 0, 0), (255, 255, 255), "horizontal")
    assert horiz.getpixel((0, horiz.height // 2))[0] < horiz.getpixel((horiz.width - 1, horiz.height // 2))[0]


def test_adjustments():
    tile = Image.new("RGB", (40, 40), (200, 100, 50))
    assert compose.adjust_tile(tile, compose.Adjust(), 100) is tile
    dark = compose.adjust_tile(tile, compose.Adjust(brightness=0.5), 100)
    assert dark.getpixel((5, 5))[0] == pytest.approx(100, abs=2)
    grey = compose.adjust_tile(tile, compose.Adjust(grayscale=True), 100).getpixel((5, 5))
    assert grey[0] == grey[1] == grey[2]
    a = compose.Adjust(brightness=0.8, blur_in=0.1)
    assert compose.Adjust.from_dict(a.to_dict()) == a
    assert compose.parse_color("#0f0") == (0, 255, 0)
    assert compose.color_hex((1, 2, 255)) == "#0102ff"


# ---------------------------------------------------------------- library details

def test_favorite_tags_rename_and_filters(ref, applied):
    a = make_set(ref, "alpha", tags=["day"])
    make_set(ref, "beta", favorite=True)
    library.update_set("alpha", tags=["day", " night ", ""])
    assert library.load_set("alpha").tags == ["day", "night"]
    sets = library.list_sets()
    assert [s.name for s in library.filter_sets(sets, "favorites")] == ["beta"]
    assert [s.name for s in library.filter_sets(sets, "tag:night")] == ["alpha"]
    assert [s.name for s in library.filter_sets(sets, "untagged")] == ["beta"]
    assert [s.name for s in library.filter_sets(sets, "all", "NIGHT")] == ["alpha"]
    assert library.all_tags() == ["day", "night"]
    assert [s.name for s in library.sort_sets(sets, "favorites")] == ["beta", "alpha"]

    library.apply_set("alpha")
    new = library.rename_set("alpha", "gamma")
    assert new == "gamma" and library.current_set() == "gamma" and library.history() == ["gamma"]
    assert library.load_set("alpha") is None and library.load_set("gamma").tags == ["day", "night"]
    assert library.rename_set("gamma", "beta") == "beta (2)"      # never overwrites
    assert a.kind == "color"


def test_edit_replaces_but_keeps_details(ref, applied):
    make_set(ref, "pic", tags=["x"], favorite=True)
    library.apply_set("pic")
    tiles = compose.tiles_color(ref, "#ffffff", "#ffffff", "none", scale=0.05)
    info = library.create_set("pic", tiles, ref, kind="color", replace="pic")
    assert info.name == "pic" and info.favorite and info.tags == ["x"]
    assert [s.name for s in library.list_sets()] == ["pic"]
    assert library.current_set() == "pic"


def test_history_and_previous(ref, applied):
    for n in ("a", "b", "c"):
        make_set(ref, n)
        library.apply_set(n)
    assert library.history() == ["a", "b", "c"]
    name, _ = library.previous()
    assert name == "b" and library.current_set() == "b"
    name, _ = library.previous()
    assert name == "a"
    with pytest.raises(wallpaper.WallpaperError):
        library.previous()


def test_shuffle_plays_each_once(ref, applied):
    for n in ("a", "b", "c", "d"):
        make_set(ref, n)
    rng = random.Random(4)
    seen = [library.rotate("all", "shuffle", rng=rng)[0] for _ in range(4)]
    assert sorted(seen) == ["a", "b", "c", "d"]
    assert library.rotate("all", "shuffle", rng=rng)[0] != seen[-1]   # a new round never repeats at once


def test_rotate_sources_and_fit(ref, applied):
    make_set(ref, "a", tags=["night"])
    make_set(ref, "b")
    assert library.rotate("tag:night")[0] == "a"
    assert library.rotate("tag:night")[0] == "a"
    with pytest.raises(wallpaper.WallpaperError):
        library.rotate("favorites")
    rects = [tuple(m.rect) for m in ref.monitors]
    assert library.load_set("a").fits(rects)
    assert not library.load_set("a").fits(rects[:1])


def test_prune_auto_keeps_favorites_and_current(ref, applied):
    for i in range(5):
        make_set(ref, "w%d" % i, tags=[library.AUTO_TAG])
    library.update_set("w0", favorite=True)
    library.apply_set("w1")
    removed = library.prune_auto(2)
    left = [s.name for s in library.list_sets()]
    assert "w0" in left and "w1" in left
    assert removed == ["w2"]      # w1 is on the desktop, w0 is a favourite: keep the newest 2 of the rest


# ---------------------------------------------------------------- rotation rules

def test_schedule_picks_source():
    rot = manager.rotation_settings({"rotation": {"source": "all", "schedule": [
        {"at": "07:00", "source": "tag:day"}, {"at": "19:30", "source": "tag:night"}, {"at": "bad", "source": "x"}]}})
    assert len(rot["schedule"]) == 2
    at = lambda h, m: datetime.datetime(2026, 1, 1, h, m)   # noqa: E731
    assert manager.active_source(rot, at(6, 59)) == "tag:night"
    assert manager.active_source(rot, at(7, 0)) == "tag:day"
    assert manager.active_source(rot, at(23, 0)) == "tag:night"
    assert manager.next_rule_time(rot, at(8, 0)) == at(19, 30)
    assert manager.next_rule_time(rot, at(20, 0)) == datetime.datetime(2026, 1, 2, 7, 0)
    assert manager.active_source(manager.rotation_settings({}), at(1, 0)) == "all"


def test_rotation_settings_migrates_old_minutes():
    assert manager.rotation_settings({"rotation_minutes": 45})["minutes"] == 45
    assert manager.rotation_settings({"rotation": {"wallhaven": {"query": "x"}}})["wallhaven"]["keep"] == 20


class FakeClient:
    def __init__(self, tmp_path, ids):
        self.tmp_path, self.ids, self.searches = tmp_path, ids, []

    def search(self, params):
        self.searches.append(params)
        items = [wallhaven.Wallpaper(id=i, page_url="https://wallhaven.cc/w/" + i,
                                     image_url="https://w.wallhaven.cc/x/%s.jpg" % i, thumb_url="", preview_url="",
                                     size=(6000, 3400)) for i in self.ids]
        return wallhaven.Page(items=items)

    def download(self, w, progress=None):
        path = self.tmp_path / ("%s.jpg" % w.id)
        Image.new("RGB", (600, 340), (10, 20, 30)).save(path)
        return str(path)


def test_wallhaven_feed_never_repeats(ref, tmp_path, applied):
    client = FakeClient(tmp_path, ["aa", "bb"])
    settings = {"rotation": {"source": "wallhaven", "wallhaven": {"query": "space", "keep": 5}}}
    n1, _ = manager.next_wallpaper(settings, layout=ref, client=client)
    n2, _ = manager.next_wallpaper(settings, layout=ref, client=client)
    assert (n1, n2) == ("wallhaven-aa", "wallhaven-bb")
    info = library.load_set(n1)
    assert library.AUTO_TAG in info.tags and info.source_url.endswith("/aa")
    p = client.searches[0]
    assert p["q"] == "space" and p["purity"] == "100" and "atleast" in p


def test_import_images(ref, tmp_path):
    folder = tmp_path / "pics"
    folder.mkdir()
    for n in ("one", "two"):
        Image.new("RGB", (900, 500), (1, 2, 3)).save(folder / ("%s.jpg" % n))
    (folder / "notes.txt").write_text("x")
    (folder / "broken.png").write_bytes(b"not an image")
    files = manager.image_files(str(folder))
    assert len(files) == 3
    created, errors = manager.import_images(files, ref, kind="same", tags=["imported"])
    assert sorted(created) == ["one", "two"] and len(errors) == 1
    assert library.load_set("one").tags == ["imported"] and library.load_set("one").editable()


def test_launch_command_points_at_launcher():
    cmd = manager.launch_command("--tray")
    assert cmd.endswith("--tray") and "DeskSpan.pyw" in cmd
