"""Tests for applying sets made for other monitors: they are fitted to the ones attached now."""
import os

import pytest
from PIL import Image

from deskspan.core import compose, cut, layout as L, library, manager, refit, wallpaper


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKSPAN_DATA_DIR", str(tmp_path / "data"))


def desk(*monitors):
    """Layout from (key, px_w, px_h, ppi, x_in, rect) tuples, all at y 0."""
    return L.Layout([L.Monitor(k, w, h, ppi, x, 0.0, label=k, rect=tuple(r)) for k, w, h, ppi, x, r in monitors],
                    name="test")


HOME = desk(("left", 160, 90, 20.0, 0.0, (0, 0, 160, 90)), ("right", 120, 120, 30.0, 8.5, (160, 0, 280, 120)))
WORK = desk(("solo", 200, 100, 25.0, 0.0, (0, 0, 200, 100)))
WORK_RECTS = [(0, 0, 200, 100)]


@pytest.fixture()
def desktop(monkeypatch):
    """Pretend WORK's monitor is attached and record what would be applied."""
    calls = []

    def fake_apply(wanted):
        pairs, _ = wallpaper.match_files([(None, r) for r in WORK_RECTS], wanted)
        if not pairs:
            raise wallpaper.WallpaperError("no attached monitor matches this set; nothing changed")
        calls.append(wanted)
        return ["set %s" % f for _r, f in wanted]
    monkeypatch.setattr(wallpaper, "apply_files", fake_apply)
    monkeypatch.setattr(wallpaper, "live_rects", lambda: list(WORK_RECTS))
    monkeypatch.setattr(manager, "current_layout", lambda settings=None: (WORK.copy(), ""))
    return calls


def halves(tmp_path, size=(800, 400)):
    """Red left half, blue right half."""
    img = Image.new("RGB", size, (255, 0, 0))
    img.paste((0, 0, 255), (size[0] // 2, 0, size[0], size[1]))
    path = tmp_path / "halves.png"
    img.save(path)
    return str(path)


def span_set(path, name="home-span", keep_source=True):
    image = cut.open_image(path)
    tiles = compose.tiles_span(image, HOME, cut.Crop())
    return library.create_set(name, tiles, HOME, source=path, source_path=path if keep_source else "",
                              source_size=image.size, kind="span", recipe={"crop": {"zoom": 1, "fx": .5, "fy": .5}})


def test_span_set_is_recut_for_other_monitors(tmp_path, desktop):
    span_set(halves(tmp_path))
    report = library.apply_set("home-span")
    assert library.was_fitted(report)
    (rect, f), = desktop[-1]
    assert rect == (0, 0, 200, 100)
    tile = Image.open(f)
    assert tile.size == (200, 100)                                   # the attached monitor's own pixels
    assert tile.getpixel((5, 50))[0] > 200 and tile.getpixel((195, 50))[2] > 200   # cover-fit, centred
    assert library.current_set() == "home-span"
    # the second time the fitted copy is reused, not made again
    mtime = os.path.getmtime(f)
    library.apply_set("home-span")
    assert desktop[-1][0][1] == f and os.path.getmtime(f) == mtime


def test_matching_set_uses_its_own_files(tmp_path, desktop):
    image = cut.open_image(halves(tmp_path))
    library.create_set("work", compose.tiles_span(image, WORK), WORK, kind="span")
    report = library.apply_set("work")
    assert not library.was_fitted(report)
    assert desktop[-1] == library.load_set("work").wanted()


def test_without_source_the_tiles_are_cropped(tmp_path, desktop):
    path = halves(tmp_path)
    span_set(path, keep_source=False)
    report = library.apply_set("home-span")
    assert library.was_fitted(report)
    tile = Image.open(desktop[-1][0][1])
    assert tile.size == (200, 100)
    # no bars: the corners are picture, not black
    assert all(sum(tile.getpixel(p)) > 100 for p in ((0, 0), (199, 0), (0, 99), (199, 99)))


def test_each_and_color_sets_are_made_again(tmp_path, desktop):
    path = halves(tmp_path)
    slots = {"left": compose.Slot(path=path, fit="fill"), "right": compose.Slot(path=path, fit="fit")}
    library.create_set("each", compose.tiles_each(slots, HOME), HOME, kind="each",
                       recipe={"slots": {k: s.to_dict() for k, s in slots.items()}})
    tiles = refit.fitted_tiles(library.load_set("each"), WORK)
    assert set(tiles) == {"solo"} and tiles["solo"].size == (200, 100)
    library.create_set("pattern", compose.tiles_pattern(HOME, ["#ff0000"], "solid"), HOME, kind="color",
                       recipe={"colors": ["#ff0000"], "style": "solid", "angle": 90, "seed": 0})
    assert library.was_fitted(library.apply_set("pattern"))
    r, g, b = Image.open(desktop[-1][0][1]).getpixel((10, 10))
    assert r > 240 and g < 20 and b < 20


def test_rotation_uses_sets_from_another_desk(tmp_path, desktop):
    span_set(halves(tmp_path))
    name, report = manager.next_wallpaper({"rotation": {"source": "all"}}, layout=WORK.copy())
    assert name == "home-span" and library.was_fitted(report)


def test_nearest_monitor_by_place():
    near = refit.nearest_old([(0, 0, 100, 10), (100, 0, 200, 10), (200, 0, 300, 10)],
                             desk(("a", 10, 10, 10, 0.0, (0, 0, 10, 10)), ("b", 10, 10, 10, 5.0, (10, 0, 20, 10))))
    assert near == {"a": 0, "b": 2}
    assert refit.layout_key(HOME) == refit.layout_key(HOME.copy()) != refit.layout_key(WORK)


def test_given_layout_for_other_monitors_is_not_used(tmp_path, desktop):
    span_set(halves(tmp_path))
    library.apply_set("home-span", layout=HOME)       # a stale layout: the attached monitor is detected instead
    assert desktop[-1][0][0] == (0, 0, 200, 100)
