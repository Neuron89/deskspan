"""The mouse helper process ("DeskSpan --mouse"): a low-level mouse hook that applies mouse.route.

One process, one thread, its own message loop:
  WH_MOUSE_LL hook        sees every pointer move before Windows applies it. When a move
                          would leave the current screen, the hook swallows it and puts
                          the cursor at the physically matching point (SetCursorPos).
  hidden window + timer   WM_DISPLAYCHANGE marks the monitor setup as changed; a 1 s
                          timer reloads mouse.json when it changes, checks the stop
                          event, re-checks monitors after a display change and reinstalls
                          the hook if Windows dropped it.
The hook callback is kept short: Windows silently removes low-level hooks that are slow
(LowLevelHooksTimeout). No Qt, no logging per event.
"""
import ctypes
import os
import time
from ctypes import wintypes

from . import detect, mouse

WH_MOUSE_LL = 14
WM_MOUSEMOVE = 0x0200
WM_TIMER = 0x0113
WM_DISPLAYCHANGE = 0x007E
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
LLMHF_INJECTED = 0x01
LLMHF_LOWER_IL_INJECTED = 0x02
VK_CONTROL = 0x11
ERROR_ALREADY_EXISTS = 183
TIMER_MS = 1000
DISPLAY_SETTLE_S = 0.6
REINSTALL_MIN_S = 10.0

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


PMSLL = ctypes.POINTER(MSLLHOOKSTRUCT)


def _api():
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    u.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    u.SetWindowsHookExW.restype = ctypes.c_void_p
    u.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, WPARAM, LPARAM]
    u.CallNextHookEx.restype = LRESULT
    u.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    u.UnhookWindowsHookEx.restype = wintypes.BOOL
    u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    u.SetCursorPos.restype = wintypes.BOOL
    u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u.GetCursorPos.restype = wintypes.BOOL
    u.GetAsyncKeyState.argtypes = [ctypes.c_int]
    u.GetAsyncKeyState.restype = ctypes.c_short
    u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    u.GetMessageW.restype = ctypes.c_int
    u.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.DispatchMessageW.restype = LRESULT
    u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    u.DefWindowProcW.restype = LRESULT
    u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    u.RegisterClassW.restype = wintypes.ATOM
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.DestroyWindow.argtypes = [wintypes.HWND]
    u.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
    u.SetTimer.restype = ctypes.c_size_t
    u.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
    u.PostQuitMessage.argtypes = [ctypes.c_int]
    k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k.GetModuleHandleW.restype = wintypes.HMODULE
    k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateMutexW.restype = wintypes.HANDLE
    k.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateEventW.restype = wintypes.HANDLE
    k.ResetEvent.argtypes = [wintypes.HANDLE]
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return u, k


class Engine:
    def __init__(self):
        self.u, self.k = _api()
        self.hinst = self.k.GetModuleHandleW(None)
        self.allow_injected = os.environ.get("DESKSPAN_MOUSE_ALLOW_INJECTED") == "1"   # for testing only
        self.debug = os.environ.get("DESKSPAN_MOUSE_DEBUG") == "1"                     # keep a short trace (testing)
        self.trace = []
        self.screens = []
        self.jump = []
        self.active = False
        self.corner_mode = "nearest"
        self.bypass_ctrl = True
        self.reason = ""
        self._pt = wintypes.POINT()                 # reused by the hook: no allocation per event
        self._pt_ref = ctypes.byref(self._pt)
        self._get_cursor = self.u.GetCursorPos
        self.cur = -1
        self.events = 0
        self.remaps = 0
        self.errors = 0
        self.hook = None
        self.hwnd = None
        self.cfg_mtime = None
        self.cfg = None
        self.display_changed_at = None
        self._tick_events = 0
        self._tick_pos = None
        self._last_install = 0.0
        self._quit = False
        self._hook_proc = HOOKPROC(self._proc)       # keep references: never let ctypes free these
        self._wnd_proc = WNDPROC(self._wndproc)

    # ------------------------------------------------------------ hook
    def _proc(self, code, wparam, lparam):
        if code == 0 and wparam == WM_MOUSEMOVE and self.active:
            try:
                if self._move(ctypes.cast(lparam, PMSLL).contents):
                    return 1
            except Exception:
                self.errors += 1
        return self.u.CallNextHookEx(None, code, wparam, lparam)

    def _move(self, info):
        """True when the move was replaced by a cursor jump."""
        self.events += 1
        if info.flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED) and not self.allow_injected:
            return False
        nx, ny = info.pt.x, info.pt.y
        # Where the cursor is now. Inside a low-level hook the move has not happened yet, so
        # this is the true starting point, even after other programs called SetCursorPos
        # (which produces no hook event).
        if not self._get_cursor(self._pt_ref):
            return False
        lx, ly = self._pt.x, self._pt.y
        screens = self.screens
        ci = self.cur
        if ci < 0 or not screens[ci].contains(lx, ly):
            ci = self.cur = mouse.find_screen(screens, lx, ly)
            if ci < 0:
                return False
        s = screens[ci]
        if s.l <= nx < s.r and s.t <= ny < s.b:
            return False
        lim = self.jump[ci]
        if abs(nx - lx) > lim or abs(ny - ly) > lim:   # absolute device, pen, remote session: leave it alone
            self.cur = -1
            return False
        if self.bypass_ctrl and self.u.GetAsyncKeyState(VK_CONTROL) & 0x8000:
            self.cur = -1
            return False
        target = mouse.route(screens, ci, lx, ly, nx, ny, self.corner_mode)
        if target is None:
            return False
        tx, ty = target
        self.cur = mouse.find_screen(screens, tx, ty)
        self.u.SetCursorPos(tx, ty)
        self.remaps += 1
        if self.debug and len(self.trace) < 50:
            self.trace.append([lx, ly, nx, ny, tx, ty])
        return True

    def install_hook(self):
        old = self.hook
        new = self.u.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc, self.hinst, 0)
        if not new:
            raise OSError("SetWindowsHookEx failed (%d)" % ctypes.get_last_error())
        self.hook = new
        if old:
            self.u.UnhookWindowsHookEx(old)
        self._last_install = time.monotonic()

    def remove_hook(self):
        if self.hook:
            self.u.UnhookWindowsHookEx(self.hook)
            self.hook = None

    # ------------------------------------------------------------ config and monitors
    def status(self, active, reason):
        if (active, reason) != (self.active, self.reason) or self.reason == "":
            mouse.write_status(active, reason, profile=(self.cfg or {}).get("profile", ""))
        self.active, self.reason = active, reason

    def load_config(self):
        """Returns False when the helper should exit (no config or switched off)."""
        try:
            self.cfg_mtime = os.path.getmtime(mouse.config_path())
        except OSError:
            self.cfg_mtime = None
        cfg = mouse.read_config()
        self.cfg = cfg
        if not cfg:
            self.status(False, "no calibrated layout")
            return False
        opts = mouse.normalise_options(cfg.get("options"))
        if not opts["enabled"]:
            self.status(False, "switched off")
            return False
        self.corner_mode = opts["corner_mode"]
        self.bypass_ctrl = opts["bypass_ctrl"]
        screens = mouse.screens_from_config(cfg)
        self.jump = [max(300, min(s.r - s.l, s.b - s.t) // 2) for s in screens]
        self.screens = screens
        self.cur = -1
        self.check_monitors()
        return True

    def check_monitors(self):
        if not self.cfg or not self.screens:
            self.status(False, "no calibrated layout")
            return
        try:
            live = mouse.signature_of(detect.detect_monitors().signature())
        except Exception as e:
            self.status(False, "could not read monitors: %s" % e)
            return
        want = mouse.signature_of(self.cfg.get("signature") or [])
        if live == want:
            self.cur = -1
            self.status(True, "layout matches")
        else:
            self.status(False, "monitors changed - recalibrate or re-detect")

    # ------------------------------------------------------------ window, timer
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TIMER:
                self.tick()
                return 0
            if msg == WM_DISPLAYCHANGE:
                self.active = False                  # rectangles may be stale until re-checked
                self.display_changed_at = time.monotonic()
                return 0
            if msg == WM_CLOSE:
                self.quit()
                return 0
        except Exception as e:
            self.errors += 1
            mouse.write_status(False, "error: %s" % e)
        return self.u.DefWindowProcW(hwnd, msg, wparam, lparam)

    def quit(self):
        if not self._quit:
            self._quit = True
            self.u.PostQuitMessage(0)

    def tick(self):
        if self.k.WaitForSingleObject(self.stop_event, 0) == 0:
            self.quit()
            return
        try:
            mtime = os.path.getmtime(mouse.config_path())
        except OSError:
            mtime = None
        if mtime != self.cfg_mtime:
            if not self.load_config():
                self.quit()
                return
        if self.display_changed_at is not None and time.monotonic() - self.display_changed_at > DISPLAY_SETTLE_S:
            self.display_changed_at = None
            self.check_monitors()
        # Windows drops a low-level hook that once took too long, without telling us. If the
        # cursor moved during the last tick but the hook saw nothing, put it back.
        pt = wintypes.POINT()
        if self.u.GetCursorPos(ctypes.byref(pt)):
            pos = (pt.x, pt.y)
            moved = self._tick_pos is not None and pos != self._tick_pos
            if moved and self.events == self._tick_events and time.monotonic() - self._last_install > REINSTALL_MIN_S:
                self.install_hook()
                self.cur = -1
            self._tick_pos = pos
        self._tick_events = self.events

    def create_window(self):
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wnd_proc
        wc.hInstance = self.hinst
        wc.lpszClassName = "DeskSpanMouseHelper"
        self.u.RegisterClassW(ctypes.byref(wc))   # fails harmlessly if already registered
        # a real (hidden) top-level window: message-only windows do not get WM_DISPLAYCHANGE broadcasts
        self.hwnd = self.u.CreateWindowExW(0, "DeskSpanMouseHelper", "DeskSpan mouse", 0x80000000,  # WS_POPUP
                                           0, 0, 0, 0, None, None, self.hinst, None)
        if not self.hwnd:
            raise OSError("CreateWindowEx failed (%d)" % ctypes.get_last_error())
        self.u.SetTimer(self.hwnd, 1, TIMER_MS, None)

    def run(self):
        msg = wintypes.MSG()
        while self.u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            self.u.TranslateMessage(ctypes.byref(msg))
            self.u.DispatchMessageW(ctypes.byref(msg))


def run():
    """Entry point of "DeskSpan --mouse". Returns the process exit code."""
    if not mouse.IS_WINDOWS:
        return 2
    detect.set_dpi_aware()
    u, k = _api()
    mutex = k.CreateMutexW(None, False, mouse.MUTEX_NAME)
    if not mutex or ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return 0                                   # another helper is already running
    stop = k.CreateEventW(None, True, False, mouse.STOP_EVENT_NAME)
    k.ResetEvent(stop)
    eng = Engine()
    eng.stop_event = stop
    code = 0
    try:
        if eng.load_config():
            eng.create_window()
            eng.install_hook()
            eng.run()
    except Exception as e:
        mouse.write_status(False, "error: %s" % e)
        code = 1
    finally:
        eng.remove_hook()
        if eng.hwnd:
            u.KillTimer(eng.hwnd, 1)
            u.DestroyWindow(eng.hwnd)
        if code == 0 and eng.reason not in ("switched off", "no calibrated layout"):
            extra = {"trace": eng.trace} if eng.debug else {}
            mouse.write_status(False, "stopped", events=eng.events, remaps=eng.remaps, errors=eng.errors, **extra)
        k.CloseHandle(stop)
        k.CloseHandle(mutex)
    return code
