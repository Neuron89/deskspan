"""Rotation tab: automatic switching, time-of-day schedule, the Wallhaven feed, and app behaviour."""
import sys

from PySide6.QtCore import QTime, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSpinBox, QTableWidget, QTimeEdit, QVBoxLayout, QWidget,
)

from .. import APP_NAME
from ..core import cut, library, manager, paths, wallhaven

LIMITS = [("Sharp on every monitor", cut.UPSCALE_WARN), ("Allow some softness (up to 2x)", 2.0), ("Any size", None)]
LOGIN_TEXT = "Start DeskSpan when I sign in to Windows" if sys.platform == "win32" else "Start DeskSpan when I log in"
TRAY_TEXT = ("Keep running in the notification area when the window is closed" if sys.platform == "win32"
             else "Keep running in the menu bar when the window is closed")


class RotationTab(QWidget):
    settings_changed = Signal()

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self._loading = True
        rot = manager.rotation_settings(settings)
        v = QVBoxLayout(self)

        # ---- rotation
        box = QGroupBox("Change wallpaper automatically")
        f = QFormLayout(box)
        self.enabled = QCheckBox("On")
        self.enabled.setChecked(bool(rot["enabled"]))
        f.addRow(self.enabled)
        row = QHBoxLayout()
        self.every = QSpinBox()
        self.every.setRange(1, 999)
        self.unit = QComboBox()
        self.unit.addItems(["minutes", "hours", "days"])
        minutes = rot["minutes"]
        if minutes % 1440 == 0:
            self.every.setValue(minutes // 1440)
            self.unit.setCurrentIndex(2)
        elif minutes % 60 == 0:
            self.every.setValue(minutes // 60)
            self.unit.setCurrentIndex(1)
        else:
            self.every.setValue(minutes)
        row.addWidget(self.every)
        row.addWidget(self.unit)
        row.addStretch(1)
        f.addRow("Every", row)
        self.source = QComboBox()
        f.addRow("Choose from", self.source)
        self.order = QComboBox()
        self.order.addItem("Shuffle (every wallpaper once before any repeats)", "shuffle")
        self.order.addItem("In order", "sequence")
        self.order.setCurrentIndex(max(0, self.order.findData(rot["order"])))
        f.addRow("Order", self.order)
        self.on_start = QCheckBox("Also change when DeskSpan starts")
        self.on_start.setChecked(bool(rot["on_start"]))
        f.addRow(self.on_start)
        self.status = QLabel()
        self.status.setWordWrap(True)
        f.addRow(self.status)
        v.addWidget(box)

        # ---- schedule
        box = QGroupBox("Time of day (optional)")
        sv = QVBoxLayout(box)
        note = QLabel("Use different wallpapers at different times, for example tag sets 'day' and 'night'. "
                      "From each time, rotation picks from that rule's choice until the next rule.")
        note.setWordWrap(True)
        sv.addWidget(note)
        self.schedule = QTableWidget(0, 2)
        self.schedule.setHorizontalHeaderLabels(["From", "Choose from"])
        self.schedule.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.schedule.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.schedule.verticalHeader().setVisible(False)
        self.schedule.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.schedule.setMaximumHeight(150)
        sv.addWidget(self.schedule)
        row = QHBoxLayout()
        b = QPushButton("Add time")
        b.clicked.connect(lambda: self._add_rule("07:00" if self.schedule.rowCount() == 0 else "19:00", "all"))
        row.addWidget(b)
        b = QPushButton("Remove")
        b.clicked.connect(self._remove_rule)
        row.addWidget(b)
        row.addStretch(1)
        sv.addLayout(row)
        v.addWidget(box)

        # ---- wallhaven feed
        wh = rot["wallhaven"]
        self.wh_box = QGroupBox("New from Wallhaven")
        f = QFormLayout(self.wh_box)
        note = QLabel("When rotation chooses <b>New from Wallhaven</b>, DeskSpan fetches an image you have not had "
                      "yet, cuts it for your desk and adds it to the library with the tag 'auto'. "
                      "Safe-for-work results only.")
        note.setWordWrap(True)
        f.addRow(note)
        self.wh_query = QLineEdit(wh.get("query", ""))
        self.wh_query.setPlaceholderText("Search, e.g. mountains (empty = anything)")
        f.addRow("Search", self.wh_query)
        row = QHBoxLayout()
        self.wh_sort = QComboBox()
        for text, value in wallhaven.SORTS:
            self.wh_sort.addItem(text, value)
        self.wh_sort.setCurrentIndex(max(0, self.wh_sort.findData(wh.get("sorting", "toplist"))))
        row.addWidget(self.wh_sort)
        self.wh_range = QComboBox()
        for text, value in wallhaven.TOP_RANGES:
            self.wh_range.addItem(text, value)
        self.wh_range.setCurrentIndex(max(0, self.wh_range.findData(wh.get("top_range", "1M"))))
        row.addWidget(self.wh_range)
        row.addSpacing(12)
        self.wh_cats = {}
        for c in wallhaven.CATEGORIES:
            box_ = QCheckBox(c.capitalize())
            box_.setChecked(bool((wh.get("categories") or {}).get(c)))
            self.wh_cats[c] = box_
            row.addWidget(box_)
        row.addStretch(1)
        f.addRow("Sort", row)
        row = QHBoxLayout()
        self.wh_limit = QComboBox()
        for text, _l in LIMITS:
            self.wh_limit.addItem(text)
        limits = [l for _t, l in LIMITS]
        self.wh_limit.setCurrentIndex(limits.index(wh.get("limit")) if wh.get("limit") in limits else 0)
        row.addWidget(self.wh_limit)
        self.wh_shape = QCheckBox("Match desk shape")
        self.wh_shape.setChecked(bool(wh.get("match_shape", True)))
        row.addWidget(self.wh_shape)
        row.addStretch(1)
        f.addRow("Size", row)
        self.wh_keep = QSpinBox()
        self.wh_keep.setRange(1, 500)
        self.wh_keep.setValue(int(wh.get("keep", 20)))
        self.wh_keep.setSuffix(" wallpapers")
        self.wh_keep.setToolTip("Older automatic wallpapers are deleted; favourites are always kept")
        f.addRow("Keep the newest", self.wh_keep)
        v.addWidget(self.wh_box)

        # ---- app
        box = QGroupBox(APP_NAME)
        av = QVBoxLayout(box)
        self.login = QCheckBox(LOGIN_TEXT)
        self.login.setChecked(manager.startup_enabled())
        av.addWidget(self.login)
        self.tray = QCheckBox(TRAY_TEXT)
        self.tray.setChecked(bool(settings.get("close_to_tray", True)))
        self.tray.setToolTip("Rotation and the mouse fix only work while DeskSpan is running")
        av.addWidget(self.tray)
        v.addWidget(box)
        v.addStretch(1)

        self.refresh_sources()
        for r in rot["schedule"]:
            self._add_rule(r.get("at", "07:00"), r.get("source", "all"))
        for w in (self.enabled, self.on_start, self.wh_shape, self.tray, *self.wh_cats.values()):
            w.toggled.connect(self.save)
        for w in (self.every,):
            w.valueChanged.connect(self.save)
        for w in (self.wh_keep,):
            w.valueChanged.connect(self.save)
        for w in (self.unit, self.source, self.order, self.wh_sort, self.wh_range, self.wh_limit):
            w.currentIndexChanged.connect(self.save)
        self.wh_query.editingFinished.connect(self.save)
        self.login.toggled.connect(self._login_toggled)
        self._loading = False
        self._update_visibility()

    # ---- sources
    def _sources(self):
        return ["all", "favorites", "untagged"] + ["tag:" + t for t in library.all_tags()] + ["wallhaven"]

    def _fill_source_box(self, box, value):
        box.blockSignals(True)
        box.clear()
        sources = self._sources()
        if value and value not in sources:
            sources.insert(-1, value)          # a tag that no set uses any more: keep showing it
        for s in sources:
            box.addItem(library.source_label(s), s)
        box.setCurrentIndex(max(0, box.findData(value or "all")))
        box.blockSignals(False)

    def refresh_sources(self):
        rot = manager.rotation_settings(self.settings)
        self._fill_source_box(self.source, self.source.currentData() or rot["source"])
        for r in range(self.schedule.rowCount()):
            box = self.schedule.cellWidget(r, 1)
            self._fill_source_box(box, box.currentData())

    def _add_rule(self, at, source):
        r = self.schedule.rowCount()
        self.schedule.insertRow(r)
        t = QTimeEdit(QTime.fromString(at, "HH:mm"))
        t.setDisplayFormat("HH:mm")
        t.timeChanged.connect(self.save)
        self.schedule.setCellWidget(r, 0, t)
        box = QComboBox()
        self._fill_source_box(box, source)
        box.currentIndexChanged.connect(self.save)
        self.schedule.setCellWidget(r, 1, box)
        self.save()

    def _remove_rule(self):
        r = self.schedule.currentRow()
        if r < 0 and self.schedule.rowCount():
            r = self.schedule.rowCount() - 1
        if r >= 0:
            self.schedule.removeRow(r)
            self.save()

    # ---- saving
    def minutes(self):
        return self.every.value() * (1, 60, 1440)[self.unit.currentIndex()]

    def save(self, *_):
        if self._loading:
            return
        rules = []
        for r in range(self.schedule.rowCount()):
            rules.append({"at": self.schedule.cellWidget(r, 0).time().toString("HH:mm"),
                          "source": self.schedule.cellWidget(r, 1).currentData() or "all"})
        rot = {
            "enabled": self.enabled.isChecked(), "minutes": self.minutes(),
            "source": self.source.currentData() or "all", "order": self.order.currentData(),
            "on_start": self.on_start.isChecked(), "schedule": sorted(rules, key=lambda x: x["at"]),
            "wallhaven": {"query": self.wh_query.text().strip(), "sorting": self.wh_sort.currentData(),
                          "top_range": self.wh_range.currentData(),
                          "categories": {c: b.isChecked() for c, b in self.wh_cats.items()},
                          "limit": LIMITS[self.wh_limit.currentIndex()][1], "match_shape": self.wh_shape.isChecked(),
                          "keep": self.wh_keep.value()},
        }
        self.settings["rotation"] = rot
        self.settings["close_to_tray"] = self.tray.isChecked()
        self.settings.pop("rotation_minutes", None)
        paths.save_settings(self.settings)
        self._update_visibility()
        self.settings_changed.emit()

    def _update_visibility(self):
        uses = {self.source.currentData()} | {self.schedule.cellWidget(r, 1).currentData()
                                              for r in range(self.schedule.rowCount())}
        self.wh_box.setVisible("wallhaven" in uses)
        self.wh_range.setVisible(self.wh_sort.currentData() == "toplist")

    def _login_toggled(self, on):
        try:
            manager.set_startup(on)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, "Could not change the startup setting:\n%s" % e)
        self.login.blockSignals(True)
        self.login.setChecked(manager.startup_enabled())
        self.login.blockSignals(False)

    def set_status(self, text):
        self.status.setText(text)


