"""Tests for the parts of desktop management that do not touch Windows itself."""
import datetime

from deskspan.core import desktop
from deskspan.ui import desktop_tab


def test_rect_key_and_night_hours():
    assert desktop.rect_key((0, 0, 2560.0, 1080)) == "0,0,2560,1080"
    t = datetime.time
    assert desktop.night_now(t(19), t(7), t(23, 30)) and desktop.night_now(t(19), t(7), t(3))
    assert not desktop.night_now(t(19), t(7), t(12)) and not desktop.night_now(t(19), t(7), t(7))
    assert desktop.night_now(t(1), t(5), t(2)) and not desktop.night_now(t(1), t(5), t(6))
    assert not desktop.night_now(t(8), t(8), t(8))          # the same time twice: never dark


def test_options_fill_in_defaults_and_drop_bad_values():
    assert desktop_tab.options({}) == desktop_tab.DEFAULTS
    got = desktop_tab.options({"desktop": {"hidden_taskbars": ["0,0,10,10"], "icons_auto_restore": "yes",
                                           "saver": {"minutes": 3}, "night": "bad", "extra": 1}})
    assert got["taskbars"] == {"0,0,10,10": "hide"} and got["icons_auto_restore"] is False     # the old setting
    got2 = desktop_tab.options({"desktop": {"taskbars": {"1,1,2,2": "hover", "3,3,4,4": "nonsense"}}})
    assert got2["taskbars"] == {"1,1,2,2": "hover"}
    assert got["saver"] == {"enabled": False, "minutes": 3, "seconds": 30}
    assert got["night"] == desktop_tab.DEFAULTS["night"] and "extra" not in got
    assert desktop_tab.DEFAULTS["saver"]["minutes"] == 10     # the defaults themselves were not changed


def test_icon_positions_are_kept_per_monitor_arrangement():
    class M:
        def __init__(self, rect):
            self.rect = rect

    class Lay:
        monitors = [M((2560, 0, 4480, 1080)), M((0, 0, 2560, 1080))]
    assert desktop_tab.arrangement_key(Lay) == "0,0,2560,1080;2560,0,4480,1080"
    assert desktop_tab.arrangement_key(None) == ""


def test_guide_tour_names_every_tab():
    """The guide's 'what does what' list must match the tabs the window really has."""
    import re
    from deskspan.ui import welcome
    source = open(welcome.__file__.replace("welcome.py", "app.py"), encoding="utf-8").read()
    tabs = re.findall(r'\(self\.\w+, "([^"]+)"\)', source)
    assert tabs and [name for name, _what in welcome.TOUR] == tabs


def test_hover_taskbar_comes_up_at_the_edge_and_leaves_after_a_moment():
    main = {"hwnd": 1, "monitor": (0, 0, 2560, 1080), "rect": (0, 1032, 2560, 1080)}
    top = {"hwnd": 2, "monitor": (383, -1080, 2303, 0), "rect": (383, -48, 2303, 0)}
    side = {"hwnd": 3, "monitor": (2560, -1785, 5120, 1095), "rect": (2560, 1023, 5120, 1095)}
    modes = {"383,-1080,2303,0": "hover", "2560,-1785,5120,1095": "hide"}       # the main one: always there
    assert desktop.edge_zone(top["rect"], top["monitor"]) == (383, -3, 2303, 0)
    assert desktop.edge_zone((0, 0, 2560, 48), (0, 0, 2560, 1080)) == (0, 0, 2560, 3)          # a taskbar at the top
    assert desktop.edge_zone((0, 0, 60, 1080), (0, 0, 2560, 1080)) == (0, 0, 3, 1080)          # and at the left
    h = desktop.HoverBars(leave=0.7, rest=0.35)
    bars = [main, top, side]
    assert h.wanted(bars, modes, (1000, -500), 0.0) == {1: True, 2: False, 3: False}           # mouse mid-screen
    # the top monitor's taskbar edge borders the main screen: crossing it does not call the taskbar up
    assert h.wanted(bars, modes, (1000, -1), 1.0)[2] is False
    assert h.wanted(bars, modes, (1000, 40), 1.1)[2] is False
    # resting where the taskbar would be does
    assert h.wanted(bars, modes, (1000, -20), 2.0)[2] is False
    assert h.wanted(bars, modes, (1000, -22), 2.2)[2] is False
    assert h.wanted(bars, modes, (1000, -22), 2.4)[2] is True
    assert h.wanted(bars, modes, (1000, -300), 2.8)[2] is True                                 # just left: not yet
    assert h.wanted(bars, modes, (1000, -300), 3.2)[2] is False                                # 0.7 s away: hides
    h.wanted(bars, modes, (1000, -20), 4.0)
    h.wanted(bars, modes, (1000, -20), 4.4)
    assert h.wanted(bars, modes, (1000, -600), 9.0, held=True)[2] is True                      # Start is open: stays
    assert h.wanted(bars, modes, (1000, -600), 9.5)[2] is True
    assert h.wanted(bars, modes, (1000, -600), 10.3)[2] is False
    # an outer edge (nothing beyond it): touching it is enough
    modes2 = {"2560,-1785,5120,1095": "hover"}
    assert h.wanted(bars, modes2, (3000, 500), 20.0)[3] is False
    assert h.wanted(bars, modes2, (3000, 1094), 20.1)[3] is True
    assert h.wanted(bars, {}, (0, 0), 30.0) == {1: True, 2: True, 3: True}                     # no choices: all shown
