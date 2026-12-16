"""Monitors tab: detected monitors, physical sizes, calibration and profiles."""
from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDoubleSpinBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import APP_NAME
from ..core import detect, layout as L, paths
from .calibrate import CalibrationSession, LayoutMap

SOURCE_TEXT = {"edid": "monitor (EDID)", "user": "you", "default": "guess - please check", "diagonal": "you"}


class MonitorsTab(QWidget):
    """Owns the current layout; emits layout_changed whenever it changes."""
    layout_changed = Signal()
    message = Signal(str)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.layout_ = L.Layout()
        self.scales = {}
        self.dirty = False
        self.session = None
        self._filling = False

        v = QVBoxLayout(self)
        intro = QLabel(
            "DeskSpan measures your desk in inches. Check each monitor's size below (fix the diagonal if it is "
            "wrong or was guessed), then press <b>Calibrate on screens</b> and nudge the monitors until the lines "
            "and circles meet across the bezels. Save the result as a profile. Spanned wallpapers and the mouse "
            "fix both use this layout.")
        intro.setWordWrap(True)
        v.addWidget(intro)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["Name", "Resolution", "Windows position", "Scaling", "Diagonal (in)",
                                              "Pixels per inch", "Size (in)", "Size from"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.itemChanged.connect(self._label_edited)
        self.table.setMaximumHeight(190)
        v.addWidget(self.table)

        self.map = LayoutMap(editable=False)
        v.addWidget(self.map, 1)

        row = QHBoxLayout()
        self.calibrate_btn = QPushButton("Calibrate on screens...")
        self.calibrate_btn.setStyleSheet("font-weight: bold; padding: 8px 18px;")
        self.calibrate_btn.clicked.connect(self.calibrate)
        row.addWidget(self.calibrate_btn)
        b = QPushButton("Detect monitors again")
        b.clicked.connect(lambda: self.detect(initial=False))
        row.addWidget(b)
        b = QPushButton("Start over from Windows arrangement")
        b.clicked.connect(self.reseed)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("Profile:"))
        self.profile_box = QComboBox()
        self.profile_box.setMinimumWidth(220)
        row.addWidget(self.profile_box)
        for text, slot in (("Load", self.load_selected_profile), ("Save as...", self.save_profile),
                           ("Delete", self.delete_profile), ("Open data folder", self.open_data_folder)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.profile_status = QLabel()
        v.addWidget(self.profile_status)

    # ---- state
    def calibrated(self):
        """True when the layout comes from a saved profile and has not been changed since."""
        return bool(self.layout_.name) and not self.dirty

    def detect(self, initial=False):
        try:
            found = detect.detect_monitors()
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, "Could not detect monitors:\n%s" % e)
            return
        self.scales = getattr(found, "scales", {})
        loaded = ""
        names = L.list_profiles()
        last = self.settings.get("last_profile", "")
        for name in ([last] if last in names else []) + [n for n in names if n != last]:
            try:
                saved = L.load_profile(name)
            except (OSError, ValueError, KeyError):
                continue
            if L.carry_over(found, saved):
                found.name = loaded = name
                break
            found = detect.detect_monitors()   # undo a partial carry-over
        self.layout_ = found
        self.dirty = False
        self._changed()
        self.refresh_profiles()
        if loaded:
            self.message.emit("Loaded profile '%s' for these monitors" % loaded)
        else:
            self.message.emit("Detected %d monitor(s); layout seeded from the Windows arrangement" % len(found.monitors))

    def reseed(self):
        L.seed_from_windows(self.layout_)
        self.dirty = True
        self._changed()

    def _changed(self):
        self.layout_.normalise()
        self._fill_table()
        self.map.set_layout(self.layout_)
        name = self.layout_.name
        guessed = [m.label for m in self.layout_.monitors if m.ppi_source == "default"]
        text = ("Profile: <b>%s</b>%s" % (name, " (changed, not saved)" if self.dirty else "")) if name \
            else "Not calibrated yet. Calibration is saved by itself, so you only do it once."
        if guessed:
            text += "<br><span style='color:#d9534f'>No size information for: %s. Enter the diagonal.</span>" % ", ".join(guessed)
        self.profile_status.setText(text)
        self.layout_changed.emit()

    # ---- table
    def _refresh_table_values(self):
        for row, m in enumerate(self.layout_.monitors):
            self.table.item(row, 0).setText(m.label)
            for col, value in ((4, m.diagonal_in), (5, m.ppi)):
                box = self.table.cellWidget(row, col)
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)
            self.table.item(row, 6).setText("%.2f x %.2f" % (m.w_in, m.h_in))
            src = self.table.item(row, 7)
            src.setText(SOURCE_TEXT.get(m.ppi_source, m.ppi_source))
            src.setForeground(QColor("#d9534f") if m.ppi_source == "default" else self.palette().text().color())

    def _fill_table(self):
        self._filling = True
        mons = self.layout_.monitors
        shown = [(self.table.item(r, 0).data(Qt.UserRole), self.table.item(r, 1).text()) if self.table.item(r, 0) else None
                 for r in range(self.table.rowCount())]
        if shown and shown == [(m.key, "%d x %d" % (m.px_w, m.px_h)) for m in mons]:
            for row, m in enumerate(mons):
                self.table.item(row, 2).setText("%d, %d%s" % (m.rect[0], m.rect[1], "  (main)" if m.primary else ""))
                self.table.item(row, 3).setText("%d%%" % round(self.scales.get(m.key, 1.0) * 100))
            self._refresh_table_values()
            self._filling = False
            return
        self.table.setRowCount(0)
        self.table.setRowCount(len(mons))
        for row, m in enumerate(mons):
            item = QTableWidgetItem(m.label)
            item.setData(Qt.UserRole, m.key)
            self.table.setItem(row, 0, item)
            fixed = ["%d x %d" % (m.px_w, m.px_h),
                     "%d, %d%s" % (m.rect[0], m.rect[1], "  (main)" if m.primary else ""),
                     "%d%%" % round(self.scales.get(m.key, 1.0) * 100)]
            for col, text in enumerate(fixed, start=1):
                it = QTableWidgetItem(text)
                it.setFlags(Qt.ItemIsEnabled)
                self.table.setItem(row, col, it)
            diag = QDoubleSpinBox()
            diag.setRange(5.0, 150.0)
            diag.setDecimals(2)
            diag.setSingleStep(0.1)
            diag.setValue(m.diagonal_in)
            diag.setKeyboardTracking(False)
            diag.valueChanged.connect(lambda val, key=m.key: self._diagonal_edited(key, val))
            self.table.setCellWidget(row, 4, diag)
            ppi = QDoubleSpinBox()
            ppi.setRange(10.0, 1000.0)
            ppi.setDecimals(2)
            ppi.setSingleStep(0.5)
            ppi.setValue(m.ppi)
            ppi.setKeyboardTracking(False)
            ppi.valueChanged.connect(lambda val, key=m.key: self._ppi_edited(key, val))
            self.table.setCellWidget(row, 5, ppi)
            for col, text in ((6, "%.2f x %.2f" % (m.w_in, m.h_in)), (7, SOURCE_TEXT.get(m.ppi_source, m.ppi_source))):
                it = QTableWidgetItem(text)
                it.setFlags(Qt.ItemIsEnabled)
                if col == 7 and m.ppi_source == "default":
                    it.setForeground(QColor("#d9534f"))
                self.table.setItem(row, col, it)
        self._filling = False

    def _set_ppi(self, key, ppi):
        m = self.layout_.get(key)
        cx, cy = m.x_in + m.w_in / 2, m.y_in + m.h_in / 2   # keep the screen centred where it was
        m.ppi, m.ppi_source = ppi, "user"
        m.x_in, m.y_in = cx - m.w_in / 2, cy - m.h_in / 2
        self.dirty = True
        self.autosave("Monitor size")

    def _diagonal_edited(self, key, value):
        if not self._filling:
            m = self.layout_.get(key)
            self._set_ppi(key, L.ppi_from_diagonal(m.px_w, m.px_h, value))

    def _ppi_edited(self, key, value):
        if not self._filling:
            self._set_ppi(key, value)

    def _label_edited(self, item):
        if self._filling or item.column() != 0:
            return
        m = self.layout_.get(item.data(Qt.UserRole))
        m.label = item.text().strip() or m.key
        self.dirty = True
        self.map.update()
        self.autosave("Monitor name")

    # ---- calibration
    def calibrate(self):
        if self.session or not self.layout_.monitors:
            return
        self.session = CalibrationSession(self.layout_, self)
        self.session.finished.connect(self._calibration_finished)
        if not self.session.start():
            self.session.cancel()
            QMessageBox.warning(self, APP_NAME, "Could not open a calibration window on any monitor.")

    def _calibration_finished(self, result):
        self.session = None
        if result is not None:
            result.scales = self.scales
            self.layout_ = result
            self.dirty = True
            self.autosave("Calibration")
        win = self.window()
        win.raise_()
        win.activateWindow()

    def cancel_calibration(self):
        if self.session:
            self.session.cancel()

    # ---- profiles
    def refresh_profiles(self):
        self.profile_box.clear()
        self.profile_box.addItems(L.list_profiles())
        if self.layout_.name:
            self.profile_box.setCurrentText(self.layout_.name)

    def autosave(self, what="Layout"):
        """Keep a calibration or size change straight away, so a restart or an update cannot lose it.

        It goes to the profile in use, or to a new one ("My desk") when there is none yet."""
        name = self.layout_.name or L.free_profile_name()
        try:
            L.save_profile(self.layout_, name)
        except (OSError, ValueError) as e:
            self._changed()
            self.message.emit("%s kept for now, but it could not be saved: %s" % (what, e))
            return
        self.settings["last_profile"] = name
        paths.save_settings(self.settings)
        self.dirty = False
        self.refresh_profiles()
        self._changed()
        self.message.emit("%s saved to profile '%s'" % (what, name))

    def save_profile(self):
        name, ok = QInputDialog.getText(self, "Save profile", "Profile name:", text=self.layout_.name or "My desk")
        name = paths.safe_name(name, "") if ok else ""
        if not name:
            return
        if name in L.list_profiles() and name != self.layout_.name:
            if QMessageBox.question(self, APP_NAME, "Replace the profile '%s'?" % name) != QMessageBox.Yes:
                return
        L.save_profile(self.layout_, name)
        self.settings["last_profile"] = name
        paths.save_settings(self.settings)
        self.dirty = False
        self.refresh_profiles()
        self._changed()
        self.message.emit("Saved profile '%s'" % name)

    def load_selected_profile(self):
        name = self.profile_box.currentText()
        if not name:
            return
        try:
            saved = L.load_profile(name)
            found = detect.detect_monitors()
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, "Could not load '%s':\n%s" % (name, e))
            return
        if not L.carry_over(found, saved):
            QMessageBox.warning(self, APP_NAME, "Profile '%s' was made for a different monitor arrangement "
                                "(resolution or Windows position changed), so it was not loaded." % name)
            return
        found.name = name
        self.scales = getattr(found, "scales", {})
        self.layout_ = found
        self.dirty = False
        self.settings["last_profile"] = name
        paths.save_settings(self.settings)
        self._changed()
        self.message.emit("Loaded profile '%s'" % name)

    def delete_profile(self):
        name = self.profile_box.currentText()
        if name and QMessageBox.question(self, APP_NAME, "Delete the profile '%s'?" % name) == QMessageBox.Yes:
            L.delete_profile(name)
            if self.layout_.name == name:
                self.layout_.name = ""
                self.dirty = True
            self.refresh_profiles()
            self._changed()

    def open_data_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(paths.data_dir()))
