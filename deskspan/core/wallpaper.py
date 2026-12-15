"""Per-monitor wallpaper through the IDesktopWallpaper COM interface (ctypes only).

Monitors are identified by their desktop rectangle, not by device path: Windows keeps
stale paths for monitors that are no longer connected, and GetMonitorRECT fails on
those (E_FAIL). Such paths are skipped.
"""
import ctypes
import os
import sys
import uuid
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
DWPOS_FILL = 4
_CLSID = "{C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD}"
_IID = "{B92B56A9-8B55-4E14-9A89-0199BBB6F93B}"
# vtable slots after IUnknown's three
_SET_WALLPAPER, _GET_WALLPAPER, _PATH_AT, _PATH_COUNT, _MONITOR_RECT = 3, 4, 5, 6, 7
_SET_POSITION, _GET_POSITION = 10, 11


class _GUID(ctypes.Structure):
    _fields_ = [("d", ctypes.c_ubyte * 16)]

    @classmethod
    def parse(cls, text):
        g = cls()
        ctypes.memmove(g.d, uuid.UUID(text).bytes_le, 16)
        return g


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class WallpaperError(OSError):
    pass


class DesktopWallpaper:
    """Thin wrapper; use as a context manager on the thread that created it."""

    def __init__(self):
        if not IS_WINDOWS:
            raise WallpaperError("per-monitor wallpaper needs Windows 8 or later")
        self._ole32 = ctypes.windll.ole32
        self._ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
        self._ole32.CoCreateInstance.restype = ctypes.c_long
        self._ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        hr = self._ole32.CoInitializeEx(None, 2)  # apartment threaded; S_FALSE / RPC_E_CHANGED_MODE are fine
        self._uninit = hr in (0, 1)
        self._p = ctypes.c_void_p()
        hr = self._ole32.CoCreateInstance(ctypes.byref(_GUID.parse(_CLSID)), None, 4 | 1,  # local server | in-proc
                                          ctypes.byref(_GUID.parse(_IID)), ctypes.byref(self._p))
        if hr != 0 or not self._p:
            raise WallpaperError("cannot create DesktopWallpaper object (0x%08X)" % (hr & 0xFFFFFFFF))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._p:
            self._call(2, ctypes.c_ulong)  # Release
            self._p = ctypes.c_void_p()
        if self._uninit:
            self._ole32.CoUninitialize()
            self._uninit = False

    def _call(self, slot, restype, *args):
        vtbl = ctypes.cast(self._p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        argtypes = [a[0] for a in args]
        fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[slot])
        return fn(self._p, *[a[1] for a in args])

    def _hr(self, slot, *args):
        hr = self._call(slot, ctypes.c_long, *args)
        if hr < 0:
            raise WallpaperError("IDesktopWallpaper call %d failed (0x%08X)" % (slot, hr & 0xFFFFFFFF))
        return hr

    def _take_string(self, ptr):
        try:
            return ctypes.wstring_at(ptr) if ptr else ""
        finally:
            if ptr:
                self._ole32.CoTaskMemFree(ptr)

    def monitor_paths(self):
        n = wintypes.UINT()
        self._hr(_PATH_COUNT, (ctypes.POINTER(wintypes.UINT), ctypes.byref(n)))
        out = []
        for i in range(n.value):
            p = ctypes.c_void_p()
            self._hr(_PATH_AT, (wintypes.UINT, i), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(p)))
            out.append(self._take_string(p.value))
        return out

    def monitor_rect(self, path):
        """(left, top, right, bottom), or None for a stale path."""
        r = _RECT()
        try:
            self._hr(_MONITOR_RECT, (wintypes.LPCWSTR, path), (ctypes.POINTER(_RECT), ctypes.byref(r)))
        except WallpaperError:
            return None
        if r.right <= r.left or r.bottom <= r.top:
            return None
        return (r.left, r.top, r.right, r.bottom)

    def live_monitors(self):
        """[(path, rect)] for monitors that are really attached."""
        out = []
        for p in self.monitor_paths():
            rect = self.monitor_rect(p)
            if rect:
                out.append((p, rect))
        return out

    def get_wallpaper(self, path):
        p = ctypes.c_void_p()
        self._hr(_GET_WALLPAPER, (wintypes.LPCWSTR, path), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(p)))
        return self._take_string(p.value)

    def set_wallpaper(self, path, image):
        self._hr(_SET_WALLPAPER, (wintypes.LPCWSTR, path), (wintypes.LPCWSTR, image))

    def get_position(self):
        v = ctypes.c_int()
        self._hr(_GET_POSITION, (ctypes.POINTER(ctypes.c_int), ctypes.byref(v)))
        return v.value

    def set_position(self, position):
        self._hr(_SET_POSITION, (ctypes.c_int, position))


def match_files(live, wanted):
    """Pair attached monitors with image files by rectangle.

    live    [(path, rect)]
    wanted  [(rect, file)] from a cut set
    A file goes to the monitor with exactly its rectangle; failing that, to a monitor of
    the same pixel size if that pairing is unambiguous. Returns ([(path, rect, file)], [unmatched rects]).
    """
    pairs, used = [], set()
    left = list(live)
    for rect, f in wanted:
        hit = next((lm for lm in left if tuple(lm[1]) == tuple(rect)), None)
        if hit:
            pairs.append((hit[0], hit[1], f))
            left.remove(hit)
            used.add(tuple(rect))
    for rect, f in wanted:
        if tuple(rect) in used:
            continue
        size = (rect[2] - rect[0], rect[3] - rect[1])
        same = [lm for lm in left if (lm[1][2] - lm[1][0], lm[1][3] - lm[1][1]) == size]
        others = [w for w in wanted if tuple(w[0]) not in used and (w[0][2] - w[0][0], w[0][3] - w[0][1]) == size]
        if len(same) == 1 and len(others) == 1:
            pairs.append((same[0][0], same[0][1], f))
            left.remove(same[0])
            used.add(tuple(rect))
    return pairs, [lm[1] for lm in left]


def apply_files(wanted):
    """Set wallpapers for a cut set: wanted = [(rect, file)]. Returns a list of report lines.

    Raises WallpaperError when no attached monitor matches."""
    for _, f in wanted:
        if not os.path.isfile(f):
            raise WallpaperError("missing file: %s" % f)
    if IS_MAC:
        return _apply_mac(wanted)
    report = []
    with DesktopWallpaper() as dw:
        pairs, unmatched = match_files(dw.live_monitors(), wanted)
        if not pairs:
            raise WallpaperError("no attached monitor matches this set; nothing changed")
        for path, rect, f in pairs:
            dw.set_wallpaper(path, os.path.abspath(f))
            report.append("set %dx%d@%d,%d -> %s" % (rect[2] - rect[0], rect[3] - rect[1], rect[0], rect[1], f))
        dw.set_position(DWPOS_FILL)
        for rect in unmatched:
            report.append("left alone %dx%d@%d,%d (not in this set)" % (rect[2] - rect[0], rect[3] - rect[1], rect[0], rect[1]))
    return report


def live_rects():
    """Desktop rectangles of the attached monitors."""
    if IS_MAC:
        from . import detect
        return [detect.mac_display_rect(d) for d in detect.mac_display_ids()]
    with DesktopWallpaper() as dw:
        return [r for _p, r in dw.live_monitors()]


# ---------------------------------------------------------------- macOS

def _mac_screens():
    """[(NSScreen, rect in points)] for the attached screens."""
    from AppKit import NSScreen
    from . import detect
    out = []
    for screen in NSScreen.screens():
        try:
            did = int(screen.deviceDescription()["NSScreenNumber"])
        except Exception:
            continue
        out.append((screen, detect.mac_display_rect(did)))
    return out


def _mac_blank():
    """A tiny image used to make macOS forget a cached wallpaper path."""
    from . import paths
    path = os.path.join(paths.data_dir(), "blank.png")
    if not os.path.isfile(path):
        from PIL import Image
        Image.new("RGB", (8, 8), (0, 0, 0)).save(path)
    return path


def _apply_mac(wanted):
    try:
        from AppKit import NSURL, NSWorkspace
    except ImportError:
        raise WallpaperError("setting wallpapers on macOS needs PyObjC (pyobjc-framework-Cocoa)")
    ws = NSWorkspace.sharedWorkspace()
    # the tiles are cut to each screen's exact pixels: scale to fit, never crop, never tile
    try:
        from AppKit import NSWorkspaceDesktopImageAllowClippingKey as CLIP, NSWorkspaceDesktopImageScalingKey as SCALE
    except ImportError:
        SCALE, CLIP = "NSWorkspaceDesktopImageScalingKey", "NSWorkspaceDesktopImageAllowClippingKey"
    options = {SCALE: 3, CLIP: True}      # 3 = NSImageScaleProportionallyUpOrDown
    pairs, unmatched = match_files(_mac_screens(), wanted)
    if not pairs:
        raise WallpaperError("no attached monitor matches this set; nothing changed")
    report = []
    for screen, rect, f in pairs:
        path = os.path.abspath(f)
        url = NSURL.fileURLWithPath_(path)
        current = ws.desktopImageURLForScreen_(screen)
        if current is not None and current.path() == path:
            # same path with new contents (an edited set): macOS would keep showing its cached copy
            ws.setDesktopImageURL_forScreen_options_error_(NSURL.fileURLWithPath_(_mac_blank()), screen, options, None)
        ok, err = ws.setDesktopImageURL_forScreen_options_error_(url, screen, options, None)
        if not ok:
            raise WallpaperError("macOS refused the wallpaper: %s" % (err.localizedDescription() if err else "unknown"))
        report.append("set %dx%d@%d,%d -> %s" % (rect[2] - rect[0], rect[3] - rect[1], rect[0], rect[1], f))
    for rect in unmatched:
        report.append("left alone %dx%d@%d,%d (not in this set)" % (rect[2] - rect[0], rect[3] - rect[1], rect[0], rect[1]))
    return report


def snapshot():
    """Current state, for restoring later: {"position": int, "monitors": [(path, rect, file)]}."""
    with DesktopWallpaper() as dw:
        return {"position": dw.get_position(),
                "monitors": [(p, r, dw.get_wallpaper(p)) for p, r in dw.live_monitors()]}


def restore(snap):
    with DesktopWallpaper() as dw:
        for path, _rect, f in snap["monitors"]:
            if f:
                dw.set_wallpaper(path, f)
        dw.set_position(snap["position"])
