"""Mouse crossing: routing maths, config file, and that the helper stays free of Qt."""
import os
import subprocess
import sys

import pytest

from deskspan.core import layout as L, mouse
from deskspan.core.mouse import Screen, route

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENCE = os.path.join(HERE, "fixtures", "reference_layout.json")


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKSPAN_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture()
def desk():
    """The author's desk: 28 in 2560x1600 landscape, 28 in 1440x2560 portrait to its right, tops level."""
    return [Screen((0, 0, 2560, 1600), 105.73, 0.0, 0.0, "m1"),
            Screen((2560, 0, 4000, 2560), 100.62, 24.81, 0.0, "m2")]


@pytest.fixture()
def three():
    lay = L.load_layout_file(REFERENCE)
    return {s.key: (i, s) for i, s in enumerate(mouse.screens_from_layout(lay))}, mouse.screens_from_layout(lay)


def expect(along_px, src_origin, src_ppi, src_off, dst_off, dst_ppi, dst_origin):
    along_in = src_off + (along_px - src_origin + 0.5) / src_ppi
    return int(round(dst_origin + (along_in - dst_off) * dst_ppi - 0.5))


# ---------------------------------------------------------------- two-monitor desk

def test_no_crossing_returns_none(desk):
    assert route(desk, 0, 100, 100, 120, 110) is None


def test_right_crossing_lands_at_same_physical_height(desk):
    x, y = route(desk, 0, 2559, 800, 2562, 800)
    assert x == 2560
    assert y == expect(800, 0, 105.73, 0.0, 0.0, 100.62, 0) == 761   # Windows would put it at 800


def test_round_trip_is_stable(desk):
    x, y = route(desk, 0, 2559, 800, 2562, 800)
    back = route(desk, 1, x, y, x - 3, y)
    assert back == (2559, 800)


def test_bottom_of_landscape_maps_into_portrait(desk):
    assert route(desk, 0, 2559, 1599, 2565, 1599) == (2560, expect(1599, 0, 105.73, 0, 0, 100.62, 0))


def test_below_landscape_nearest_and_block(desk):
    # left edge of the portrait screen, far below the bottom of the landscape one
    assert route(desk, 1, 2560, 2000, 2555, 2000, "nearest") == (2559, 1599)
    assert route(desk, 1, 2560, 2000, 2555, 2000, "block") == (2560, 2000)


def test_wall_where_nothing_is_across(desk):
    assert route(desk, 0, 500, 0, 500, -4) == (500, 0)
    assert route(desk, 0, 0, 500, -4, 500, "nearest") == (0, 500)


# ---------------------------------------------------------------- three mismatched monitors

def test_ultrawide_up_to_27(three):
    keys, screens = three
    ui, uw = keys["ultrawide-bottom"]
    ti, top = keys["top-27"]
    x, y = route(screens, ui, 1280, 0, 1280, -3)
    assert y == top.b - 1
    assert x == expect(1280, uw.l, uw.ppi, uw.x, top.x, top.ppi, top.l)
    assert x != 1280 and top.contains(x, y)


def test_ultrawide_right_into_dense_tall(three):
    keys, screens = three
    ui, uw = keys["ultrawide-bottom"]
    ri, tall = keys["right-tall"]
    x, y = route(screens, ui, 2559, 540, 2563, 540)
    assert x == tall.l
    assert y == expect(540, uw.t, uw.ppi, uw.y, tall.y, tall.ppi, tall.t)


def test_gap_corner_nearest_vs_block(three):
    keys, screens = three
    ui, uw = keys["ultrawide-bottom"]
    ti, top = keys["top-27"]
    # x=100 px is about 1.2 in from the left: the 27 inch starts at 3.9 in
    assert route(screens, ui, 100, 0, 100, -2, "nearest") == (top.l, top.b - 1)
    assert route(screens, ui, 100, 0, 100, -2, "block") == (100, 0)


def test_diagonal_through_corner(three):
    keys, screens = three
    ui, uw = keys["ultrawide-bottom"]
    ri, tall = keys["right-tall"]
    x, y = route(screens, ui, 2559, 1079, 2565, 1085)
    assert tall.contains(x, y) and x == tall.l


def test_windows_neighbour_that_is_not_physically_there_is_a_wall():
    a = Screen((0, 0, 1920, 1080), 96, 0, 0)
    b = Screen((1920, 0, 3840, 1080), 96, 0, 12)   # Windows: to the right; desk: underneath
    assert route([a, b], 0, 1919, 500, 1925, 500, "nearest") == (1919, 500)
    x, y = route([a, b], 0, 900, 1079, 900, 1083)       # going down does reach it
    assert b.contains(x, y) and y == b.t


# ---------------------------------------------------------------- config

def test_config_round_trip():
    lay = L.load_layout_file(REFERENCE)
    mouse.write_config(lay, {"enabled": True, "corner_mode": "bogus"})
    cfg = mouse.read_config()
    assert cfg["options"] == {"enabled": True, "corner_mode": "nearest", "bypass_ctrl": True}
    assert mouse.signature_of(cfg["signature"]) == mouse.signature_of(lay.signature())
    got = mouse.screens_from_config(cfg)
    assert [(s.l, s.t, s.r, s.b) for s in got] == [tuple(m.rect) for m in lay.monitors]
    assert got[0].ppi == pytest.approx(lay.monitors[0].ppi, abs=1e-5)


def test_status_and_defaults():
    assert mouse.read_status() == {}
    mouse.write_status(True, "layout matches")
    st = mouse.read_status()
    assert st["active"] is True and st["reason"] == "layout matches" and st["pid"] == os.getpid()
    assert mouse.DEFAULT_OPTIONS == {"enabled": True, "corner_mode": "nearest", "bypass_ctrl": True}


def test_mouse_fix_on_by_default_but_kept_off_when_turned_off():
    assert mouse.normalise_options(None)["enabled"] is True            # new install: no "mouse" setting
    assert mouse.normalise_options({})["enabled"] is True
    assert mouse.normalise_options({"corner_mode": "block"})["enabled"] is True
    assert mouse.normalise_options({"enabled": False})["enabled"] is False   # turned off: stays off


def test_helper_command_from_source():
    cmd = mouse.helper_command()
    assert cmd[-1] == "--mouse" and cmd[-2].endswith("DeskSpan.pyw")


def test_mouse_modules_do_not_import_qt():
    helper = "mousehook" if sys.platform == "win32" else "mousehook_mac"
    code = "import sys; import deskspan.core.mouse, deskspan.core.%s; print('PySide6' in sys.modules)" % helper
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=os.path.dirname(HERE))
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False"
