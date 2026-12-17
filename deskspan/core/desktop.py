"""Desktop management on Windows: taskbars per monitor, desktop icons, light/dark theme, idle time.

Everything here uses documented window messages and registry values of the signed-in
user; nothing needs administrator rights and nothing is installed. Each change can be
undone from the same place, and restarting Explorer (or signing out) puts the taskbars
back however they were left. No UI imports.

  taskbars   Windows has no per-monitor taskbar settings, so each monitor's taskbar
             window is shown, hidden, or shown only while the mouse is at its edge
             (HoverBars). Windows still keeps a hidden taskbar's strip of the screen
             free unless its own auto-hide is on (one switch for every monitor).
  icons      Show or hide the desktop icons, and remember and put back where each one
             sits (Windows shuffles them when monitors change).
  theme      Dark or light for apps and for Windows itself, and transparency.
  idle       How long since the last key or mouse move, and whether a full-screen game,
             video or presentation is on, for the screen saver.
"""
import ctypes
import sys

SUPPORTED = sys.platform == "win32"


class DesktopError(Exception):
    pass


def rect_key(rect):
    """A monitor's rectangle as the text used in settings: "0,0,2560,1080"."""
    return ",".join(str(int(v)) for v in rect)


def night_now(start, end, now):
    """Is `now` (a datetime.time) inside the dark hours from start to end? They may span midnight."""
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


# ---------------------------------------------------------------- taskbar modes

SHOW, HOVER, HIDE = "show", "hover", "hide"
MODES = (SHOW, HOVER, HIDE)
EDGE = 3                  # pixels from the taskbar's screen edge that count as "the mouse is at the edge"
LEAVE_SECONDS = 0.7       # how long the mouse must be away before a hover taskbar hides again
REST_SECONDS = 0.35       # how long the mouse must rest where a hidden taskbar would be, at an edge shared with another monitor


def inside(rect, x, y, grow=0):
    return rect[0] - grow <= x < rect[2] + grow and rect[1] - grow <= y < rect[3] + grow


def edge_zone(bar, monitor, edge=EDGE):
    """The thin strip of a monitor, along the screen edge its taskbar sits on, that summons the taskbar."""
    l, t, r, b = monitor
    if bar[3] - bar[1] <= bar[2] - bar[0]:                        # a horizontal taskbar: top or bottom
        top = (bar[1] + bar[3]) / 2 < (t + b) / 2
        return (l, t, r, t + edge) if top else (l, b - edge, r, b)
    left = (bar[0] + bar[2]) / 2 < (l + r) / 2
    return (l, t, l + edge, b) if left else (r - edge, t, r, b)


def beyond(zone, bar, monitor):
    """A point just outside the monitor, across the edge the taskbar sits on."""
    l, t, r, b = monitor
    cx, cy = (zone[0] + zone[2]) // 2, (zone[1] + zone[3]) // 2
    if bar[3] - bar[1] <= bar[2] - bar[0]:
        return (cx, t - 2) if zone[1] == t else (cx, b + 1)
    return (l - 2, cy) if zone[0] == l else (r + 1, cy)


class HoverBars:
    """Decides, from where the mouse is, which taskbars should be on screen.

    A "hover" taskbar comes up when the mouse is pushed against its edge of the screen.
    Where that edge borders another monitor the mouse cannot be pushed against it (it
    just crosses), so there the taskbar comes up when the mouse rests for a moment
    where the taskbar would be; a mouse that is only crossing does not call it up.
    Once up it stays while the mouse is on it or on something opened from it (held),
    and hides a moment after the mouse has left."""

    def __init__(self, leave=LEAVE_SECONDS, rest=REST_SECONDS):
        self.leave, self.rest = leave, rest
        self._up = {}             # monitor key -> time the mouse was last on the taskbar
        self._resting = {}        # monitor key -> time the mouse came to rest where the hidden taskbar would be

    def wanted(self, bars, modes, cursor, now, held=False):
        """{hwnd: visible} for every taskbar. bars: taskbars(); modes: {rect_key: mode}."""
        out = {}
        x, y = cursor
        for bar in bars:
            key = rect_key(bar["monitor"])
            mode = modes.get(key, SHOW)
            if mode != HOVER:
                self._up.pop(key, None)
                self._resting.pop(key, None)
                out[bar["hwnd"]] = mode != HIDE
                continue
            up = key in self._up
            if up:
                if inside(bar["rect"], x, y, grow=2) or held:
                    self._up[key] = now
                elif now - self._up[key] >= self.leave:
                    del self._up[key]
            else:
                zone = edge_zone(bar["rect"], bar["monitor"])
                shared = any(inside(o["monitor"], *beyond(zone, bar["rect"], bar["monitor"])) for o in bars if o is not bar)
                if inside(zone, x, y) and not shared:
                    self._up[key] = now                              # pushed against an outer edge
                elif inside(bar["rect"], x, y):
                    since = self._resting.setdefault(key, now)
                    if now - since >= self.rest:
                        self._up[key] = now                          # rested where the taskbar would be
                else:
                    self._resting.pop(key, None)
            if key in self._up:
                self._resting.pop(key, None)
            out[bar["hwnd"]] = key in self._up
        return out


# ------------------------------------------------------------------------------------ Windows only below

if SUPPORTED:
    from ctypes import wintypes

    _u = ctypes.WinDLL("user32", use_last_error=True)
    _k = ctypes.WinDLL("kernel32", use_last_error=True)
    _shell = ctypes.WinDLL("shell32", use_last_error=True)

    class _RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        def tuple(self):
            return (self.left, self.top, self.right, self.bottom)

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _RECT), ("rcWork", _RECT), ("dwFlags", wintypes.DWORD)]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class _APPBARDATA(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                    ("uEdge", wintypes.UINT), ("rc", _RECT), ("lParam", wintypes.LPARAM)]

    class _LVITEMW(ctypes.Structure):
        _fields_ = [("mask", wintypes.UINT), ("iItem", ctypes.c_int), ("iSubItem", ctypes.c_int),
                    ("state", wintypes.UINT), ("stateMask", wintypes.UINT), ("pszText", ctypes.c_void_p),
                    ("cchTextMax", ctypes.c_int), ("iImage", ctypes.c_int), ("lParam", wintypes.LPARAM),
                    ("iIndent", ctypes.c_int), ("iGroupId", ctypes.c_int), ("cColumns", wintypes.UINT),
                    ("puColumns", ctypes.c_void_p), ("piColFmt", ctypes.c_void_p), ("iGroup", ctypes.c_int)]

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    _u.FindWindowExW.restype = wintypes.HWND
    _u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    _u.MonitorFromWindow.restype = ctypes.c_void_p
    _u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MONITORINFO)]
    _u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
    _u.IsWindowVisible.argtypes = [wintypes.HWND]
    _u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _u.SendMessageW.restype = ctypes.c_ssize_t
    _u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    _u.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR, wintypes.UINT,
                                       wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    _u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _u.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
    _u.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
    _u.WindowFromPoint.restype = wintypes.HWND
    _u.WindowFromPoint.argtypes = [_POINT]
    _u.GetAncestor.restype = wintypes.HWND
    _u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _u.GetForegroundWindow.restype = wintypes.HWND
    _u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _k.GetTickCount.restype = wintypes.DWORD
    _k.OpenProcess.restype = wintypes.HANDLE
    _k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k.VirtualAllocEx.restype = ctypes.c_void_p
    _k.VirtualAllocEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
    _k.VirtualFreeEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
    _k.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                     ctypes.POINTER(ctypes.c_size_t)]
    _k.WriteProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                      ctypes.POINTER(ctypes.c_size_t)]
    _k.CloseHandle.argtypes = [wintypes.HANDLE]
    _shell.SHAppBarMessage.restype = ctypes.c_size_t
    _shell.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(_APPBARDATA)]
    _shell.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]

    _SW_HIDE, _SW_SHOWNA = 0, 8
    _MONITOR_NEAREST = 2

    # ---------------------------------------------------------------- taskbars

    def _windows_of(cls):
        out, h = [], None
        while True:
            h = _u.FindWindowExW(None, h, cls, None)
            if not h:
                return out
            out.append(h)

    def taskbars():
        """[{"hwnd", "primary", "monitor": rect, "visible"}] for every taskbar Windows has made."""
        out = []
        for cls, primary in (("Shell_TrayWnd", True), ("Shell_SecondaryTrayWnd", False)):
            for h in _windows_of(cls):
                mi = _MONITORINFO()
                mi.cbSize = ctypes.sizeof(_MONITORINFO)
                if not _u.GetMonitorInfoW(_u.MonitorFromWindow(h, _MONITOR_NEAREST), ctypes.byref(mi)):
                    continue
                rc = _RECT()
                _u.GetWindowRect(h, ctypes.byref(rc))
                out.append({"hwnd": h, "primary": primary, "monitor": mi.rcMonitor.tuple(), "rect": rc.tuple(),
                            "visible": bool(_u.IsWindowVisible(h))})
        return out

    def set_taskbars(wanted, bars=None):
        """Show or hide taskbars: wanted is {hwnd: visible}. Returns the number changed."""
        changed = 0
        for bar in bars if bars is not None else taskbars():
            want = wanted.get(bar["hwnd"], True)
            if bar["visible"] != want:
                _u.ShowWindow(bar["hwnd"], _SW_SHOWNA if want else _SW_HIDE)
                changed += 1
        return changed

    def cursor():
        p = _POINT()
        _u.GetCursorPos(ctypes.byref(p))
        return (p.x, p.y)

    # windows that belong to the taskbar: Start, search, previews, the tray's pop-ups
    _TASKBAR_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "TaskListThumbnailWnd", "Windows.UI.Core.CoreWindow",
                        "XamlExplorerHostIslandWindow", "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow",
                        "Xaml_WindowedPopupClass", "#32768", "DV2ControlHost", "Shell_InputSwitchTopLevelWindow"}

    def _class_of(hwnd):
        buf = ctypes.create_unicode_buffer(128)
        _u.GetClassNameW(hwnd, buf, 128)
        return buf.value

    def taskbar_in_use():
        """Is something opened from a taskbar (Start, a preview, a menu) in front or under the mouse?"""
        p = _POINT()
        _u.GetCursorPos(ctypes.byref(p))
        under = _u.GetAncestor(_u.WindowFromPoint(p), 2)                  # the top-level window there
        return _class_of(_u.GetForegroundWindow()) in _TASKBAR_CLASSES or _class_of(under) in _TASKBAR_CLASSES

    def apply_taskbars(hidden):
        """Hide the taskbar on the monitors whose rect_key is in `hidden`, show it on the others.

        Returns the number of taskbars changed. Call it again after Explorer restarts or
        monitors change: Windows makes new taskbar windows then."""
        hidden = set(hidden or ())
        changed = 0
        for bar in taskbars():
            want = rect_key(bar["monitor"]) not in hidden
            if bar["visible"] != want:
                _u.ShowWindow(bar["hwnd"], _SW_SHOWNA if want else _SW_HIDE)
                changed += 1
        return changed

    def show_all_taskbars():
        return apply_taskbars(())

    _ABM_GETSTATE, _ABM_SETSTATE, _ABS_AUTOHIDE, _ABS_ALWAYSONTOP = 4, 10, 1, 2

    def taskbar_autohide():
        """Is "Automatically hide the taskbar" on?"""
        data = _APPBARDATA()
        data.cbSize = ctypes.sizeof(_APPBARDATA)
        return bool(_shell.SHAppBarMessage(_ABM_GETSTATE, ctypes.byref(data)) & _ABS_AUTOHIDE)

    def set_taskbar_autohide(on):
        bars = _windows_of("Shell_TrayWnd")
        if not bars:
            raise DesktopError("The taskbar was not found (is Explorer running?).")
        data = _APPBARDATA()
        data.cbSize = ctypes.sizeof(_APPBARDATA)
        data.hWnd = bars[0]
        data.lParam = _ABS_AUTOHIDE if on else _ABS_ALWAYSONTOP
        _shell.SHAppBarMessage(_ABM_SETSTATE, ctypes.byref(data))

    # ---------------------------------------------------------------- desktop icons

    _LVM_GETITEMCOUNT, _LVM_GETITEMPOSITION, _LVM_SETITEMPOSITION32, _LVM_GETITEMTEXTW = 0x1004, 0x1010, 0x1031, 0x1073
    _LVIF_TEXT = 1
    _GWL_STYLE, _LVS_AUTOARRANGE = -16, 0x0100
    _TOGGLE_ICONS = 0x7402            # the desktop menu's View > Show desktop icons
    _WM_COMMAND = 0x0111
    _PROCESS_VM = 0x0008 | 0x0010 | 0x0020 | 0x0400       # operation, read, write, query
    _MEM_COMMIT_RESERVE, _MEM_RELEASE, _PAGE_READWRITE = 0x3000, 0x8000, 0x04
    _TEXT_CHARS = 520

    def _desktop_view():
        """(the desktop's shell view window, its icon list window), or (None, None)."""
        for parent in [_u.FindWindowExW(None, None, "Progman", None)] + _windows_of("WorkerW"):
            view = _u.FindWindowExW(parent, None, "SHELLDLL_DefView", None) if parent else None
            if view:
                return view, _u.FindWindowExW(view, None, "SysListView32", None)
        return None, None

    def icons_visible():
        _view, icons = _desktop_view()
        return bool(icons and _u.IsWindowVisible(icons))

    def set_icons_visible(show):
        view, icons = _desktop_view()
        if not view or not icons:
            raise DesktopError("The desktop was not found (is Explorer running?).")
        if bool(_u.IsWindowVisible(icons)) != bool(show):
            _u.SendMessageW(view, _WM_COMMAND, _TOGGLE_ICONS, 0)

    def icons_auto_arranged():
        """Is the desktop's "Auto arrange icons" on? Icons cannot be put back while it is."""
        _view, icons = _desktop_view()
        return bool(icons and _u.GetWindowLongW(icons, _GWL_STYLE) & _LVS_AUTOARRANGE)

    class _IconList:
        """The desktop's icon list, read and written inside Explorer's memory (the list
        only answers with pointers that are valid in its own process)."""

        def __init__(self):
            _view, self.hwnd = _desktop_view()
            if not self.hwnd:
                raise DesktopError("The desktop icons were not found (is Explorer running?).")
            pid = wintypes.DWORD()
            _u.GetWindowThreadProcessId(self.hwnd, ctypes.byref(pid))
            self.process = _k.OpenProcess(_PROCESS_VM, False, pid.value)
            if not self.process:
                raise DesktopError("Windows did not allow DeskSpan to read the desktop icons.")
            self.size = ctypes.sizeof(_LVITEMW) + _TEXT_CHARS * 2 + ctypes.sizeof(_POINT)
            self.mem = _k.VirtualAllocEx(self.process, None, self.size, _MEM_COMMIT_RESERVE, _PAGE_READWRITE)
            if not self.mem:
                _k.CloseHandle(self.process)
                raise DesktopError("Windows did not allow DeskSpan to read the desktop icons.")
            self.text_at = self.mem + ctypes.sizeof(_LVITEMW)
            self.point_at = self.text_at + _TEXT_CHARS * 2

        def close(self):
            if self.process:
                _k.VirtualFreeEx(self.process, self.mem, 0, _MEM_RELEASE)
                _k.CloseHandle(self.process)
                self.process = None

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()

        def _write(self, at, obj):
            n = ctypes.c_size_t()
            if not _k.WriteProcessMemory(self.process, at, ctypes.byref(obj), ctypes.sizeof(obj), ctypes.byref(n)):
                raise DesktopError("Could not talk to the desktop icon list.")

        def _read(self, at, obj):
            n = ctypes.c_size_t()
            if not _k.ReadProcessMemory(self.process, at, ctypes.byref(obj), ctypes.sizeof(obj), ctypes.byref(n)):
                raise DesktopError("Could not talk to the desktop icon list.")
            return obj

        def count(self):
            return max(0, int(_u.SendMessageW(self.hwnd, _LVM_GETITEMCOUNT, 0, 0)))

        def name(self, i):
            item = _LVITEMW()
            item.mask, item.iItem, item.pszText, item.cchTextMax = _LVIF_TEXT, i, self.text_at, _TEXT_CHARS
            self._write(self.mem, item)
            _u.SendMessageW(self.hwnd, _LVM_GETITEMTEXTW, i, self.mem)
            return self._read(self.text_at, ctypes.create_unicode_buffer(_TEXT_CHARS)).value

        def position(self, i):
            if not _u.SendMessageW(self.hwnd, _LVM_GETITEMPOSITION, i, self.point_at):
                raise DesktopError("Could not read where an icon is.")
            p = self._read(self.point_at, _POINT())
            return (p.x, p.y)

        def move(self, i, x, y):
            self._write(self.point_at, _POINT(int(x), int(y)))
            _u.SendMessageW(self.hwnd, _LVM_SETITEMPOSITION32, i, self.point_at)

    def icon_positions():
        """[[name, x, y]] for every desktop icon, in the desktop's own order.

        Two icons can share a name (a file on your desktop and one on the shared desktop),
        so this is a list, not a dict."""
        with _IconList() as icons:
            return [[icons.name(i)] + list(icons.position(i)) for i in range(icons.count())]

    def restore_icon_positions(saved):
        """Move each icon back to its saved place. Returns (moved, missing names).

        Icons that are new since the save are left where they are."""
        with _IconList() as icons:
            now = {}
            for i in range(icons.count()):
                now.setdefault(icons.name(i), []).append(i)
            moved, missing = 0, []
            for name, x, y in saved:
                slots = now.get(name)
                if not slots:
                    missing.append(name)
                    continue
                i = slots.pop(0)
                if icons.position(i) != (int(x), int(y)):
                    icons.move(i, x, y)
                    moved += 1
            return moved, missing

    # ---------------------------------------------------------------- theme

    _PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    _THEME_VALUES = {"apps_dark": ("AppsUseLightTheme", True), "windows_dark": ("SystemUsesLightTheme", True),
                     "transparency": ("EnableTransparency", False)}      # name -> (registry value, inverted)

    def theme():
        """{"apps_dark", "windows_dark", "transparency"} as Windows has them now."""
        import winreg
        out = {}
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as key:
                for name, (value, inverted) in _THEME_VALUES.items():
                    try:
                        raw = bool(winreg.QueryValueEx(key, value)[0])
                    except OSError:
                        raw = True                      # Windows' own default: light, transparency on
                    out[name] = (not raw) if inverted else raw
        except OSError:
            out = {"apps_dark": False, "windows_dark": False, "transparency": True}
        return out

    def set_theme(**changes):
        """Change any of apps_dark, windows_dark, transparency. Returns True when something changed."""
        import winreg
        before = theme()
        todo = {k: bool(v) for k, v in changes.items() if k in _THEME_VALUES and v is not None and bool(v) != before[k]}
        if not todo:
            return False
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _PERSONALIZE, 0, winreg.KEY_SET_VALUE) as key:
            for name, on in todo.items():
                value, inverted = _THEME_VALUES[name]
                winreg.SetValueEx(key, value, 0, winreg.REG_DWORD, int((not on) if inverted else on))
        done = ctypes.c_size_t()
        for area in ("ImmersiveColorSet", "WindowsThemeElement"):       # tell running programs to repaint
            _u.SendMessageTimeoutW(wintypes.HWND(0xFFFF), 0x001A, 0, area, 0x0002, 2000, ctypes.byref(done))
        return True

    # ---------------------------------------------------------------- idle

    def idle_seconds():
        """Seconds since the last key press or mouse move, anywhere."""
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not _u.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        return ((_k.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0

    def busy():
        """Is a full-screen game, video or presentation on, or the PC locked? No screen saver then."""
        state = ctypes.c_int()
        if _shell.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return False
        return state.value in (1, 2, 3, 4)      # not present, busy (full screen), Direct3D full screen, presentation
