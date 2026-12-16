"""Library tab: browse, search, sort and organise wallpaper sets; apply, edit, import."""
import os

from PySide6.QtCore import QSize, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QProgressDialog, QPushButton, QVBoxLayout, QWidget,
)

from .. import APP_NAME
from ..core import library, manager, paths
from .common import app_icon, start_job

KIND_TEXT = {"span": "spanned", "each": "one per monitor", "same": "same on each", "color": "colour"}


class LibraryTab(QWidget):
    edit_requested = Signal(object)     # SetInfo
    changed = Signal()                  # something on the desktop or in the library changed
    message = Signal(str)

    def __init__(self, settings, get_layout, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.get_layout = get_layout
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self._icons = {}

        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search names, tags and sources")
        self.search.textChanged.connect(self.refresh)
        row.addWidget(self.search, 2)
        row.addWidget(QLabel("Show:"))
        self.filter = QComboBox()
        self.filter.currentIndexChanged.connect(self.refresh)
        row.addWidget(self.filter, 1)
        row.addWidget(QLabel("Sort:"))
        self.sort = QComboBox()
        for key, text in library.SORTS:
            self.sort.addItem(text, key)
        self.sort.setCurrentIndex(max(0, self.sort.findData(settings.get("library_sort", "newest"))))
        self.sort.currentIndexChanged.connect(self._sort_changed)
        row.addWidget(self.sort)
        v.addLayout(row)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(260, 150))
        self.list.setGridSize(QSize(280, 200))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.itemDoubleClicked.connect(lambda _i: self.apply_selected())
        self.list.itemSelectionChanged.connect(self._selection_changed)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        v.addWidget(self.list, 1)

        self.details = QLabel()
        self.details.setTextFormat(Qt.RichText)
        self.details.setOpenExternalLinks(True)
        self.details.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.details.setWordWrap(True)
        v.addWidget(self.details)

        row = QHBoxLayout()
        self.apply_btn = self._button(row, "Apply to desktop", self.apply_selected, bold=True)
        self.prev_btn = self._button(row, "Previous", self.previous)
        self.next_btn = self._button(row, "Next", self.next)
        row.addSpacing(12)
        self.fav_btn = self._button(row, "Favourite", self.toggle_favorite)
        self.tag_btn = self._button(row, "Tags...", self.edit_tags)
        self.rename_btn = self._button(row, "Rename...", self.rename)
        self.edit_btn = self._button(row, "Edit...", self.edit)
        self.delete_btn = self._button(row, "Delete", self.delete_selected)
        row.addStretch(1)
        self._button(row, "Import folder...", self.import_folder)
        self._button(row, "Open sets folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(paths.sets_dir())))
        v.addLayout(row)
        self._selection_changed()

    def _button(self, row, text, slot, bold=False):
        b = QPushButton(text)
        if bold:
            b.setStyleSheet("font-weight: bold; padding: 6px 16px;")
        b.clicked.connect(slot)
        row.addWidget(b)
        return b

    # ---- listing
    def _fill_filter(self, sets):
        current = self.filter.currentData() or "all"
        self.filter.blockSignals(True)
        self.filter.clear()
        for source in ["all", "favorites", "untagged"] + ["tag:" + t for t in library.all_tags(sets)]:
            self.filter.addItem(library.source_label(source), source)
        self.filter.setCurrentIndex(max(0, self.filter.findData(current)))
        self.filter.blockSignals(False)

    def _sort_changed(self):
        self.settings["library_sort"] = self.sort.currentData()
        paths.save_settings(self.settings)
        self.refresh()

    def _icon(self, info):
        try:
            stamp = os.path.getmtime(info.preview)
        except OSError:
            stamp = 0
        key = (info.preview, stamp)
        icon = self._icons.get(key)
        if icon is None:
            pm = QPixmap(info.preview)
            icon = QIcon(pm) if not pm.isNull() else app_icon()
            self._icons[key] = icon
        return icon

    def refresh(self, *_):
        selected = set(self.selected())
        sets = library.list_sets()
        self._fill_filter(sets)
        current = library.current_set()
        shown = library.sort_sets(library.filter_sets(sets, self.filter.currentData() or "all", self.search.text()),
                                  self.sort.currentData())
        self.list.blockSignals(True)
        self.list.clear()
        for info in shown:
            text = ("\u2605 " if info.favorite else "") + info.name + ("\n(on desktop)" if info.name == current else "")
            item = QListWidgetItem(self._icon(info), text)
            item.setData(Qt.UserRole, info.name)
            item.setToolTip("%s\n%s, %d monitor(s)%s%s\nDouble-click to apply" % (
                info.name, KIND_TEXT.get(info.kind, info.kind), len(info.monitors),
                ("\ntags: " + ", ".join(info.tags)) if info.tags else "",
                ("\n" + info.source_url) if info.source_url else ""))
            self.list.addItem(item)
            if info.name in selected:
                item.setSelected(True)
        self.list.blockSignals(False)
        total = len(sets)
        self.message.emit("%d wallpaper(s)%s" % (total, "" if len(shown) == total else ", %d shown" % len(shown)))
        self._selection_changed()

    def selected(self):
        return [i.data(Qt.UserRole) for i in self.list.selectedItems()]

    def _selection_changed(self):
        names = self.selected()
        one = len(names) == 1
        info = library.load_set(names[0]) if one else None
        self.apply_btn.setEnabled(one)
        self.rename_btn.setEnabled(one)
        self.edit_btn.setEnabled(bool(info and info.editable()))
        for b in (self.fav_btn, self.tag_btn, self.delete_btn):
            b.setEnabled(bool(names))
        if names:
            sets = [library.load_set(n) for n in names]
            self.fav_btn.setText("Unfavourite" if all(s and s.favorite for s in sets) else "Favourite")
        self.prev_btn.setEnabled(len(library.history()) > 1)
        if not names:
            self.details.setText("Select a wallpaper to see where it came from. Right-click for more.")
        elif info is None:
            self.details.setText("%d selected" % len(names))
        else:
            parts = ["<b>%s</b>" % info.name, KIND_TEXT.get(info.kind, info.kind)]
            if info.source_size:
                parts.append("source image %d x %d" % tuple(info.source_size))
            if info.source_url:
                parts.append("from <a href='%s'>%s</a>" % (info.source_url, info.source_url))
            elif info.source:
                parts.append("from %s" % info.source)
            if info.tags:
                parts.append("tags: " + ", ".join(info.tags))
            rects = manager.live_rects()
            if rects and not library.covers(info, rects):
                parts.append("<span style='color:#999'>made for other monitors; fitted to these when applied</span>")
            if not info.editable() and info.kind != "color":
                parts.append("<span style='color:#999'>source image no longer available, cannot be edited</span>")
            self.details.setText(" &nbsp;|&nbsp; ".join(parts))

    def _context_menu(self, pos):
        if not self.list.itemAt(pos):
            return
        names = self.selected()
        menu = QMenu(self)
        if len(names) == 1:
            menu.addAction("Apply to desktop", self.apply_selected)
            info = library.load_set(names[0])
            if info and info.editable():
                menu.addAction("Edit...", self.edit)
            menu.addAction("Rename...", self.rename)
            if info and info.source_url:
                menu.addAction("Open source page", lambda: QDesktopServices.openUrl(QUrl(info.source_url)))
            if info:
                menu.addAction("Show files", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(info.folder)))
        menu.addAction(self.fav_btn.text(), self.toggle_favorite)
        menu.addAction("Tags...", self.edit_tags)
        menu.addSeparator()
        menu.addAction("Delete", self.delete_selected)
        menu.exec(self.list.mapToGlobal(pos))

    # ---- actions
    def _done(self, text):
        self.refresh()
        self.message.emit(text)
        self.changed.emit()

    def apply_selected(self):
        names = self.selected()
        if len(names) != 1:
            return False
        QApplication.setOverrideCursor(Qt.WaitCursor)     # fitting a set to other monitors takes a moment
        try:
            report = library.apply_set(names[0], layout=self._layout())
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, "Could not apply '%s':\n%s" % (names[0], e))
            return False
        QApplication.restoreOverrideCursor()
        n = sum(1 for r in report if r.startswith("set "))
        if library.was_fitted(report):
            self._done("Applied '%s'. %s." % (names[0], library.FITTED_NOTE))
        else:
            self._done("Applied '%s' to %d monitor(s)" % (names[0], n))
        return True

    def _layout(self):
        """The layout of the monitors attached now, or None to detect it."""
        try:
            lay = self.get_layout()
        except Exception:
            return None
        return lay.copy() if lay is not None and lay.monitors else None

    def previous(self):
        try:
            name, _ = library.previous()
        except Exception as e:
            QMessageBox.information(self, APP_NAME, str(e).capitalize())
            return
        self._done("Back to '%s'" % name)

    def next(self):
        self.window().next_wallpaper()

    def toggle_favorite(self):
        names = self.selected()
        sets = [s for s in (library.load_set(n) for n in names) if s]
        value = not all(s.favorite for s in sets)
        for s in sets:
            library.update_set(s.name, favorite=value)
        self._done("%s %d wallpaper(s)" % ("Favourited" if value else "Unfavourited", len(sets)))

    def edit_tags(self):
        names = self.selected()
        sets = [s for s in (library.load_set(n) for n in names) if s]
        if not sets:
            return
        common = set(sets[0].tags).intersection(*[set(s.tags) for s in sets[1:]])
        known = ", ".join(library.all_tags())
        text, ok = QInputDialog.getText(
            self, "Tags", "Tags for %s, separated by commas.%s" % (
                "'%s'" % sets[0].name if len(sets) == 1 else "%d wallpapers (replaces the tags they share)" % len(sets),
                ("\nTags in use: " + known) if known else ""), text=", ".join(sorted(common)))
        if not ok:
            return
        new = {t.strip() for t in text.split(",") if t.strip()}
        for s in sets:
            library.update_set(s.name, tags=(set(s.tags) - common) | new)
        self._done("Tags updated")

    def rename(self):
        names = self.selected()
        if len(names) != 1:
            return
        text, ok = QInputDialog.getText(self, "Rename", "New name:", text=names[0])
        if ok and text.strip() and text.strip() != names[0]:
            try:
                new = library.rename_set(names[0], text.strip())
            except Exception as e:
                QMessageBox.warning(self, APP_NAME, "Could not rename:\n%s" % e)
                return
            self._done("Renamed to '%s'" % new)

    def edit(self):
        names = self.selected()
        info = library.load_set(names[0]) if len(names) == 1 else None
        if info and info.editable():
            self.edit_requested.emit(info)

    def delete_selected(self):
        names = self.selected()
        if not names:
            return
        what = "'%s'" % names[0] if len(names) == 1 else "%d wallpapers" % len(names)
        if QMessageBox.question(self, APP_NAME, "Delete %s and their files?" % what) == QMessageBox.Yes:
            for n in names:
                library.delete_set(n)
            self._done("Deleted %s" % what)

    def import_folder(self):
        layout = self.get_layout()
        if not layout or not layout.monitors:
            return
        folder = QFileDialog.getExistingDirectory(self, "Import every image in a folder", self.settings.get("image_dir", ""))
        if not folder:
            return
        files = manager.image_files(folder)
        if not files:
            QMessageBox.information(self, APP_NAME, "No images in that folder.")
            return
        choice, ok = QInputDialog.getItem(
            self, "Import %d images" % len(files), "How should each image be used?",
            ["Span it across all monitors (cut to the physical desk)", "Show the whole image on each monitor"], 0, False)
        if not ok:
            return
        kind = "span" if choice.startswith("Span") else "same"
        tag, ok = QInputDialog.getText(self, "Import", "Tag for the imported wallpapers (optional):",
                                       text=os.path.basename(folder))
        if not ok:
            return
        tags = [tag.strip()] if tag.strip() else []
        dlg = QProgressDialog("Importing %d images..." % len(files), "Stop", 0, len(files), self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        stop = []
        dlg.canceled.connect(lambda: stop.append(True))
        lay = layout.copy()

        def work(progress):
            return manager.import_images(files, lay, kind, "fill", tags, progress, cancelled=lambda: bool(stop))

        def done(result):
            dlg.close()
            created, errors = result
            text = "Imported %d wallpaper(s)." % len(created)
            if errors:
                text += "\n\nSkipped %d:\n%s" % (len(errors), "\n".join("%s: %s" % (os.path.basename(f), e)
                                                                       for f, e in errors[:10]))
                QMessageBox.information(self, APP_NAME, text)
            self._done(text.splitlines()[0])

        def failed(message):
            dlg.close()
            QMessageBox.warning(self, APP_NAME, "Import failed:\n%s" % message)
            self.refresh()
        start_job(self.pool, work, done, failed, lambda a, b: dlg.setValue(a))


