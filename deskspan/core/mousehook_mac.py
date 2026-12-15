"""The mouse-fix helper on macOS: a Quartz event tap in its own small process.

Same idea as the Windows helper (mousehook.py) and the same routing maths (mouse.route):
when a move would take the cursor off its screen, put it on the physically matching
point of the screen across the gap instead.

macOS coordinates are global points with the origin at the top-left of the main
display, the same space as mouse.json's rectangles on a Mac. The tap needs the
Accessibility permission; until it is granted the helper waits and says so in its
status file. It exits when mouse.json is removed or switched off, or on SIGTERM.
"""
import os
import sys
import threading
import time

from . import mouse, paths


def pid_path():
    return os.path.join(paths.data_dir(), "mouse.pid")


def read_pid():
    try:
        with open(pid_path(), encoding="ascii") as f:
            return int(f.read().strip() or 0)
    except (OSError, ValueError):
        return 0


def stop_path():
    return os.path.join(paths.data_dir(), "mouse-stop")


def pid_alive(pid):
    if pid <= 0:
        return False
    try:                                      # collect it if it is our own finished child (no zombies)
        done, _status = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            return False
    except (ChildProcessError, OSError):
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def current_signature():
    """[(rect, px_w, px_h)] of the attached displays, CoreGraphics only (safe off the main thread)."""
    from . import detect
    cg = detect._cg()
    out = []
    for did in detect.mac_display_ids():
        rect = detect.mac_display_rect(did)
        mode = cg.CGDisplayCopyDisplayMode(did)
        if mode:
            px = (cg.CGDisplayModeGetPixelWidth(mode), cg.CGDisplayModeGetPixelHeight(mode))
            cg.CGDisplayModeRelease(mode)
        else:
            px = (cg.CGDisplayPixelsWide(did), cg.CGDisplayPixelsHigh(did))
        out.append((rect, int(px[0]), int(px[1])))
    return mouse.signature_of(out)


class Engine:
    def __init__(self, Q):
        self.Q = Q
        self.screens = []
        self.jump = []
        self.active = False
        self.corner_mode = "nearest"
        self.bypass = True
        self.last = None
        self.tap = None
        self.events = self.remaps = self.errors = 0
        self.cfg_mtime = None
        self.cfg = None
        self.reason = ""

    # ---- the tap callback: keep it short
    def callback(self, _proxy, etype, event, _refcon):
        Q = self.Q
        try:
            if etype in (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput):
                if self.tap is not None:
                    Q.CGEventTapEnable(self.tap, True)
                return event
            self.events += 1
            loc = Q.CGEventGetLocation(event)
            last = self.last
            if not self.active or last is None:
                self.last = (loc.x, loc.y)
                return event
            if self.bypass and Q.CGEventGetFlags(event) & Q.kCGEventFlagMaskControl:
                self.last = (loc.x, loc.y)
                return event
            dx = Q.CGEventGetDoubleValueField(event, Q.kCGMouseEventDeltaX)
            dy = Q.CGEventGetDoubleValueField(event, Q.kCGMouseEventDeltaY)
            px, py = last
            nx, ny = px + dx, py + dy
            screens = self.screens
            ci = mouse.find_screen(screens, int(px), int(py))
            if ci < 0 or screens[ci].contains(int(nx), int(ny)):
                self.last = (loc.x, loc.y)
                return event
            lim = self.jump[ci]
            if abs(dx) > lim or abs(dy) > lim:           # tablet, remote control: leave it alone
                self.last = (loc.x, loc.y)
                return event
            target = mouse.route(screens, ci, int(px), int(py), int(round(nx)), int(round(ny)), self.corner_mode)
            if target is None:
                self.last = (loc.x, loc.y)
                return event
            point = Q.CGPointMake(float(target[0]), float(target[1]))
            Q.CGEventSetLocation(event, point)
            Q.CGWarpMouseCursorPosition(point)
            self.last = (float(target[0]), float(target[1]))
            self.remaps += 1
        except Exception:
            self.errors += 1
        return event

    # ---- config and displays (watcher thread)
    def load_config(self):
        try:
            mtime = os.path.getmtime(mouse.config_path())
        except OSError:
            return "gone"
        if mtime == self.cfg_mtime:
            return "same"
        self.cfg_mtime = mtime
        cfg = mouse.read_config()
        if not cfg:
            return "gone"
        opts = mouse.normalise_options(cfg.get("options"))
        if not opts["enabled"]:
            return "off"
        self.cfg = cfg
        self.corner_mode, self.bypass = opts["corner_mode"], opts["bypass_ctrl"]
        screens = mouse.screens_from_config(cfg)
        self.jump = [max(300, min(s.r - s.l, s.b - s.t) // 2) for s in screens]
        self.screens = screens
        return "loaded"

    def check_displays(self):
        want = mouse.signature_of([(tuple(r), w, h) for r, w, h in (self.cfg or {}).get("signature", [])])
        try:
            now = current_signature()
        except Exception as e:
            return False, "cannot read displays: %s" % e
        if want and now == want:
            return True, "layout matches"
        return False, "monitors changed - recalibrate or re-detect"


def _trusted(prompt):
    try:
        from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt
        return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: bool(prompt)}))
    except Exception:
        try:
            from ApplicationServices import AXIsProcessTrusted
            return bool(AXIsProcessTrusted())
        except Exception:
            return True   # cannot tell: try the tap and see


def run():
    try:
        import Quartz as Q
    except ImportError:
        mouse.write_status(False, "needs PyObjC (pyobjc-framework-Quartz)")
        return 1
    other = read_pid()
    if other and other != os.getpid() and pid_alive(other):
        return 0                                   # already running
    with open(pid_path(), "w", encoding="ascii") as f:
        f.write(str(os.getpid()))
    try:
        os.remove(stop_path())                     # a stale stop request from before
    except OSError:
        pass

    eng = Engine(Q)
    first = eng.load_config()
    if first in ("gone", "off"):
        mouse.write_status(False, "no calibrated layout" if first == "gone" else "switched off")
        _cleanup()
        return 0

    prompted = False
    while not _trusted(prompt=not prompted):
        prompted = True
        mouse.write_status(False, "needs the Accessibility permission (System Settings > Privacy & Security > "
                                  "Accessibility), then turn the mouse fix off and on")
        for _ in range(4):
            time.sleep(0.5)
            if eng.load_config() in ("gone", "off"):
                _cleanup()
                return 0

    mask = 0
    for t in (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDragged, Q.kCGEventRightMouseDragged,
              Q.kCGEventOtherMouseDragged):
        mask |= Q.CGEventMaskBit(t)
    tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap, Q.kCGEventTapOptionDefault, mask,
                             eng.callback, None)
    if tap is None:
        mouse.write_status(False, "macOS did not allow the mouse tap (check the Accessibility permission)")
        _cleanup()
        return 1
    eng.tap = tap
    try:
        Q.CGSetLocalEventsSuppressionInterval(0.0)     # warps must not freeze the pointer for 250 ms
    except Exception:
        pass
    source = Q.CFMachPortCreateRunLoopSource(None, tap, 0)
    loop = Q.CFRunLoopGetCurrent()
    Q.CFRunLoopAddSource(loop, source, Q.kCFRunLoopCommonModes)
    Q.CGEventTapEnable(tap, True)
    pos = Q.CGEventGetLocation(Q.CGEventCreate(None))
    eng.last = (pos.x, pos.y)

    stop = threading.Event()

    def watch():
        last_reason = None
        while not stop.is_set():
            state = eng.load_config()
            if state in ("gone", "off"):
                eng.reason = "switched off" if state == "off" else "no calibrated layout"
                break
            ok, reason = eng.check_displays()
            eng.active = ok
            if reason != last_reason:
                mouse.write_status(ok, reason, profile=(eng.cfg or {}).get("profile", ""))
                last_reason = reason
            # a signal handler cannot run while the main thread sits in the run loop, so DeskSpan asks
            # us to stop with a file; check it often so stopping feels immediate
            for _ in range(4):
                if os.path.exists(stop_path()):
                    eng.reason = "stopped"
                    try:
                        os.remove(stop_path())
                    except OSError:
                        pass
                    stop.set()
                    break
                stop.wait(0.25)
        Q.CFRunLoopStop(loop)

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try:
        Q.CFRunLoopRun()
    finally:
        stop.set()
        Q.CGEventTapEnable(tap, False)
        mouse.write_status(False, eng.reason or "stopped", events=eng.events, remaps=eng.remaps, errors=eng.errors)
        _cleanup()
    return 0


def _cleanup():
    try:
        if read_pid() == os.getpid():
            os.remove(pid_path())
    except OSError:
        pass


if __name__ == "__main__":
    sys.exit(run())
