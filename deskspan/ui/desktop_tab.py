"""Desktop tab: taskbar per monitor, desktop icons, light and dark, and the screen saver."""
import datetime
import time

from PySide6.QtCore import QTime, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSpinBox, QTimeEdit, QVBoxLayout, QWidget,
)

from ..core import desktop, paths
from .saver import ScreenSaver

DEFAULTS = {"taskbars": {}, "icon_layouts": {}, "icons_auto_restore": False,
            "night": {"enabled": False, "start": "19:00", "end": "07:00"},
            "saver": {"enabled": False, "minutes": 10, "seconds": 30}}
KEEP_SECONDS = 5          # how often the slower checks run (night mode, screen saver)
BAR_MS = 80               # how often the mouse is looked at for taskbars that show at the edge
BAR_CHOICES = [(desktop.SHOW, "Always there"), (desktop.HOVER, "Hidden until the mouse goes to its edge"),
               (desktop.HIDE, "Never shown")]


def options(settings):
    """The saved desktop options, with every missing value filled in."""
    saved = settings.get("desktop") if isinstance(settings.get("desktop"), dict) else {}
    out = {}
    for key, default in DEFAULTS.items():
        value = saved.get(key, default)
        if isinstance(default, dict):
            value = dict(default, **(value if isinstance(value, dict) else {}))
        elif not isinstance(value, type(default)):
            value = default
        out[key] = value
    bars = {str(k): v for k, v in out["taskbars"].items() if v in desktop.MODES}
    for key in saved.get("hidden_taskbars") or []:          # the setting from before there were modes
        bars.setdefault(str(key), desktop.HIDE)
    out["taskbars"] = bars
    return out


def arrangement_key(layout):
    """Text naming the monitor arrangement, so icon positions are kept per arrangement."""
    return ";".join(sorted(desktop.rect_key(m.rect) for m in layout.monitors)) if layout else ""


def _time(text, fallback):
    t = QTime.fromString(str(text), "HH:mm")
    return t if t.isValid() else QTime.fromString(fallback, "HH:mm")


class DesktopTab(QWidget):
    message = Signal(str)

    def __init__(self, get_layout, settings, parent=None):
        super().__init__(parent)
        self.get_layout = get_layout
        self.settings = settings
        self.opts = options(settings)
        self.bar_boxes = {}
        self._filling = False
        self.saver = ScreenSaver(get_layout, self)
        self.saver.stopped.connect(self._saver_stopped)
        self._saver_rested = True       # the saver starts once per idle spell, not again right after it is dismissed

        v = QVBoxLayout(self)
        if not desktop.SUPPORTED:
            note = QLabel("Desktop management (taskbars, desktop icons, themes and the screen saver) is "
                          "available on Windows only for now.")
            note.setWordWrap(True)
            v.addWidget(note)
            v.addStretch(1)
            return

        # ---- taskbar
        box = QGroupBox("Taskbar")
        bv = QVBoxLayout(box)
        self.bar_grid = QGridLayout()
        self.bar_grid.setColumnStretch(2, 1)
        bv.addLayout(self.bar_grid)
        note = QLabel("Pick what each monitor's taskbar does. A common setup: the main screen's is always there, "
                      "the others stay out of the way until you push the mouse against their edge (or, where that edge "
                      "borders another screen, rest it there for a moment). Windows has no "
                      "setting for this, so DeskSpan does it while it is running and puts every taskbar back when "
                      "you quit. One limit: Windows still keeps a hidden taskbar's strip free, so maximised windows "
                      "stop short of it. The switch below frees that strip, but then every taskbar hides.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #999;")
        bv.addWidget(note)
        self.autohide = QCheckBox("Windows' own auto-hide for every taskbar, the main one too")
        self.autohide.toggled.connect(self._autohide_toggled)
        bv.addWidget(self.autohide)
        v.addWidget(box)

        # ---- desktop icons
        box = QGroupBox("Desktop icons")
        bv = QVBoxLayout(box)
        self.icons_shown = QCheckBox("Show desktop icons")
        self.icons_shown.toggled.connect(self._icons_toggled)
        bv.addWidget(self.icons_shown)
        row = QHBoxLayout()
        for text, slot in (("Remember where the icons are", self.save_icons), ("Put the icons back", self.restore_icons)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        self.restore_btn = b
        row.addStretch(1)
        bv.addLayout(row)
        self.icons_auto = QCheckBox("Put them back by themselves when monitors are plugged in, unplugged or rearranged")
        self.icons_auto.setChecked(self.opts["icons_auto_restore"])
        self.icons_auto.toggled.connect(self._save)
        bv.addWidget(self.icons_auto)
        self.icons_status = QLabel()
        self.icons_status.setWordWrap(True)
        self.icons_status.setStyleSheet("color: #999;")
        bv.addWidget(self.icons_status)
        v.addWidget(box)

        # ---- theme
        box = QGroupBox("Light and dark")
        bv = QVBoxLayout(box)
        row = QHBoxLayout()
        self.apps_dark = QCheckBox("Dark apps")
        self.windows_dark = QCheckBox("Dark taskbar and Start")
        self.transparency = QCheckBox("Transparency effects")
        for b in (self.apps_dark, self.windows_dark, self.transparency):
            b.toggled.connect(self._theme_toggled)
            row.addWidget(b)
        row.addStretch(1)
        bv.addLayout(row)
        row = QHBoxLayout()
        self.night = QCheckBox("Go dark by itself from")
        self.night.setChecked(self.opts["night"]["enabled"])
        self.night_start = QTimeEdit(_time(self.opts["night"]["start"], "19:00"))
        self.night_end = QTimeEdit(_time(self.opts["night"]["end"], "07:00"))
        for w in (self.night_start, self.night_end):
            w.setDisplayFormat("HH:mm")
        row.addWidget(self.night)
        row.addWidget(self.night_start)
        row.addWidget(QLabel("until"))
        row.addWidget(self.night_end)
        row.addWidget(QLabel("and light the rest of the day"))
        row.addStretch(1)
        bv.addLayout(row)
        self.night.toggled.connect(self._night_changed)
        self.night_start.timeChanged.connect(self._night_changed)
        self.night_end.timeChanged.connect(self._night_changed)
        v.addWidget(box)

        # ---- screen saver
        box = QGroupBox("Screen saver")
        bv = QVBoxLayout(box)
        row = QHBoxLayout()
        self.saver_on = QCheckBox("Show my library as a screen saver after")
        self.saver_on.setChecked(self.opts["saver"]["enabled"])
        self.saver_minutes = QSpinBox()
        self.saver_minutes.setRange(1, 240)
        self.saver_minutes.setValue(int(self.opts["saver"]["minutes"]))
        self.saver_minutes.setSuffix(" min")
        self.saver_seconds = QSpinBox()
        self.saver_seconds.setRange(5, 3600)
        self.saver_seconds.setValue(int(self.opts["saver"]["seconds"]))
        self.saver_seconds.setSuffix(" s")
        row.addWidget(self.saver_on)
        row.addWidget(self.saver_minutes)
        row.addWidget(QLabel("without input, a new picture every"))
        row.addWidget(self.saver_seconds)
        b = QPushButton("Try it now")
        b.clicked.connect(lambda: QTimer.singleShot(600, self.start_saver))
        row.addWidget(b)
        row.addStretch(1)
        bv.addLayout(row)
        for w in (self.saver_on.toggled, self.saver_minutes.valueChanged, self.saver_seconds.valueChanged):
            w.connect(self._save)
        note = QLabel("Each monitor shows its own part of the picture, so it lines up across your screens the way "
                      "the wallpaper does. Any key, click or mouse movement ends it. It waits while a full-screen "
                      "game, video or presentation is on. It runs while DeskSpan is running and does not lock the PC.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #999;")
        bv.addWidget(note)
        v.addWidget(box)
        v.addStretch(1)

        self.hover = desktop.HoverBars()
        self.bar_timer = QTimer(self, interval=BAR_MS, timeout=self._bars_tick)
        self._bars = []
        self._bars_age = 0
        self._windows_hides = False
        self.keep = QTimer(self, interval=KEEP_SECONDS * 1000, timeout=self._tick)
        self.keep.start()
        self.icon_timer = QTimer(self, singleShot=True, interval=4000, timeout=lambda: self.restore_icons(quiet=True))
        self._last_night = None
        self.refresh()
        QTimer.singleShot(1500, self._tick)
        QTimer.singleShot(1500, self._bars_changed)

    # ---- settings
    def _save(self, *_a):
        if self._filling:
            return
        self.opts["icons_auto_restore"] = self.icons_auto.isChecked()
        self.opts["night"] = {"enabled": self.night.isChecked(), "start": self.night_start.time().toString("HH:mm"),
                              "end": self.night_end.time().toString("HH:mm")}
        self.opts["saver"] = {"enabled": self.saver_on.isChecked(), "minutes": self.saver_minutes.value(),
                              "seconds": self.saver_seconds.value()}
        self.settings["desktop"] = self.opts
        paths.save_settings(self.settings)

    def _try(self, what, fn, *args):
        """Run a Windows call; a failure becomes a status message, never a crash."""
        try:
            return fn(*args)
        except (desktop.DesktopError, OSError) as e:
            self.message.emit("%s: %s" % (what, e))
            return None

    # ---- showing what Windows has now
    def refresh(self):
        if not desktop.SUPPORTED:
            return
        self._filling = True
        self._fill_bars()
        self.autohide.setChecked(bool(self._try("Taskbar", desktop.taskbar_autohide)))
        self.icons_shown.setChecked(bool(self._try("Desktop icons", desktop.icons_visible)))
        now = self._try("Theme", desktop.theme) or {}
        self.apps_dark.setChecked(bool(now.get("apps_dark")))
        self.windows_dark.setChecked(bool(now.get("windows_dark")))
        self.transparency.setChecked(bool(now.get("transparency", True)))
        self._filling = False
        self._icons_status()

    def layout_changed(self):
        if desktop.SUPPORTED:
            self.refresh()

    def _fill_bars(self):
        while self.bar_grid.count():
            w = self.bar_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.bar_boxes = {}
        layout = self.get_layout()
        for row, m in enumerate(layout.monitors if layout else []):
            key = desktop.rect_key(m.rect)
            self.bar_grid.addWidget(QLabel("<b>%s</b>%s" % (m.label or m.key, "  (main)" if m.primary else "")), row, 0)
            box = QComboBox()
            for mode, text in BAR_CHOICES:
                box.addItem(text, mode)
            box.setCurrentIndex(max(0, box.findData(self.opts["taskbars"].get(key, desktop.SHOW))))
            box.currentIndexChanged.connect(self._bars_toggled)
            self.bar_grid.addWidget(box, row, 1)
            self.bar_boxes[key] = box

    # ---- taskbar
    def _bars_toggled(self):
        if self._filling:
            return
        known = {k: box.currentData() for k, box in self.bar_boxes.items()}
        # keep the choices made for monitors that are not attached right now
        self.opts["taskbars"] = {k: v for k, v in dict(self.opts["taskbars"], **known).items() if v != desktop.SHOW}
        self._save()
        if self.opts["taskbars"] and self._try("Taskbar", desktop.taskbar_autohide):
            # Windows' own auto-hide would hide the main taskbar too and moves the taskbars off their screens
            self._try("Taskbar", desktop.set_taskbar_autohide, False)
            self._filling = True
            self.autohide.setChecked(False)
            self._filling = False
        self._bars_changed()
        modes = list(known.values())
        self.message.emit("Taskbars: %d always there, %d at the mouse, %d never" % (
            modes.count(desktop.SHOW), modes.count(desktop.HOVER), modes.count(desktop.HIDE)))

    def _bars_changed(self):
        """Start or stop watching the mouse, and put the taskbars the way the choices say."""
        self._bars_age = 0
        if any(v != desktop.SHOW for v in self.opts["taskbars"].values()):
            self.bar_timer.start()
            self._bars_tick()
        else:
            self.bar_timer.stop()
            self._try("Taskbar", desktop.show_all_taskbars)

    def _bars_tick(self):
        try:
            if self._bars_age <= 0:             # Explorer makes new taskbars when it restarts or monitors change
                self._bars, self._bars_age = desktop.taskbars(), 1000 // BAR_MS
                self._windows_hides = desktop.taskbar_autohide()
            self._bars_age -= 1
            if self._windows_hides:             # Windows' own auto-hide is on: it is in charge of every taskbar
                return
            hovering = bool(self.hover._up)
            wanted = self.hover.wanted(self._bars, self.opts["taskbars"], desktop.cursor(), time.monotonic(),
                                       held=hovering and desktop.taskbar_in_use())
            for bar in self._bars:
                bar["visible"] = bool(desktop._u.IsWindowVisible(bar["hwnd"]))
            desktop.set_taskbars(wanted, self._bars)
        except (desktop.DesktopError, OSError):
            self._bars_age = 0

    def _autohide_toggled(self, on):
        if self._filling:
            return
        if on and self.opts["taskbars"]:
            self._try("Taskbar", desktop.show_all_taskbars)       # hand every taskbar back to Windows first
            self.message.emit("Windows' auto-hide is on: the choices per monitor wait until it is off again")
        self._try("Taskbar", desktop.set_taskbar_autohide, on)
        self._bars_age = 0

    # ---- icons
    def _icons_toggled(self, on):
        if not self._filling:
            self._try("Desktop icons", desktop.set_icons_visible, on)

    def _saved_icons(self):
        return self.opts["icon_layouts"].get(arrangement_key(self.get_layout()))

    def _icons_status(self):
        saved = self._saved_icons()
        text = ("%d icon positions remembered for this monitor arrangement." % len(saved)) if saved \
            else "Nothing remembered yet for this monitor arrangement."
        if self._try("Desktop icons", desktop.icons_auto_arranged):
            text += " 'Auto arrange icons' is on in Windows (right-click the desktop > View), so icons cannot be moved."
        self.icons_status.setText(text)
        self.restore_btn.setEnabled(bool(saved))

    def save_icons(self):
        found = self._try("Desktop icons", desktop.icon_positions)
        if found is None:
            return
        self.opts["icon_layouts"][arrangement_key(self.get_layout())] = found
        self._save()
        self._icons_status()
        self.message.emit("Remembered where %d desktop icons are" % len(found))

    def restore_icons(self, quiet=False):
        saved = self._saved_icons()
        if not saved:
            return
        result = self._try("Desktop icons", desktop.restore_icon_positions, saved)
        if result is None:
            return
        moved, missing = result
        if moved or not quiet:
            self.message.emit("Put %d desktop icon%s back%s" % (
                moved, "" if moved == 1 else "s",
                " (%d no longer on the desktop)" % len(missing) if missing else ""))

    def screens_changed(self):
        """Monitors were plugged, unplugged or moved: Windows shuffles icons and remakes taskbars."""
        if not desktop.SUPPORTED:
            return
        self.refresh()
        self._bars_age = 0
        if self.opts["icons_auto_restore"]:
            self.icon_timer.start()             # after Windows has finished its own rearranging

    # ---- theme
    def _theme_toggled(self):
        if not self._filling:
            self._try("Theme", lambda: desktop.set_theme(apps_dark=self.apps_dark.isChecked(),
                                                         windows_dark=self.windows_dark.isChecked(),
                                                         transparency=self.transparency.isChecked()))

    def _night_changed(self, *_a):
        self._save()
        self._last_night = None
        self._tick()

    def _apply_night(self):
        night = self.opts["night"]
        if not night["enabled"]:
            return
        dark = desktop.night_now(_time(night["start"], "19:00").toPython(), _time(night["end"], "07:00").toPython(),
                                 datetime.datetime.now().time())
        if dark != self._last_night:            # only at the change-over, so a manual switch in between is kept
            self._last_night = dark
            if self._try("Theme", lambda: desktop.set_theme(apps_dark=dark, windows_dark=dark)):
                self.message.emit("Switched Windows to %s" % ("dark" if dark else "light"))
            self.refresh()

    # ---- screen saver
    def start_saver(self):
        if not self.saver.start(self.opts["saver"]["seconds"]):
            self.message.emit("The screen saver needs at least one wallpaper in the library.")

    def _saver_stopped(self):
        self._saver_rested = False

    def _check_saver(self):
        saver = self.opts["saver"]
        idle = self._try("Screen saver", desktop.idle_seconds) or 0.0
        if idle < KEEP_SECONDS * 2:
            self._saver_rested = True
        if (saver["enabled"] and self._saver_rested and not self.saver.active and idle >= saver["minutes"] * 60
                and not self._try("Screen saver", desktop.busy)):
            self.saver.start(saver["seconds"])

    # ---- keeping it so
    def _tick(self):
        self._apply_night()
        self._check_saver()

    def shutdown(self):
        """DeskSpan is quitting: end the saver and give every monitor its taskbar back."""
        if not desktop.SUPPORTED:
            return
        self.keep.stop()
        self.icon_timer.stop()
        self.bar_timer.stop()
        self.saver.stop()
        if self.opts["taskbars"]:
            self._try("Taskbar", desktop.show_all_taskbars)
