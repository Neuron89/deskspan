"""Platform pieces that can be tested anywhere: macOS display data, points vs pixels, startup entries."""
import plistlib
import sys

import pytest

from deskspan.core import detect, layout as L, manager, mouse


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKSPAN_DATA_DIR", str(tmp_path / "data"))


def mac_desk():
    """MacBook Pro 14 (Retina, 1512x982 points) with a 27-inch 4K display above it (2x, 1920x1080 points)."""
    laptop = detect.mac_monitor_from_raw(0, 1, (0, 0, 1512, 982), (3024, 1964), (302.0, 196.0), True, 0.0,
                                         "Built-in Liquid Retina XDR Display")
    ext = detect.mac_monitor_from_raw(1, 2, (-204, -1080, 1716, 0), (3840, 2160), (597.0, 336.0), False, 0.0, "LG UltraFine")
    lay = L.Layout(monitors=[laptop, ext])
    L.seed_from_windows(lay, gap_in=0.5)
    return lay


def test_mac_monitor_from_raw():
    lay = mac_desk()
    laptop, ext = lay.get("m1"), lay.get("m2")
    assert laptop.ppi == pytest.approx(254.4, abs=0.5)          # 3024 px over 302 mm
    assert laptop.rect_ppi == pytest.approx(laptop.ppi / 2)     # points per inch on a Retina panel
    assert laptop.w_in == pytest.approx(302 / 25.4, abs=0.05)
    assert ext.diagonal_in == pytest.approx(27.0, abs=0.2)
    assert laptop.label.startswith("1  Built-in") and laptop.primary
    # rotated panel: mm reported landscape, screen portrait
    tall = detect.mac_monitor_from_raw(2, 3, (0, 0, 1080, 1920), (1080, 1920), (527.0, 296.0), False, 90.0, "")
    assert tall.edid_mm == (296.0, 527.0) and tall.h_in > tall.w_in
    unknown = detect.mac_monitor_from_raw(3, 4, (0, 0, 1920, 1080), (1920, 1080), (0.0, 0.0), False, 0.0, "")
    assert unknown.ppi_source == "default" and unknown.label == "4  Display"


def test_seeding_uses_points_on_a_mac():
    lay = mac_desk()
    laptop, ext = lay.get("m1"), lay.get("m2")
    # the external display sits above the laptop with the gap between them
    assert ext.y_in + ext.h_in + 0.5 == pytest.approx(laptop.y_in, abs=1e-6)
    # middle of the shared edge (points) is the same physical point on both: centres line up horizontally
    mid_pt = (0 + 1512) / 2
    on_laptop = laptop.x_in + (mid_pt - laptop.rect[0]) / laptop.rect_ppi
    on_ext = ext.x_in + (mid_pt - ext.rect[0]) / ext.rect_ppi
    assert on_laptop == pytest.approx(on_ext, abs=1e-6)


def test_mouse_routing_in_points():
    lay = mac_desk()
    screens = mouse.screens_from_layout(lay)
    laptop = mouse.find_screen(screens, 700, 500)
    assert laptop == 0
    # straight up from the middle of the laptop: lands on the external display near the matching x
    target = mouse.route(screens, laptop, 756, 0, 756, -3)
    assert target is not None and target[1] == -1
    on_laptop_in = lay.get("m1").x_in + 756 / lay.get("m1").rect_ppi
    ext = lay.get("m2")
    landed_in = ext.x_in + (target[0] - ext.rect[0]) / ext.rect_ppi
    assert landed_in == pytest.approx(on_laptop_in, abs=0.05)


def test_windows_rect_ppi_is_ppi():
    m = L.Monitor("a", 2560, 1440, ppi=109.0, rect=(0, 0, 2560, 1440))
    assert m.rect_ppi == 109.0


def test_launch_agent(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(manager.os.path, "expanduser", lambda p: str(tmp_path) if p == "~" else p)
    assert not manager.startup_enabled()
    manager.set_startup(True)
    assert manager.startup_enabled()
    with open(manager._launch_agent_path(), "rb") as f:
        data = plistlib.load(f)
    assert data["RunAtLoad"] and data["ProgramArguments"][-1] == "--tray"
    manager.set_startup(False)
    assert not manager.startup_enabled()
