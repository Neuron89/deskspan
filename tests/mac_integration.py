"""End-to-end checks that need a real macOS session (run by CI on the macOS runners).

Not a pytest module: it changes the desktop picture and starts the app, so it only runs
where that is harmless. Exits non-zero on the first failure.
"""
import os
import subprocess
import sys
import tempfile
import time

os.environ["DESKSPAN_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deskspan.core import compose, detect, library, manager, mouse, paths  # noqa: E402


def step(text):
    print("==>", text, flush=True)


step("detect monitors")
layout = detect.detect_monitors()
print(detect.describe(layout))
assert layout.monitors, "no monitors found"

step("make a set and put it on the desktop")
tiles = compose.tiles_pattern(layout, ["#203040", "#c471ed"], "linear", 45)
info = library.create_set("ci-test", tiles, layout, kind="color")
report = library.apply_set(info.name)
print("\n".join(report))
from AppKit import NSScreen, NSWorkspace  # noqa: E402
ws = NSWorkspace.sharedWorkspace()
shown = [str(ws.desktopImageURLForScreen_(s).path()) for s in NSScreen.screens()]
print("desktop pictures now:", shown)
assert any(p.startswith(info.folder) for p in shown), "macOS did not take the wallpaper"
assert manager.live_rects(), "no live rectangles"

step("apply again after editing (same file path)")
tiles = compose.tiles_pattern(layout, ["#000000"], "solid")
info = library.create_set("ci-test", tiles, layout, kind="color", replace="ci-test")
library.apply_set(info.name)
shown = [str(ws.desktopImageURLForScreen_(s).path()) for s in NSScreen.screens()]
assert any(p.startswith(info.folder) for p in shown), "re-apply failed"

step("start at login (LaunchAgent written and removed)")
manager.set_startup(True)
assert manager.startup_enabled()
manager.set_startup(False)
assert not manager.startup_enabled()

step("mouse helper starts, reports, and stops")
assert mouse.supported(), "Quartz not available"
mouse.write_config(layout, {"enabled": True})
assert mouse.start_helper()
deadline = time.time() + 15
while time.time() < deadline and not mouse.read_status().get("reason"):
    time.sleep(0.3)
st = mouse.read_status()
print("helper status:", st)
assert st.get("reason"), "helper wrote no status"
assert mouse.helper_running(), "helper is not running"
t0 = time.time()
assert mouse.stop_helper(5), "helper did not stop"
print("stopped in %.1fs, status: %s" % (time.time() - t0, mouse.read_status()))
from deskspan.core import mousehook_mac  # noqa: E402
assert not os.path.exists(mousehook_mac.pid_path()), "pid file left behind"
assert not mouse.helper_running()
step("mouse helper can be started again")
assert mouse.start_helper()
time.sleep(2)
assert mouse.helper_running(), "second start failed"
assert mouse.stop_helper(5), "second stop failed"

step("the app starts (offscreen) and quits")
code = ("import os,sys; os.environ['QT_QPA_PLATFORM']='offscreen'; sys.path.insert(0, %r);"
        "from PySide6.QtWidgets import QApplication; app=QApplication([]);"
        "from deskspan.ui.app import MainWindow; w=MainWindow(start_hidden=True); app.processEvents();"
        "print('tabs', w.tabs.count(), 'monitors', len(w.monitors.layout_.monitors)); w.quit(); print('ok')"
        % os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                     env=dict(os.environ))
print(out.stdout, out.stderr[-2000:])
assert out.returncode == 0 and "ok" in out.stdout, "app did not start"

step("data folder")
print(paths.data_dir(), sorted(os.listdir(paths.data_dir())))
print("ALL MAC CHECKS PASSED")
