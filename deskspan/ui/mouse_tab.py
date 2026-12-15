"""Mouse tab: make the cursor cross between monitors at the physically matching point."""
import sys

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QGroupBox, QLabel, QRadioButton, QVBoxLayout, QWidget

from ..core import mouse, paths
from .calibrate import LayoutMap

IS_MAC = sys.platform == "darwin"
MOD_KEY = "Control" if IS_MAC else "Ctrl"


class MouseTab(QWidget):
    changed = Signal()

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.opts = mouse.normalise_options(settings.get("mouse"))
        v = QVBoxLayout(self)
        intro = QLabel(
            "Your operating system moves the cursor between monitors by pixels, so on screens of different sizes "
            "or densities it jumps: leave one screen half way up its edge and you arrive somewhere else on the next. "
            "With the mouse fix on, DeskSpan uses your calibrated desk to move the cursor to the point that is "
            "physically across the gap, so it travels in a straight line from screen to screen.")
        intro.setWordWrap(True)
        v.addWidget(intro)

        self.enabled = QCheckBox("Fix the mouse between monitors")
        self.enabled.setStyleSheet("font-weight: bold;")
        self.enabled.setChecked(self.opts["enabled"])
        self.enabled.toggled.connect(self.save)
        v.addWidget(self.enabled)

        box = QGroupBox("When nothing is directly across from where the cursor leaves")
        bv = QVBoxLayout(box)
        self.nearest = QRadioButton("Jump to the nearest point of the next monitor (easy to reach corners)")
        self.block = QRadioButton("Stop at the edge, like a wall (the cursor only crosses where screens face each other)")
        group = QButtonGroup(self)
        group.addButton(self.nearest)
        group.addButton(self.block)
        (self.block if self.opts["corner_mode"] == "block" else self.nearest).setChecked(True)
        self.nearest.toggled.connect(self.save)
        bv.addWidget(self.nearest)
        bv.addWidget(self.block)
        v.addWidget(box)

        self.bypass = QCheckBox("Hold %s to cross the normal way" % MOD_KEY)
        self.bypass.setChecked(self.opts["bypass_ctrl"])
        self.bypass.toggled.connect(self.save)
        v.addWidget(self.bypass)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.RichText)
        v.addWidget(self.status)
        self.map = LayoutMap(editable=False)
        v.addWidget(self.map, 1)
        note = QLabel(
            "The fix runs in a small separate program while DeskSpan is running (also in the %s). It only "
            "changes where the cursor lands when it moves to another screen; pointer speed is unchanged. "
            "Pens, tablets, remote desktop and automation tools are left alone." % (
                "menu bar" if IS_MAC else "notification area"))
        note.setWordWrap(True)
        note.setStyleSheet("color: #999;")
        v.addWidget(note)
        if IS_MAC:
            mac = QLabel("On a Mac this needs the Accessibility permission (System Settings > Privacy & Security > "
                         "Accessibility). The Mac version of the mouse fix is new: please report how it behaves.")
            mac.setWordWrap(True)
            v.addWidget(mac)

        self._layout = None
        self._calibrated = False
        self._conflicts = []
        self.timer = QTimer(self, interval=1500, timeout=self.refresh_status)

    def options(self):
        return self.opts

    def set_layout(self, layout, calibrated):
        self._layout, self._calibrated = layout, calibrated
        self.map.set_layout(layout)
        self.refresh_status()

    def save(self, *_):
        self.opts = mouse.normalise_options({"enabled": self.enabled.isChecked(),
                                             "corner_mode": "block" if self.block.isChecked() else "nearest",
                                             "bypass_ctrl": self.bypass.isChecked()})
        self.settings["mouse"] = self.opts
        paths.save_settings(self.settings)
        self._conflicts = mouse.conflicting_tools() if self.opts["enabled"] else []
        self.changed.emit()
        QTimer.singleShot(1200, self.refresh_status)

    def showEvent(self, e):
        super().showEvent(e)
        self._conflicts = mouse.conflicting_tools() if self.opts["enabled"] else []
        self.refresh_status()
        self.timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def refresh_status(self):
        lines = []
        if not mouse.supported():
            lines.append("<span style='color:#d9534f'>The mouse fix is not available on this system.</span>")
        elif not self.opts["enabled"]:
            lines.append("Off.")
        else:
            running = mouse.helper_running()
            st = mouse.read_status()
            if running and st.get("active"):
                lines.append("<b style='color:#4caf50'>On</b>: %s." % st.get("reason", "running"))
            elif running:
                lines.append("<b style='color:#e0a030'>Paused</b>: %s." % st.get("reason", "waiting"))
            else:
                reason = st.get("reason") or "starting"
                lines.append("<b style='color:#e0a030'>Not running</b> (%s)." % reason)
        if self.opts["enabled"] and not self._calibrated:
            lines.append("<span style='color:#e0a030'>Your desk is not calibrated and saved yet, so the fix uses "
                         "sizes reported by the monitors with an estimated bezel gap. Calibrate on the Monitors "
                         "tab for the best result.</span>")
        if self._conflicts:
            lines.append("<span style='color:#d9534f'>%s is running and also moves the cursor between screens. "
                         "Quit it while the DeskSpan mouse fix is on, or the two will fight.</span>"
                         % " and ".join(self._conflicts))
        self.status.setText("<br>".join(lines))
