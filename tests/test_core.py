"""Unit tests for the maths: layout model, seeding, crop rectangles, grid scene, matching."""
import json
import os

import pytest

from deskspan.core import cut, detect, grid, layout as L, library, rotation, wallpaper

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENCE = os.path.join(HERE, "fixtures", "reference_layout.json")


@pytest.fixture()
def ref():
    return L.load_layout_file(REFERENCE)


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    """Never touch the real data folder from tests."""
    monkeypatch.setenv("DESKSPAN_DATA_DIR", str(tmp_path / "data"))


def approx(values, tol=0.01):
    return pytest.approx(values, abs=tol)


# ---------------------------------------------------------------- layout

def test_reference_canvas(ref):
    w, h = ref.canvas_size()
    assert w == pytest.approx(50.3628, abs=1e-3)
    assert h == pytest.approx(28.0816, abs=1e-3)
    uw = ref.get("ultrawide-bottom")
    assert (uw.w_in, uw.h_in) == approx((31.3264, 13.2158), 1e-3)
    assert ref.get("right-tall").diagonal_in == pytest.approx(27.6, abs=0.01)


def test_ppi_helpers():
    assert L.ppi_from_diagonal(2560, 1080, 34) == pytest.approx(81.72, abs=0.01)
    assert L.ppi_from_diagonal(1920, 1080, 27) == pytest.approx(81.59, abs=0.01)
    assert L.ppi_from_size_mm(1920, 1080, 597.7, 336.2) == pytest.approx(81.59, abs=0.05)
    with pytest.raises(ValueError):
        L.ppi_from_diagonal(1920, 1080, 0)


def test_normalise_and_roundtrip(ref, tmp_path):
    moved = ref.copy()
    for m in moved.monitors:
        m.x_in -= 7.25
        m.y_in += 3.5
    assert moved.canvas_size() == approx(ref.canvas_size(), 1e-9)
    moved.normalise()
    assert moved.bounds()[:2] == approx((0, 0), 1e-9)
    moved.name = "desk"
    path = L.save_profile(moved)
    assert os.path.dirname(path) == os.path.join(str(tmp_path / "data"), "profiles")
    again = L.load_profile("desk")
    assert again.matches(ref)
    for a, b in zip(again.monitors, ref.monitors):
        assert (a.x_in, a.y_in, a.ppi) == approx((b.x_in, b.y_in, b.ppi), 1e-3)
    assert L.list_profiles() == ["desk"]


def test_seed_from_windows_arrangement(ref):
    lay = ref.copy()
    for m in lay.monitors:
        m.x_in = m.y_in = 0.0
    lay.get("ultrawide-bottom").primary = True
    L.seed_from_windows(lay, gap_in=0.6)
    uw, top, tall = lay.get("ultrawide-bottom"), lay.get("top-27"), lay.get("right-tall")
    # the 27 sits above the ultrawide, 383 px in from its left edge
    assert top.x_in - uw.x_in == pytest.approx(383 / 81.7203, abs=0.01)
    assert uw.y_in - (top.y_in + top.h_in) == pytest.approx(0.6)
    # the tall one is to the right; its bottom is 15 px below the ultrawide's, as arranged in Windows
    assert tall.x_in - (uw.x_in + uw.w_in) == pytest.approx(0.6)
    assert (tall.y_in + tall.h_in) - (uw.y_in + uw.h_in) == pytest.approx(15 / 81.7203, abs=0.01)
    assert min(m.x_in for m in lay.monitors) == pytest.approx(0)
    assert min(m.y_in for m in lay.monitors) == pytest.approx(0)


def test_seed_two_equal_monitors_side_by_side():
    lay = L.Layout([
        L.Monitor("a", 1920, 1080, ppi=92.0, rect=(0, 0, 1920, 1080), primary=True),
        L.Monitor("b", 1920, 1080, ppi=92.0, rect=(-1920, 200, 0, 1280)),
    ])
    L.seed_from_windows(lay, gap_in=0.5)
    a, b = lay.monitors
    assert a.x_in - (b.x_in + b.w_in) == pytest.approx(0.5)
    assert b.y_in - a.y_in == pytest.approx(200 / 92.0)


def test_carry_over(ref):
    fresh = ref.copy()
    for m in fresh.monitors:
        m.ppi, m.x_in, m.y_in = 96.0, 0.0, 0.0
    assert L.carry_over(fresh, ref)
    assert fresh.get("right-tall").x_in == pytest.approx(32.0264)
    fresh.monitors[0].rect = (5, 5, 2565, 1085)
    assert not L.carry_over(fresh, ref)


# ---------------------------------------------------------------- cut

# Values produced by the hand-built reference script for a 10000 x 6000 source.
EXPECTED = {
    "ultrawide-bottom": ((0.0, 3054.604, 6220.135, 5678.724), 0.4116),
    "top-27": ((771.74, 212.072, 5436.841, 2836.191), 0.4116),
    "right-tall": ((6359.133, 1691.953, 10000.0, 5787.928), 0.7031),
}


def test_crop_rects_match_reference(ref):
    pieces = {p.key: p for p in cut.crop_rects(ref, (10000, 6000))}
    assert set(pieces) == set(EXPECTED)
    for key, (box, upscale) in EXPECTED.items():
        assert pieces[key].box == approx(box, 0.01)
        assert pieces[key].upscale == pytest.approx(upscale, abs=1e-4)
        assert not pieces[key].warn
    assert pieces["right-tall"].size == (2560, 2880)


def test_crop_is_independent_of_canvas_origin(ref):
    moved = ref.copy()
    for m in moved.monitors:
        m.x_in += 11.0
        m.y_in -= 4.0
    a = cut.crop_rects(ref, (10000, 6000))
    b = cut.crop_rects(moved, (10000, 6000))
    for p, q in zip(a, b):
        assert p.box == approx(q.box, 1e-6)


def test_crop_same_density_everywhere_and_inside_image(ref):
    for crop in (cut.Crop(), cut.Crop(2.0, 0.0, 1.0), cut.Crop(1.5, 0.3, 0.8), cut.Crop(99, -3, 7)):
        s, ox, oy = cut.source_density(ref, (7000, 5000), crop)
        for p in cut.crop_rects(ref, (7000, 5000), crop):
            m = ref.get(p.key)
            l, t, r, b = p.box
            assert (r - l) / m.w_in == pytest.approx(s)
            assert (b - t) / m.h_in == pytest.approx(s)
            assert l >= -1e-6 and t >= -1e-6 and r <= 7000 + 1e-6 and b <= 5000 + 1e-6


def test_upscale_warning(ref):
    small = cut.crop_rects(ref, (3840, 2160))
    warned = {p.key for p in cut.upscale_warnings(small)}
    assert warned == {"right-tall"}          # 139.6 ppi from ~76 source px/in is about 1.8x
    zoomed = cut.crop_rects(ref, (10000, 6000), cut.Crop(zoom=2.0))
    assert {p.key for p in cut.upscale_warnings(zoomed)} == {"right-tall"}  # 0.70 * 2 = 1.41
    assert not cut.upscale_warnings(cut.crop_rects(ref, (10000, 6000)))


def test_cut_image_and_library(ref, tmp_path):
    from PIL import Image
    im = Image.new("RGB", (2000, 1200))
    px = im.load()
    for x in range(2000):
        for y in range(0, 1200, 7):
            px[x, y] = (x % 256, y % 256, (x // 8) % 256)
    tiles = cut.cut_image(im, ref)
    assert {k: t.size for k, t in tiles.items()} == {
        "ultrawide-bottom": (2560, 1080), "top-27": (1920, 1080), "right-tall": (2560, 2880)}
    ref.name = "desk"
    info = library.create_set("My set: one?", tiles, ref, cut.Crop(), source=r"C:\somewhere\picture.jpg")
    assert info.name == "My set_ one_"
    assert info.source == "picture.jpg"
    assert os.path.isfile(info.preview)
    sets = library.list_sets()
    assert [s.name for s in sets] == [info.name]
    assert sorted(r for r, _ in sets[0].wanted()) == sorted(tuple(m.rect) for m in ref.monitors)
    second = library.create_set("My set: one?", tiles, ref)
    assert second.name == "My set_ one_ (2)"
    library.delete_set(info.name)
    assert [s.name for s in library.list_sets()] == [second.name]


def test_next_name_wraps():
    assert library.next_name(["a", "b", "c"], "a") == "b"
    assert library.next_name(["a", "b", "c"], "c") == "a"
    assert library.next_name(["a", "b", "c"], "gone") == "a"
    assert library.next_name([], "a") is None


# ---------------------------------------------------------------- wallpaper matching

def test_match_files_by_rect_ignores_extra_monitors():
    live = [("p1", (0, 0, 2560, 1080)), ("p2", (2560, -1785, 5120, 1095)), ("p3", (383, -1080, 2303, 0)),
            ("p4", (-1280, 0, 0, 1024))]
    wanted = [((383, -1080, 2303, 0), "top.jpg"), ((0, 0, 2560, 1080), "uw.jpg"), ((2560, -1785, 5120, 1095), "tall.jpg")]
    pairs, unmatched = wallpaper.match_files(live, wanted)
    assert {(p, f) for p, _, f in pairs} == {("p1", "uw.jpg"), ("p2", "tall.jpg"), ("p3", "top.jpg")}
    assert unmatched == [(-1280, 0, 0, 1024)]


def test_match_files_falls_back_to_unique_size():
    live = [("p1", (0, 0, 2560, 1080)), ("p2", (2560, -1700, 5120, 1180))]
    wanted = [((0, 0, 2560, 1080), "uw.jpg"), ((2560, -1785, 5120, 1095), "tall.jpg")]
    pairs, _ = wallpaper.match_files(live, wanted)
    assert {(p, f) for p, _, f in pairs} == {("p1", "uw.jpg"), ("p2", "tall.jpg")}
    # two same-size monitors that both moved: ambiguous, so nothing is guessed
    live = [("p1", (10, 0, 1930, 1080)), ("p2", (1930, 0, 3850, 1080))]
    wanted = [((0, 0, 1920, 1080), "a.jpg"), ((1920, 0, 3840, 1080), "b.jpg")]
    assert wallpaper.match_files(live, wanted)[0] == []


# ---------------------------------------------------------------- detection helpers

def _edid(cm=(60, 34), mm=(597, 336), name=b"TEST 27"):
    e = bytearray(128)
    e[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    e[21], e[22] = cm
    if mm:
        e[54], e[55] = 0x3A, 0x02
        e[66], e[67] = mm[0] & 0xFF, mm[1] & 0xFF
        e[68] = ((mm[0] >> 8) << 4) | (mm[1] >> 8)
    e[72:77] = b"\x00\x00\x00\xfc\x00"
    e[77:77 + len(name)] = name
    e[77 + len(name)] = 0x0A
    return bytes(e)


def test_parse_edid():
    info = detect.parse_edid(_edid())
    assert info == {"mm": (597, 336), "name": "TEST 27"}
    assert detect.parse_edid(_edid(mm=None))["mm"] == (600, 340)
    assert detect.parse_edid(_edid(mm=(160, 90)))["mm"] == (600, 340)   # aspect ratio stored instead of a size
    assert detect.parse_edid(b"junk")["mm"] is None
    assert detect.parse_edid(None)["mm"] is None


def test_monitor_from_raw_handles_rotation_and_missing_edid():
    land = detect.monitor_from_raw(0, r"\\.\DISPLAY1", (0, 0, 1920, 1080), True, "", "", _edid())
    assert land.ppi == pytest.approx(81.66, abs=0.1) and land.ppi_source == "edid"
    port = detect.monitor_from_raw(1, r"\\.\DISPLAY2", (1920, 0, 3000, 1920), False, "", "", _edid())
    assert port.edid_mm == (336, 597)
    assert port.ppi == pytest.approx(land.ppi, abs=0.01)
    assert port.w_in == pytest.approx(336 / 25.4, abs=0.05)
    none = detect.monitor_from_raw(2, r"\\.\DISPLAY3", (0, 0, 1920, 1080), False, "", "", None)
    assert none.ppi_source == "default" and none.diagonal_in == pytest.approx(24.0)


# ---------------------------------------------------------------- grid

def test_seams_found_in_reference(ref):
    seams = {(a, b): (kind, cx, cy) for a, b, kind, cx, cy, _ in grid.find_seams(ref)}
    kind, cx, cy = seams[("ultrawide-bottom", "top-27")]
    assert kind == "stack"
    assert cy == pytest.approx(13.2158 + 0.55, abs=0.01)     # middle of the 1.1 in gap
    kind, cx, cy = seams[("ultrawide-bottom", "right-tall")]
    assert kind == "side"
    assert cx == pytest.approx(31.3264 + 0.35, abs=0.01)     # middle of the 0.7 in gap
    assert ("top-27", "right-tall") in seams


def test_scene_is_fixed_on_canvas_while_a_monitor_moves(ref):
    markers = grid.build_markers(ref)
    assert len(markers.circles) >= 3 and len(markers.diagonals) >= 6
    before = grid.build_scene(ref, markers, selected="top-27")
    moved = ref.copy()
    moved.get("top-27").x_in += 0.5
    after = grid.build_scene(moved, markers, selected="top-27")

    def lines(scene):
        return [(i.x0, i.y0, i.x1, i.y1) for i in scene.shared if isinstance(i, grid.Line) and i.width == 0.07]

    assert lines(before) == lines(after)                      # diagonals do not follow the monitor
    assert any(isinstance(i, grid.Rect) for i in after.per_monitor["top-27"])
    assert not any(isinstance(i, grid.Rect) for i in after.per_monitor["right-tall"])
    # grid lines sit on whole inches
    for i in before.shared:
        if isinstance(i, grid.Line) and i.width < 0.07 and i.x0 == i.x1:
            assert float(i.x0).is_integer()


def test_grid_line_lands_on_the_right_pixels(ref):
    """A vertical canvas line at X = 35 in must be drawn at (35 - x) * ppi on the tall monitor."""
    from deskspan.core import grid_pil
    scene = grid.Scene(shared=[grid.Line(35.0, -100, 35.0, 100, (255, 0, 0), 0.02)])
    tall = ref.get("right-tall")
    img = grid_pil.render_monitor(scene, tall)
    assert img.size == (2560, 2880)
    col = round((35.0 - tall.x_in) * tall.ppi)
    assert img.getpixel((col, 1000))[0] == 255
    assert img.getpixel((col - 6, 1000))[0] != 255 and img.getpixel((col + 6, 1000))[0] != 255


def test_full_scene_renders(ref):
    from deskspan.core import grid_pil
    scene = grid.build_scene(ref, grid.build_markers(ref), selected="ultrawide-bottom")
    img = grid_pil.render_canvas(scene, ref, px_per_in=20)
    assert img.size == (1007, 562)
    assert len(img.resize((64, 36)).getcolors(maxcolors=4096)) > 10


# ---------------------------------------------------------------- rotation task

def test_task_xml():
    import datetime
    import xml.dom.minidom
    xml_text = rotation.task_xml(15, r"C:\Program Files\A&B\DeskSpan.exe", "--rotate", datetime.datetime(2030, 1, 2, 3, 4, 5))
    doc = xml.dom.minidom.parseString(xml_text.replace('encoding="UTF-16"', 'encoding="utf-8"').encode("utf-8"))
    assert doc.getElementsByTagName("Interval")[0].firstChild.data == "PT15M"
    assert doc.getElementsByTagName("Command")[0].firstChild.data == r"C:\Program Files\A&B\DeskSpan.exe"
    assert doc.getElementsByTagName("StartBoundary")[0].firstChild.data == "2030-01-02T03:04:05"


def test_fixture_has_no_extra_fields():
    data = json.load(open(REFERENCE, encoding="utf-8"))
    assert set(data) == {"note", "monitors"}
