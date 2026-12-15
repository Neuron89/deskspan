"""Main window: monitors and calibration, image crop and cut, library and rotation."""
import os
import sys
import time

from PySide6.QtCore import QSize, Qt, QThreadPool, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QSlider, QSpinBox,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__
from ..core import cut, detect, layout as L, library, paths, rotation, wallhaven, wallpaper
from .browse import BrowseTab, Task
from .calibrate import CalibrationSession, LayoutMap
from .crop_view import CropView

IMAGE_FILTER = "Images (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff);;All files (*)"
PREVIEW_MAX = 2400
SOURCE_TEXT = {"edid": "monitor (EDID)", "user": "you", "default": "guess - please check", "diagonal": "you"}


def app_icon():
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(Qt.NoPen)
    for rect, col in (((4, 34, 36, 22), "#3a7bd5"), ((10, 8, 28, 22), "#5fb0e8"), ((44, 14, 16, 42), "#ffaa3c")):
        p.setBrush(QColor(col))
        p.drawRoundedRect(*rect, 3, 3)
    p.end()
    return QIcon(pm)


def pil_to_pixmap(im):
    data = im.tobytes("raw", "RGB")
    return QPixmap.fromImage(QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888).copy())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("%s %s" % (APP_NAME, __version__))
        self.setWindowIcon(app_icon())
        self.resize(1080, 760)
        self.settings = paths.load_settings()
        self.layout_ = L.Layout()
        self.scales = {}
        self.dirty = False
        self.session = None
        self.image = None
        self.image_path = ""
        self.source = None            # wallhaven.Wallpaper the current image came from, if any
        self._pick = 0                # counts picks so a slow download cannot replace a newer choice
        self._pick_tasks = set()
        self.download_pool = QThreadPool(self)
        self.download_pool.setMaxThreadCount(2)
        self._filling = False

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.tabs.addTab(self._build_monitors_tab(), "1  Monitors and calibration")
        self.browse = BrowseTab(lambda: self.layout_, self.settings)
        self.browse.picked.connect(self.pick_wallhaven)
        self.tabs.addTab(self.browse, "2  Find on Wallhaven")
        self.image_tab = self._build_image_tab()
        self.tabs.addTab(self.image_tab, "3  Crop and cut")
        self.library_tab = self._build_library_tab()
        self.tabs.addTab(self.library_tab, "4  Library")
        self.tabs.currentChanged.connect(self._tab_changed)
        self.statusBar().showMessage("Ready")

        self.detect(initial=True)
        self.refresh_library()
        self.refresh_rotation()

    # ================================================================ monitors tab
    def _build_monitors_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        intro = QLabel(
            "DeskSpan treats your desk as one flat surface measured in inches. Check each monitor's size below "
            "(fix the diagonal if it is wrong or was guessed), then press <b>Calibrate on screens</b> and nudge "
            "the monitors until the lines and circles meet across the bezels. Save the result as a profile.")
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
        return w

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
        self._layout_changed()
        self.refresh_profiles()
        if loaded:
            self.statusBar().showMessage("Loaded profile '%s' for these monitors" % loaded)
        else:
            self.statusBar().showMessage("Detected %d monitor(s); layout seeded from the Windows arrangement"
                                         % len(found.monitors))

    def reseed(self):
        L.seed_from_windows(self.layout_)
        self.dirty = True
        self._layout_changed()

    def _layout_changed(self):
        self.layout_.normalise()
        self._fill_table()
        self.map.set_layout(self.layout_)
        self.crop_view.set_layout(self.layout_)
        self.browse.layout_changed()
        name = self.layout_.name
        guessed = [m.label for m in self.layout_.monitors if m.ppi_source == "default"]
        text = ("Profile: <b>%s</b>%s" % (name, " (changed, not saved)" if self.dirty else "")) if name \
            else "Layout not saved yet. Calibrate, then <b>Save as...</b> so you only do this once."
        if guessed:
            text += "<br><span style='color:#d9534f'>No size information for: %s. Enter the diagonal.</span>" % ", ".join(guessed)
        self.profile_status.setText(text)

    def _refresh_table_values(self):
        """Update the numbers in place (same monitors as before): keeps focus and cell widgets."""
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
        self._layout_changed()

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
        self.crop_view.set_layout(self.layout_)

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
            self._layout_changed()
            self.statusBar().showMessage("Calibration kept. Save it as a profile to reuse it.")
        self.raise_()
        self.activateWindow()

    # ---- profiles
    def refresh_profiles(self):
        self.profile_box.clear()
        self.profile_box.addItems(L.list_profiles())
        if self.layout_.name:
            self.profile_box.setCurrentText(self.layout_.name)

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
        self._layout_changed()
        self.statusBar().showMessage("Saved profile '%s'" % name)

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
        self._layout_changed()
        self.statusBar().showMessage("Loaded profile '%s'" % name)

    def delete_profile(self):
        name = self.profile_box.currentText()
        if name and QMessageBox.question(self, APP_NAME, "Delete the profile '%s'?" % name) == QMessageBox.Yes:
            L.delete_profile(name)
            if self.layout_.name == name:
                self.layout_.name = ""
                self.dirty = True
            self.refresh_profiles()
            self._layout_changed()

    def open_data_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(paths.data_dir()))

    # ================================================================ image tab
    def _build_image_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        b = QPushButton("Open your own image...")
        b.clicked.connect(self.choose_image)
        row.addWidget(b)
        self.image_label = QLabel("No image chosen. Pick one on the Wallhaven tab or open your own. "
                                  "Bigger is better: the picture has to cover the whole desk.")
        self.image_label.setTextFormat(Qt.RichText)
        self.image_label.setOpenExternalLinks(True)
        row.addWidget(self.image_label, 1)
        v.addLayout(row)

        self.crop_view = CropView()
        self.crop_view.changed.connect(self._crop_changed)
        self.crop_view.file_dropped.connect(self.load_image)
        v.addWidget(self.crop_view, 1)

        row = QHBoxLayout()
        row.addWidget(QLabel("Zoom"))
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(100, int(cut.MAX_ZOOM * 100))
        self.zoom_slider.valueChanged.connect(lambda val: None if self._filling else self.crop_view.zoom_to(val / 100.0))
        row.addWidget(self.zoom_slider, 1)
        b = QPushButton("Reset crop")
        b.clicked.connect(lambda: self.crop_view.set_crop(cut.Crop()))
        row.addWidget(b)
        v.addLayout(row)

        self.warn_label = QLabel("Drag the picture to move it, use the mouse wheel or slider to zoom.")
        self.warn_label.setWordWrap(True)
        v.addWidget(self.warn_label)

        row = QHBoxLayout()
        row.addWidget(QLabel("Set name:"))
        self.set_name = QLineEdit()
        row.addWidget(self.set_name, 1)
        self.cut_btn = QPushButton("Add to library")
        self.cut_btn.clicked.connect(lambda: self.cut(apply=False))
        row.addWidget(self.cut_btn)
        self.cut_apply_btn = QPushButton("Apply now")
        self.cut_apply_btn.setStyleSheet("font-weight: bold;")
        self.cut_apply_btn.clicked.connect(lambda: self.cut(apply=True))
        row.addWidget(self.cut_apply_btn)
        v.addLayout(row)
        self._crop_changed()
        return w

    def choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a large image", self.settings.get("image_dir", ""), IMAGE_FILTER)
        if path:
            self.load_image(path)

    def load_image(self, path, source=None, keep_crop=False):
        if source is None:
            self._pick += 1           # a local image replaces any download still on its way
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            image = cut.open_image(path)
            preview = image.copy()
            preview.thumbnail((PREVIEW_MAX, PREVIEW_MAX))
            pixmap = pil_to_pixmap(preview)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, "Could not open this image:\n%s" % e)
            return False
        QApplication.restoreOverrideCursor()
        self.image, self.image_path, self.source = image, path, source
        if source is None:
            self.settings["image_dir"] = os.path.dirname(path)
            paths.save_settings(self.settings)
            self.image_label.setText("%s   (%d x %d)" % (os.path.basename(path), image.width, image.height))
        else:
            self.image_label.setText("Wallhaven <a href='%s'>%s</a>   (%d x %d)" % (
                source.page_url, source.id, image.width, image.height))
        self.set_name.setText(os.path.splitext(os.path.basename(path))[0])
        if keep_crop:
            self.crop_view.replace_image(pixmap, image.size)
        else:
            self.crop_view.set_image(pixmap, image.size)
        self.tabs.setCurrentWidget(self.image_tab)
        return True

    # ---- picking from Wallhaven
    def _start(self, tag, fn, done, failed, progress=None):
        task = Task(self._pick, tag, fn)
        task.setAutoDelete(False)
        if progress:                      # fn then takes a callback(done, total); throttle it
            last = [0.0]

            def report(done, total):
                now = time.monotonic()
                if now - last[0] > 0.15 or done == total:
                    last[0] = now
                    task.signals.progress.emit(task.generation, done, total)
            task.fn = lambda: fn(report)
        self._pick_tasks.add(task)

        def wrap(handler):
            def inner(gen, _tag, payload):
                self._pick_tasks.discard(task)
                if gen == self._pick:
                    handler(payload)
            return inner
        task.signals.done.connect(wrap(done))
        task.signals.failed.connect(wrap(failed))
        if progress:
            task.signals.progress.connect(lambda gen, a, b: progress(a, b) if gen == self._pick else None)
        self.download_pool.start(task)
        return task

    def pick_wallhaven(self, w):
        """Show the chosen image in the crop preview at once and fetch the full file behind it."""
        self._pick += 1
        self.image, self.image_path, self.source = None, "", w
        client = self.browse.client
        self.set_name.setText("wallhaven-%s" % w.id)
        self.image_label.setText("Wallhaven <a href='%s'>%s</a>   (%s)   getting preview..." % (w.page_url, w.id, w.resolution))
        self.tabs.setCurrentWidget(self.image_tab)
        self.crop_view.clear_image()

        def preview_ready(path):
            if self.image is None:      # the full image has not arrived first
                pm = QPixmap(path)
                if not pm.isNull():
                    self.crop_view.set_image(pm, w.size)

        def progress(done, total):
            pct = (" %d%%" % (100 * done // total)) if total else " %.1f MB" % (done / 1e6)
            self.image_label.setText("Wallhaven <a href='%s'>%s</a>   (%s)   downloading full size...%s" % (
                w.page_url, w.id, w.resolution, pct))

        def failed(message):
            self.image_label.setText("<span style='color:#d9534f'>%s</span>" % message)

        def downloaded(path):
            keep = self.crop_view.ready()
            if not self.load_image(path, source=w, keep_crop=keep):
                self.image_label.setText("<span style='color:#d9534f'>The downloaded file could not be opened.</span>")

        self._start("preview", lambda: client.thumbnail(w, "preview"), preview_ready, lambda _m: None)
        self._start("full", lambda report: client.download(w, report), downloaded, failed, progress)

    def _crop_changed(self):
        ready = self.crop_view.ready()
        self.cut_btn.setEnabled(ready and self.image is not None)      # needs the full-size image
        self.cut_apply_btn.setEnabled(ready and self.image is not None)
        self._filling = True
        self.zoom_slider.setValue(int(round(self.crop_view.crop.zoom * 100)))
        self._filling = False
        if not ready:
            return
        pieces = self.crop_view.pieces()
        labels = {m.key: (m.label or m.key) for m in self.layout_.monitors}
        warned = cut.upscale_warnings(pieces)
        if warned:
            self.warn_label.setText(
                "<span style='color:#d9534f'><b>Will look soft:</b> %s. The image is being enlarged more than %.1fx "
                "there. Zoom out or use a larger image.</span>" % (
                    ", ".join("%s (%.2fx)" % (labels[p.key], p.upscale) for p in warned), cut.UPSCALE_WARN))
        else:
            self.warn_label.setText("Sharp on every monitor (%s). Drag to move, wheel or slider to zoom." % ", ".join(
                "%s %.2fx" % (labels[p.key], p.upscale) for p in pieces))

    def cut(self, apply):
        if not self.crop_view.ready() or self.image is None:
            return None
        name = self.set_name.text().strip() or "set"
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.statusBar().showMessage("Cutting...")
        QApplication.processEvents()
        try:
            tiles = cut.cut_image(self.image, self.layout_, self.crop_view.crop)
            info = library.create_set(name, tiles, self.layout_, self.crop_view.crop, self.image_path,
                                      source_url=self.source.page_url if self.source else "",
                                      source_size=self.image.size)
            report = library.apply_set(info.name) if apply else []
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, "Cutting failed:\n%s" % e)
            self.refresh_library()
            return None
        QApplication.restoreOverrideCursor()
        self.refresh_library()
        self.statusBar().showMessage("Saved set '%s'%s" % (info.name, " and applied it to %d monitor(s)" % sum(
            1 for line in report if line.startswith("set ")) if apply else ""))
        return info

    # ================================================================ library tab
    def _build_library_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.set_list = QListWidget()
        self.set_list.setViewMode(QListWidget.IconMode)
        self.set_list.setIconSize(QSize(300, 170))
        self.set_list.setGridSize(QSize(320, 210))
        self.set_list.setResizeMode(QListWidget.Adjust)
        self.set_list.setMovement(QListWidget.Static)
        self.set_list.setWordWrap(True)
        self.set_list.itemDoubleClicked.connect(lambda _item: self.apply_selected())
        self.set_list.itemSelectionChanged.connect(self._set_selection_changed)
        v.addWidget(self.set_list, 1)
        self.set_details = QLabel()
        self.set_details.setTextFormat(Qt.RichText)
        self.set_details.setOpenExternalLinks(True)
        self.set_details.setTextInteractionFlags(Qt.TextBrowserInteraction)
        v.addWidget(self.set_details)

        row = QHBoxLayout()
        self.apply_btn = QPushButton("Apply to desktop")
        self.apply_btn.setStyleSheet("font-weight: bold; padding: 6px 16px;")
        self.apply_btn.clicked.connect(self.apply_selected)
        row.addWidget(self.apply_btn)
        b = QPushButton("Next set now")
        b.clicked.connect(self.rotate_now)
        row.addWidget(b)
        self.delete_btn = QPushButton("Delete set")
        self.delete_btn.clicked.connect(self.delete_selected)
        row.addWidget(self.delete_btn)
        b = QPushButton("Open sets folder")
        b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(paths.sets_dir())))
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("Rotation: switch every"))
        self.rot_minutes = QSpinBox()
        self.rot_minutes.setRange(1, 1440)
        self.rot_minutes.setValue(int(self.settings.get("rotation_minutes", 30)))
        self.rot_minutes.setSuffix(" min")
        row.addWidget(self.rot_minutes)
        self.rot_on = QPushButton("Turn on")
        self.rot_on.clicked.connect(self.rotation_on)
        row.addWidget(self.rot_on)
        self.rot_off = QPushButton("Turn off")
        self.rot_off.clicked.connect(self.rotation_off)
        row.addWidget(self.rot_off)
        self.rot_status = QLabel()
        row.addWidget(self.rot_status, 1)
        v.addLayout(row)
        self._set_selection_changed()
        return w

    def _tab_changed(self, _index):
        current = self.tabs.currentWidget()
        if current is self.library_tab:
            self.refresh_library()
            self.refresh_rotation()
        elif current is self.browse:
            self.browse.first_show()

    def refresh_library(self):
        selected = self.selected_set()
        current = library.current_set()
        self.set_list.clear()
        for info in library.list_sets():
            pm = QPixmap(info.preview)
            icon = QIcon(pm) if not pm.isNull() else app_icon()
            text = info.name + ("\n(on desktop)" if info.name == current else "")
            item = QListWidgetItem(icon, text)
            item.setData(Qt.UserRole, info.name)
            item.setToolTip("%s\n%d monitor(s)%s%s%s\nDouble-click to apply" % (
                info.name, len(info.monitors), ("\nfrom " + info.source) if info.source else "",
                ("\nsource image %d x %d" % tuple(info.source_size)) if info.source_size else "",
                ("\n" + info.source_url) if info.source_url else ""))
            self.set_list.addItem(item)
            if info.name == selected:
                self.set_list.setCurrentItem(item)
        self._set_selection_changed()

    def selected_set(self):
        item = self.set_list.currentItem() if hasattr(self, "set_list") else None
        return item.data(Qt.UserRole) if item else ""

    def _set_selection_changed(self):
        name = self.selected_set()
        has = bool(name)
        self.apply_btn.setEnabled(has)
        self.delete_btn.setEnabled(has)
        info = library.load_set(name) if has else None
        if info is None:
            self.set_details.setText("Select a set to see where its image came from.")
            return
        parts = ["<b>%s</b>" % info.name]
        if info.source_size:
            parts.append("source image %d x %d" % tuple(info.source_size))
        if info.source_url:
            parts.append("from <a href='%s'>%s</a>" % (info.source_url, info.source_url))
        elif info.source:
            parts.append("from your file %s" % info.source)
        self.set_details.setText(" &nbsp;|&nbsp; ".join(parts))

    def apply_selected(self):
        name = self.selected_set()
        if not name:
            return False
        try:
            report = library.apply_set(name)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, "Could not apply '%s':\n%s" % (name, e))
            return False
        self.refresh_library()
        self.statusBar().showMessage("Applied '%s' to %d monitor(s)" % (name, sum(1 for r in report if r.startswith("set "))))
        return True

    def rotate_now(self):
        try:
            name, _ = library.rotate()
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, "Could not switch:\n%s" % e)
            return
        self.refresh_library()
        self.statusBar().showMessage("Applied '%s'" % name)

    def delete_selected(self):
        name = self.selected_set()
        if name and QMessageBox.question(self, APP_NAME, "Delete the set '%s' and its files?" % name) == QMessageBox.Yes:
            library.delete_set(name)
            self.refresh_library()

    def refresh_rotation(self):
        minutes = rotation.interval_minutes()
        if minutes is None:
            self.rot_status.setText("Off")
        else:
            self.rot_status.setText("<b>On</b>, every %d min (Windows scheduled task '%s')" % (minutes, rotation.TASK_NAME))
            if minutes:
                self.rot_minutes.setValue(minutes)
        self.rot_off.setEnabled(minutes is not None)

    def rotation_on(self):
        if not library.list_sets():
            QMessageBox.information(self, APP_NAME, "The library is empty. Cut at least one image first.")
            return
        minutes = self.rot_minutes.value()
        try:
            rotation.enable(minutes)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, "Could not create the scheduled task:\n%s" % e)
            return
        self.settings["rotation_minutes"] = minutes
        paths.save_settings(self.settings)
        self.refresh_rotation()

    def rotation_off(self):
        rotation.disable()
        self.refresh_rotation()

    def closeEvent(self, e):
        if self.session:
            self.session.cancel()
        self._pick += 1
        self.browse.shutdown()
        self.download_pool.waitForDone(3000)
        wallhaven.prune_thumbnails()
        super().closeEvent(e)


def run(argv=None):
    app = QApplication.instance() or QApplication([sys.argv[0]] + list(argv or []))
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    return app.exec()
