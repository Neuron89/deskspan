"""Monitor detection on Windows: true pixel rectangles plus physical size from EDID.

Uses only ctypes and the registry (no admin rights, no extra packages):
  EnumDisplayMonitors / GetMonitorInfo   desktop rectangle in real pixels (needs DPI awareness)
  EnumDisplayDevices                     monitor interface path -> registry key holding the EDID
  EDID                                   panel size in millimetres -> pixels per inch
The EDID block is the same data WmiMonitorBasicDisplayParams reports, read directly.
"""
import ctypes
import sys
from ctypes import wintypes

from .layout import Layout, Monitor, ppi_from_diagonal, ppi_from_size_mm, seed_from_windows

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


def set_dpi_aware():
    """Make this process per-monitor DPI aware so rectangles are in true pixels.

    Harmless if awareness was already set (for example by Qt)."""
    if not IS_WINDOWS:
        return
    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except AttributeError:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass


# ---------------------------------------------------------------- EDID

def parse_edid(edid):
    """Return {"mm": (w, h) or None, "name": str} from a raw EDID block."""
    info = {"mm": None, "name": ""}
    if not edid or len(edid) < 128 or bytes(edid[:8]) != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return info
    edid = bytes(edid)
    cm_w, cm_h = edid[21], edid[22]
    coarse = (cm_w * 10, cm_h * 10) if cm_w and cm_h else None
    fine = None
    if edid[54] or edid[55]:  # first descriptor is a detailed timing: has the image size in mm
        w = edid[66] | ((edid[68] >> 4) << 8)
        h = edid[67] | ((edid[68] & 0x0F) << 8)
        if w >= 100 and h >= 60:
            fine = (w, h)
    if fine and coarse:
        # some panels store an aspect ratio instead of a size; trust mm only if it agrees with cm
        if abs(fine[0] - coarse[0]) > 0.2 * coarse[0] or abs(fine[1] - coarse[1]) > 0.2 * coarse[1]:
            fine = None
    info["mm"] = fine or coarse
    for off in (54, 72, 90, 108):
        if edid[off:off + 3] == b"\x00\x00\x00" and edid[off + 3] == 0xFC:
            info["name"] = edid[off + 5:off + 18].split(b"\n")[0].decode("cp437", "replace").strip()
    return info


def read_edid(device_path):
    r"""EDID bytes for a monitor interface path like \\?\DISPLAY#ABC1234#5&abc&0&UID1#{guid}."""
    if not IS_WINDOWS or not device_path:
        return None
    parts = device_path.split("#")
    if len(parts) < 3:
        return None
    import winreg
    key = r"SYSTEM\CurrentControlSet\Enum\DISPLAY\%s\%s\Device Parameters" % (parts[1], parts[2])
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            value, _ = winreg.QueryValueEx(k, "EDID")
            return bytes(value)
    except OSError:
        return None


# ---------------------------------------------------------------- Win32

class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _RECT), ("rcWork", _RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


class _DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32), ("DeviceString", wintypes.WCHAR * 128),
                ("StateFlags", wintypes.DWORD), ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]


def _enum_raw():
    """[(device, rect, primary, scale, interface path, device string)] for every active monitor."""
    user32 = ctypes.windll.user32
    found = []
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_RECT), wintypes.LPARAM)

    def callback(hmon, _hdc, _rect, _lparam):
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(mi)
        if not user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
            return True
        r = mi.rcMonitor
        scale = 1.0
        try:
            dx, dy = wintypes.UINT(), wintypes.UINT()
            if ctypes.windll.shcore.GetDpiForMonitor(ctypes.c_void_p(hmon), 0, ctypes.byref(dx), ctypes.byref(dy)) == 0:
                scale = dx.value / 96.0
        except (AttributeError, OSError):
            pass
        path, text = "", ""
        i = 0
        while True:
            dd = _DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(dd)
            if not user32.EnumDisplayDevicesW(mi.szDevice, i, ctypes.byref(dd), 1):  # EDD_GET_DEVICE_INTERFACE_NAME
                break
            if dd.StateFlags & 1 or not path:  # prefer the active one
                path, text = dd.DeviceID, dd.DeviceString
                if dd.StateFlags & 1:
                    break
            i += 1
        found.append((mi.szDevice, (r.left, r.top, r.right, r.bottom), bool(mi.dwFlags & 1), scale, path, text))
        return True

    cb = proc_type(callback)
    user32.EnumDisplayMonitors.argtypes = [ctypes.c_void_p, ctypes.c_void_p, proc_type, wintypes.LPARAM]
    user32.EnumDisplayMonitors(None, None, cb, 0)
    return found


def _guess_diagonal(px_w, px_h):
    return 27.0 if max(px_w, px_h) >= 2560 else 24.0


def monitor_from_raw(index, device, rect, primary, path, text, edid):
    """Build a Monitor from raw detection data (separate so it can be unit-tested)."""
    px_w, px_h = rect[2] - rect[0], rect[3] - rect[1]
    info = parse_edid(edid)
    mm = info["mm"]
    if mm and (px_w > px_h) != (mm[0] > mm[1]):
        mm = (mm[1], mm[0])  # screen is rotated relative to how the panel describes itself
    if mm:
        ppi, source = ppi_from_size_mm(px_w, px_h, mm[0], mm[1]), "edid"
    else:
        ppi, source = ppi_from_diagonal(px_w, px_h, _guess_diagonal(px_w, px_h)), "default"
    model = info["name"] or (text if text and "Generic" not in text else "")
    label = "%d  %s" % (index + 1, model or "Monitor")
    return Monitor(key="m%d" % (index + 1), px_w=px_w, px_h=px_h, ppi=ppi, label=label.strip(), rect=tuple(rect),
                   device=device, device_path=path, model=model, primary=primary, ppi_source=source, edid_mm=mm)


def detect_monitors():
    """Return a Layout of the monitors in use now, seeded from the system's arrangement."""
    if IS_MAC:
        return detect_monitors_mac()
    if not IS_WINDOWS:
        raise RuntimeError("monitor detection needs Windows or macOS")
    raw = _enum_raw()
    raw.sort(key=lambda r: (not r[2], r[1][0], r[1][1]))  # primary first, then left to right
    monitors = []
    scales = {}
    for i, (device, rect, primary, scale, path, text) in enumerate(raw):
        m = monitor_from_raw(i, device, rect, primary, path, text, read_edid(path))
        monitors.append(m)
        scales[m.key] = scale
    layout = Layout(monitors=monitors)
    seed_from_windows(layout)
    layout.scales = scales  # Windows display scaling per monitor, for information only
    return layout


def describe(layout):
    lines = []
    scales = getattr(layout, "scales", {})
    for m in layout.monitors:
        l, t, r, b = m.rect
        lines.append("%-4s %-22s %dx%d at (%d,%d)%s  scale %d%%  %.2f PPI (%s)  %.2f x %.2f in, %.1f in diag  canvas (%.2f, %.2f)" % (
            m.key, m.label, m.px_w, m.px_h, l, t, " primary" if m.primary else "",
            round(scales.get(m.key, 1.0) * 100), m.ppi, m.ppi_source, m.w_in, m.h_in, m.diagonal_in, m.x_in, m.y_in))
    return "\n".join(lines)


# ---------------------------------------------------------------- macOS

class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class _CGRect(ctypes.Structure):
    _fields_ = [("origin", _CGPoint), ("size", _CGSize)]


_cg_lib = None


def _cg():
    """CoreGraphics through ctypes (no extra packages needed for detection)."""
    global _cg_lib
    if _cg_lib is None:
        import ctypes.util
        path = ctypes.util.find_library("CoreGraphics") or \
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        cg = ctypes.cdll.LoadLibrary(path)
        u32 = ctypes.c_uint32
        cg.CGGetActiveDisplayList.argtypes = [u32, ctypes.POINTER(u32), ctypes.POINTER(u32)]
        cg.CGGetActiveDisplayList.restype = ctypes.c_int32
        cg.CGDisplayBounds.argtypes = [u32]
        cg.CGDisplayBounds.restype = _CGRect
        cg.CGDisplayScreenSize.argtypes = [u32]
        cg.CGDisplayScreenSize.restype = _CGSize
        cg.CGDisplayIsMain.argtypes = [u32]
        cg.CGDisplayIsMain.restype = u32
        cg.CGDisplayMirrorsDisplay.argtypes = [u32]
        cg.CGDisplayMirrorsDisplay.restype = u32
        cg.CGDisplayRotation.argtypes = [u32]
        cg.CGDisplayRotation.restype = ctypes.c_double
        cg.CGDisplayCopyDisplayMode.argtypes = [u32]
        cg.CGDisplayCopyDisplayMode.restype = ctypes.c_void_p
        cg.CGDisplayModeGetPixelWidth.argtypes = [ctypes.c_void_p]
        cg.CGDisplayModeGetPixelWidth.restype = ctypes.c_size_t
        cg.CGDisplayModeGetPixelHeight.argtypes = [ctypes.c_void_p]
        cg.CGDisplayModeGetPixelHeight.restype = ctypes.c_size_t
        cg.CGDisplayModeRelease.argtypes = [ctypes.c_void_p]
        cg.CGDisplayModeRelease.restype = None
        cg.CGDisplayPixelsWide.argtypes = [u32]
        cg.CGDisplayPixelsWide.restype = ctypes.c_size_t
        cg.CGDisplayPixelsHigh.argtypes = [u32]
        cg.CGDisplayPixelsHigh.restype = ctypes.c_size_t
        _cg_lib = cg
    return _cg_lib


def mac_display_ids():
    """Active displays, mirrored copies left out."""
    cg = _cg()
    ids = (ctypes.c_uint32 * 32)()
    n = ctypes.c_uint32()
    if cg.CGGetActiveDisplayList(32, ids, ctypes.byref(n)) != 0:
        raise RuntimeError("CGGetActiveDisplayList failed")
    return [ids[i] for i in range(n.value) if not cg.CGDisplayMirrorsDisplay(ids[i])]


def mac_display_rect(display_id):
    """Global desktop rectangle in points, origin top-left of the main display (same as Qt)."""
    b = _cg().CGDisplayBounds(display_id)
    l, t = int(round(b.origin.x)), int(round(b.origin.y))
    return (l, t, l + int(round(b.size.width)), t + int(round(b.size.height)))


def _mac_names():
    """{display id: name} from AppKit when PyObjC is there; {} otherwise."""
    try:
        from AppKit import NSScreen
    except ImportError:
        return {}
    names = {}
    for screen in NSScreen.screens():
        try:
            did = int(screen.deviceDescription()["NSScreenNumber"])
            names[did] = str(screen.localizedName()) if hasattr(screen, "localizedName") else ""
        except Exception:
            continue
    return names


def mac_monitor_from_raw(index, display_id, rect, pixels, mm, primary, rotation, name):
    """Build a Monitor from raw macOS data (separate so it can be unit-tested).

    rect is in points; pixels is the backing store size (Retina = 2x points). CoreGraphics
    reports the panel size in millimetres as the panel describes itself, so it is turned
    to match a rotated screen."""
    px_w, px_h = pixels
    if mm and mm[0] > 0 and mm[1] > 0:
        if (px_w > px_h) != (mm[0] > mm[1]):   # rotated (or the panel lists height first)
            mm = (mm[1], mm[0])
        ppi, source = ppi_from_size_mm(px_w, px_h, mm[0], mm[1]), "edid"
    else:
        mm = None
        ppi, source = ppi_from_diagonal(px_w, px_h, _guess_diagonal(px_w, px_h)), "default"
    model = name or ""
    label = "%d  %s" % (index + 1, model or "Display")
    return Monitor(key="m%d" % (index + 1), px_w=int(px_w), px_h=int(px_h), ppi=ppi, label=label.strip(),
                   rect=tuple(rect), device=str(display_id), model=model, primary=primary, ppi_source=source,
                   edid_mm=mm)


def detect_monitors_mac():
    cg = _cg()
    names = _mac_names()
    raw = []
    for did in mac_display_ids():
        rect = mac_display_rect(did)
        mode = cg.CGDisplayCopyDisplayMode(did)
        if mode:
            pixels = (cg.CGDisplayModeGetPixelWidth(mode), cg.CGDisplayModeGetPixelHeight(mode))
            cg.CGDisplayModeRelease(mode)
        else:
            pixels = (cg.CGDisplayPixelsWide(did), cg.CGDisplayPixelsHigh(did))
        size = cg.CGDisplayScreenSize(did)
        raw.append((did, rect, pixels, (size.width, size.height), bool(cg.CGDisplayIsMain(did)),
                    cg.CGDisplayRotation(did), names.get(did, "")))
    raw.sort(key=lambda r: (not r[4], r[1][0], r[1][1]))
    monitors, scales = [], {}
    for i, r in enumerate(raw):
        m = mac_monitor_from_raw(i, *r)
        monitors.append(m)
        scales[m.key] = m.px_w / max(1, m.rect[2] - m.rect[0])
    layout = Layout(monitors=monitors)
    seed_from_windows(layout)
    layout.scales = scales   # backing scale (2.0 on Retina), for information only
    return layout
