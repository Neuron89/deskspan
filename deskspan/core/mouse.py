"""Mouse crossing at true physical positions, plus control of the helper process.

Windows moves the cursor between monitors in pixels. With screens of different
density, size or height, the pointer jumps at every seam: leave one screen at the
height of your eyes and arrive on the next well above or below. DeskSpan already
knows where every screen physically is (the calibrated inch layout), so when the
cursor leaves a screen it can be put at the physically matching point on the
neighbour across the bezel.

The routing below is pure arithmetic (unit-tested without Windows). The low-level
hook that applies it lives in mousehook.py and runs in its own small process
("DeskSpan --mouse") so a busy window can never make the pointer lag. No Qt here.
"""
import os
import subprocess
import sys
import time

from . import paths

DEFAULT_OPTIONS = {"enabled": False, "corner_mode": "nearest", "bypass_ctrl": True}
CORNER_MODES = ("nearest", "block")
CONFIG_VERSION = 1
MUTEX_NAME = "Local\\DeskSpanMouse"
STOP_EVENT_NAME = "Local\\DeskSpanMouseStop"
OVERLAP_TOLERANCE_IN = 1.0   # a neighbour may overlap the edge by this much (calibration slop) and still count

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


# ---------------------------------------------------------------- routing

class Screen:
    """One monitor: Windows rectangle in pixels and its place on the inch canvas."""
    __slots__ = ("key", "l", "t", "r", "b", "ppi", "x", "y", "w", "h")

    def __init__(self, rect, ppi, x_in, y_in, key=""):
        self.key = key
        self.l, self.t, self.r, self.b = (int(v) for v in rect)
        self.ppi = float(ppi)
        self.x, self.y = float(x_in), float(y_in)
        self.w = (self.r - self.l) / self.ppi
        self.h = (self.b - self.t) / self.ppi

    def contains(self, px, py):
        return self.l <= px < self.r and self.t <= py < self.b

    def __repr__(self):
        return "Screen(%s %r @%.2f,%.2f)" % (self.key, (self.l, self.t, self.r, self.b), self.x, self.y)


def screens_from_layout(layout):
    return [Screen(m.rect, m.rect_ppi, m.x_in, m.y_in, m.key) for m in layout.monitors]


def screens_from_config(cfg):
    return [Screen(m["rect"], m["ppi"], m["x_in"], m["y_in"], m.get("key", "")) for m in cfg.get("monitors", [])]


def find_screen(screens, px, py):
    for i, s in enumerate(screens):
        if s.l <= px < s.r and s.t <= py < s.b:
            return i
    return -1


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _exit_sides(s, px, py, nx, ny):
    """[(side, along_px)] the motion px,py -> nx,ny leaves screen s through, earliest crossing first.

    along_px is where on that edge (pixel coordinate along it) the motion crossed."""
    dx, dy = nx - px, ny - py
    hits = []
    if nx >= s.r and dx > 0:
        t = ((s.r - 0.5) - px) / dx
        hits.append((t, "right", py + t * dy))
    if nx < s.l and dx < 0:
        t = (px - (s.l - 0.5)) / -dx
        hits.append((t, "left", py + t * dy))
    if ny >= s.b and dy > 0:
        t = ((s.b - 0.5) - py) / dy
        hits.append((t, "bottom", px + t * dx))
    if ny < s.t and dy < 0:
        t = (py - (s.t - 0.5)) / -dy
        hits.append((t, "top", px + t * dx))
    hits.sort(key=lambda h: h[0])
    out = []
    for _t, side, along in hits:
        if side in ("left", "right"):
            along = _clamp(along, s.t, s.b - 1)
        else:
            along = _clamp(along, s.l, s.r - 1)
        out.append((side, along))
    return out


def _cross(screens, ci, side, along_px, nearest):
    """Landing pixel on the screen physically across `side` of screens[ci], or None."""
    c = screens[ci]
    vertical_edge = side in ("left", "right")
    if vertical_edge:
        along_in = c.y + (along_px - c.t + 0.5) / c.ppi
    else:
        along_in = c.x + (along_px - c.l + 0.5) / c.ppi
    edge_in = {"right": c.x + c.w, "left": c.x, "bottom": c.y + c.h, "top": c.y}[side]

    best = None
    for i, s in enumerate(screens):
        if i == ci:
            continue
        if side == "right":
            gap, on_side = s.x - edge_in, s.x + s.w / 2 > edge_in
        elif side == "left":
            gap, on_side = edge_in - (s.x + s.w), s.x + s.w / 2 < edge_in
        elif side == "bottom":
            gap, on_side = s.y - edge_in, s.y + s.h / 2 > edge_in
        else:
            gap, on_side = edge_in - (s.y + s.h), s.y + s.h / 2 < edge_in
        if not on_side or gap < -OVERLAP_TOLERANCE_IN:
            continue
        lo, hi = (s.y, s.y + s.h) if vertical_edge else (s.x, s.x + s.w)
        miss = lo - along_in if along_in < lo else along_in - hi if along_in > hi else 0.0
        if miss > 0 and not nearest:
            continue
        rank = (miss, abs(gap))
        if best is None or rank < best[0]:
            best = (rank, s, _clamp(along_in, lo, hi))
    if best is None:
        return None
    _rank, s, a = best
    if vertical_edge:
        y = _clamp(int(round(s.t + (a - s.y) * s.ppi - 0.5)), s.t, s.b - 1)
        x = s.l if side == "right" else s.r - 1
    else:
        x = _clamp(int(round(s.l + (a - s.x) * s.ppi - 0.5)), s.l, s.r - 1)
        y = s.t if side == "bottom" else s.b - 1
    return (x, y)


def route(screens, ci, px, py, nx, ny, corner_mode="nearest"):
    """Where the cursor should go when it moves from (px, py) on screens[ci] to (nx, ny).

    Returns None if (nx, ny) is still on the same screen (nothing to do). Otherwise
    returns the pixel to put the cursor on: the physically matching point on the
    screen across the edge it left through, or a point on the current screen's edge
    when nothing is there (a wall).
    """
    c = screens[ci]
    if c.contains(nx, ny):
        return None
    sides = _exit_sides(c, px, py, nx, ny)
    for side, along in sides:
        hit = _cross(screens, ci, side, along, nearest=False)
        if hit:
            return hit
    if corner_mode == "nearest":
        for side, along in sides:
            hit = _cross(screens, ci, side, along, nearest=True)
            if hit:
                return hit
    return (_clamp(nx, c.l, c.r - 1), _clamp(ny, c.t, c.b - 1))


# ---------------------------------------------------------------- config file

def config_path():
    return os.path.join(paths.data_dir(), "mouse.json")


def status_path():
    return os.path.join(paths.data_dir(), "mouse-status.json")


def signature_of(rects_and_sizes):
    """Normalised, comparable form of a Layout.signature() or its JSON copy."""
    return sorted((tuple(int(v) for v in rect), int(w), int(h)) for rect, w, h in rects_and_sizes)


def normalise_options(options=None):
    opts = dict(DEFAULT_OPTIONS)
    opts.update(options or {})
    opts["enabled"] = bool(opts["enabled"])
    opts["bypass_ctrl"] = bool(opts["bypass_ctrl"])
    if opts["corner_mode"] not in CORNER_MODES:
        opts["corner_mode"] = DEFAULT_OPTIONS["corner_mode"]
    return opts


def config_data(layout, options):
    return {
        "app": "DeskSpan",
        "version": CONFIG_VERSION,
        "profile": layout.name,
        "options": normalise_options(options),
        "signature": [[list(rect), w, h] for rect, w, h in layout.signature()],
        "monitors": [{"key": m.key, "label": m.label, "rect": list(m.rect), "ppi": round(m.rect_ppi, 6),
                      "x_in": round(m.x_in, 6), "y_in": round(m.y_in, 6)} for m in layout.monitors],
    }


def write_config(layout, options):
    """Write mouse.json for the helper (it picks changes up within about a second)."""
    paths.write_json(config_path(), config_data(layout, options))
    return config_path()


def read_config():
    data = paths.read_json(config_path())
    return data if isinstance(data, dict) and isinstance(data.get("monitors"), list) else None


def read_status():
    data = paths.read_json(status_path(), {})
    return data if isinstance(data, dict) else {}


def write_status(active, reason, **extra):
    data = {"pid": os.getpid(), "active": bool(active), "reason": reason,
            "updated": time.strftime("%Y-%m-%dT%H:%M:%S")}
    data.update(extra)
    try:
        paths.write_json(status_path(), data)
    except OSError:
        pass
    return data


# ---------------------------------------------------------------- helper process control

_NO_WINDOW = 0x08000000
_DETACHED = 0x00000008
_NEW_GROUP = 0x00000200
_BREAKAWAY = 0x01000000


def supported():
    """Can the mouse fix run on this system?"""
    if IS_MAC:
        try:
            import importlib.util
            return importlib.util.find_spec("Quartz") is not None
        except (ImportError, ValueError):
            return False
    return IS_WINDOWS


def helper_command():
    """[program, args...] that runs the helper without a console window."""
    if IS_MAC:
        from . import manager
        return manager.launch_argv("--mouse")
    if getattr(sys, "frozen", False):
        return [sys.executable, "--mouse"]
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(pythonw):
        pythonw = sys.executable
    launcher = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "DeskSpan.pyw")
    return [pythonw, launcher, "--mouse"]


def _kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.OpenMutexW.restype = wintypes.HANDLE
    k.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.OpenEventW.restype = wintypes.HANDLE
    k.SetEvent.argtypes = [wintypes.HANDLE]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


def helper_running():
    """True while a helper holds the single-instance mutex (on a Mac: its pid file)."""
    if IS_MAC:
        from . import mousehook_mac
        return mousehook_mac.pid_alive(mousehook_mac.read_pid())
    if not IS_WINDOWS:
        return False
    k = _kernel32()
    h = k.OpenMutexW(0x00100000, False, MUTEX_NAME)  # SYNCHRONIZE
    if h:
        k.CloseHandle(h)
        return True
    return False


CONFLICTING = {"littlebigmouse.hook.exe": "LittleBigMouse", "littlebigmouse.daemon.exe": "LittleBigMouse",
               "lbm-hook.exe": "LittleBigMouse"}


def conflicting_tools():
    """Names of running programs that also remap the cursor between screens (they would fight ours)."""
    if not IS_WINDOWS:
        return []
    try:
        r = subprocess.run(["tasklist.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                           creationflags=_NO_WINDOW, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    found = set()
    for line in (r.stdout or "").splitlines():
        name = line.split('","', 1)[0].strip('"').lower()
        if name in CONFLICTING:
            found.add(CONFLICTING[name])
    return sorted(found)


def start_helper():
    """Start the helper detached and windowless. Returns False if one is already running."""
    if IS_MAC and not helper_running():
        subprocess.Popen(helper_command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True, cwd=paths.data_dir(), start_new_session=True)
        return True
    if not IS_WINDOWS or helper_running():
        return False
    cmd = helper_command()
    kwargs = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                  close_fds=True, cwd=paths.data_dir())
    try:
        subprocess.Popen(cmd, creationflags=_DETACHED | _NEW_GROUP | _NO_WINDOW | _BREAKAWAY, **kwargs)
    except OSError:  # not allowed to leave our job object: start inside it
        subprocess.Popen(cmd, creationflags=_DETACHED | _NEW_GROUP | _NO_WINDOW, **kwargs)
    return True


def stop_helper(timeout=2.0):
    """Ask the helper to exit; returns True once it is gone (False if it is still running after timeout)."""
    if IS_MAC:
        import signal
        from . import mousehook_mac
        pid = mousehook_mac.read_pid()
        if not mousehook_mac.pid_alive(pid):
            return True
        with open(mousehook_mac.stop_path(), "w", encoding="ascii") as f:
            f.write("stop")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and mousehook_mac.pid_alive(pid):
            time.sleep(0.05)
        if mousehook_mac.pid_alive(pid):          # not listening: make it go
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline and mousehook_mac.pid_alive(pid):
                time.sleep(0.05)
        alive = mousehook_mac.pid_alive(pid)
        if not alive and mousehook_mac.read_pid() == pid:
            try:
                os.remove(mousehook_mac.pid_path())    # it was killed before it could tidy up
            except OSError:
                pass
        return not alive
    if not IS_WINDOWS:
        return True
    k = _kernel32()
    h = k.OpenEventW(0x0002, False, STOP_EVENT_NAME)  # EVENT_MODIFY_STATE
    if h:
        k.SetEvent(h)
        k.CloseHandle(h)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not helper_running():
            return True
        time.sleep(0.05)
    return not helper_running()
