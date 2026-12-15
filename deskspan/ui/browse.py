"""Browse Wallhaven inside the app: search, thumbnails that fit the layout, pick one."""
from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QVBoxLayout, QWidget,
)

from ..core import cut, paths, wallhaven

FITS = [("Sharp on every monitor", cut.UPSCALE_WARN), ("Allow some softness (up to 2x)", 2.0), ("Any size", None)]
TILE = QSize(300, 200)


class _Signals(QObject):
    done = Signal(int, object, object)     # generation, tag, result
    failed = Signal(int, object, str)
    progress = Signal(int, int, int)       # generation, bytes done, bytes total


class Task(QRunnable):
    """Run fn() on a pool thread and report back on the UI thread."""

    def __init__(self, generation, tag, fn):
        super().__init__()
        self.generation, self.tag, self.fn = generation, tag, fn
        self.signals = _Signals()

    def run(self):
        try:
            result = self.fn()
        except wallhaven.WallhavenError as e:
            self.signals.failed.emit(self.generation, self.tag, str(e))
        except Exception as e:  # never let a worker thread die silently
            self.signals.failed.emit(self.generation, self.tag, "Unexpected problem: %s" % e)
        else:
            self.signals.done.emit(self.generation, self.tag, result)


def placeholder_icon():
    pm = QPixmap(TILE)
    pm.fill(QColor(38, 42, 50))
    return QIcon(pm)


class BrowseTab(QWidget):
    picked = Signal(object)   # a wallhaven.Wallpaper

    def __init__(self, get_layout, settings, parent=None):
        super().__init__(parent)
        self.get_layout = get_layout
        self.settings = settings
        self.client = wallhaven.Client(settings.get("wallhaven_api_key", ""))
        self.generation = 0
        self.page = None
        self.loading = False
        self.loaded_once = False
        self.items = {}
        self._tasks = set()
        self.search_pool = QThreadPool(self)
        self.search_pool.setMaxThreadCount(1)
        self.thumb_pool = QThreadPool(self)
        self.thumb_pool.setMaxThreadCount(4)
        self._placeholder = placeholder_icon()

        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search Wallhaven, e.g. night city")
        self.query.returnPressed.connect(self.search)
        row.addWidget(self.query, 1)
        b = QPushButton("Search")
        b.clicked.connect(self.search)
        row.addWidget(b)
        self.sort = QComboBox()
        for text, value in wallhaven.SORTS:
            self.sort.addItem(text, value)
        self.sort.currentIndexChanged.connect(self._sort_changed)
        row.addWidget(self.sort)
        self.range = QComboBox()
        for text, value in wallhaven.TOP_RANGES:
            self.range.addItem(text, value)
        self.range.setCurrentIndex(3)
        self.range.currentIndexChanged.connect(self.search)
        row.addWidget(self.range)
        v.addLayout(row)

        row = QHBoxLayout()
        for theme in wallhaven.THEMES:
            chip = QPushButton(theme)
            chip.setStyleSheet("padding: 3px 10px; border-radius: 10px;")
            chip.clicked.connect(lambda _checked=False, t=theme: self._chip(t))
            row.addWidget(chip)
        row.addStretch(1)
        v.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("Size:"))
        self.fit = QComboBox()
        for text, _limit in FITS:
            self.fit.addItem(text)
        self.fit.currentIndexChanged.connect(self.search)
        row.addWidget(self.fit)
        self.shape = QCheckBox("Match desk shape")
        self.shape.setChecked(True)
        self.shape.toggled.connect(self.search)
        row.addWidget(self.shape)
        row.addSpacing(16)
        self.cats = {}
        saved = settings.get("wallhaven_categories") or {"general": True}
        for c in wallhaven.CATEGORIES:
            box = QCheckBox(c.capitalize())
            box.setChecked(bool(saved.get(c)))
            box.toggled.connect(self._categories_changed)
            self.cats[c] = box
            row.addWidget(box)
        row.addStretch(1)
        self.key_btn = QPushButton()
        self.key_btn.clicked.connect(self.edit_api_key)
        row.addWidget(self.key_btn)
        v.addLayout(row)

        self.need = QLabel()
        self.need.setWordWrap(True)
        v.addWidget(self.need)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(TILE)
        self.list.setGridSize(QSize(TILE.width() + 16, TILE.height() + 46))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.itemClicked.connect(self._clicked)
        self.list.verticalScrollBar().valueChanged.connect(self._scrolled)
        v.addWidget(self.list, 1)

        row = QHBoxLayout()
        self.status = QLabel("Safe-for-work results only. Images come from wallhaven.cc; their terms and each image's licence apply.")
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        self.more = QPushButton("Load more")
        self.more.clicked.connect(self.load_more)
        self.more.setEnabled(False)
        row.addWidget(self.more)
        v.addLayout(row)
        self._sort_changed()
        self._key_label()

    # ---- settings
    def _key_label(self):
        self.key_btn.setText("API key: set" if self.client.api_key else "API key (optional)...")

    def edit_api_key(self):
        text, ok = QInputDialog.getText(
            self, "Wallhaven API key",
            "Optional. An API key from your Wallhaven account settings.\n"
            "It is stored only in this PC's DeskSpan settings. Leave empty to remove it.\n"
            "DeskSpan always asks for safe-for-work results only.",
            QLineEdit.Password, self.client.api_key)
        if not ok:
            return
        key = text.strip()
        if key:
            self.settings["wallhaven_api_key"] = key
        else:
            self.settings.pop("wallhaven_api_key", None)
        paths.save_settings(self.settings)
        self.client = wallhaven.Client(key)
        self._key_label()

    def categories(self):
        return {c: box.isChecked() for c, box in self.cats.items()}

    def _categories_changed(self):
        self.settings["wallhaven_categories"] = self.categories()
        paths.save_settings(self.settings)
        self.search()

    def _sort_changed(self):
        self.range.setVisible(self.sort.currentData() == "toplist")
        if self.loaded_once:
            self.search()

    def _chip(self, theme):
        self.query.setText(theme)
        self.search()

    # ---- what the layout needs
    def limit(self):
        return FITS[self.fit.currentIndex()][1]

    def requirements(self):
        """(atleast or None, ratios list) for the current layout and filter choices."""
        layout = self.get_layout()
        if not layout or not layout.monitors:
            return None, []
        atleast = wallhaven.min_source_size(layout, self.limit()) if self.limit() else None
        ratios = wallhaven.ratio_filter(layout) if self.shape.isChecked() else []
        return atleast, ratios

    def layout_changed(self):
        self._describe_need()

    def _describe_need(self):
        layout = self.get_layout()
        if not layout or not layout.monitors:
            self.need.setText("")
            return
        strict = wallhaven.min_source_size(layout, cut.UPSCALE_WARN)
        atleast, ratios = self.requirements()
        text = "To stay sharp on every monitor this desk needs an image of at least <b>%d x %d</b> (shape %.2f : 1). " % (
            strict[0], strict[1], wallhaven.canvas_ratio(layout))
        text += "Showing %s%s." % (
            ("images of %d x %d or more" % atleast) if atleast else "images of any size",
            (", shapes " + ", ".join(r.replace("x", ":") for r in ratios)) if ratios else ", any shape")
        self.need.setText(text)

    # ---- searching
    def first_show(self):
        if not self.loaded_once:
            self.search()

    def _run(self, pool, tag, fn, done, failed):
        task = Task(self.generation, tag, fn)
        self._tasks.add(task)

        def finish(handler):
            def inner(gen, tag_, payload):
                self._tasks.discard(task)
                if gen == self.generation:
                    handler(tag_, payload)
            return inner
        task.signals.done.connect(finish(done))
        task.signals.failed.connect(finish(failed))
        task.setAutoDelete(False)
        pool.start(task)

    def search(self, *_args):
        self.loaded_once = True
        self.generation += 1
        self.thumb_pool.clear()
        self.page = None
        self.items = {}
        self.list.clear()
        self._describe_need()
        self._load(1)

    def load_more(self):
        if self.page and self.page.has_more and not self.loading:
            self._load(self.page.current + 1)

    def _load(self, page_number):
        atleast, ratios = self.requirements()
        params = wallhaven.build_params(
            self.query.text(), self.sort.currentData(), self.range.currentData(), page_number, self.categories(),
            atleast, ratios, self.page.seed if self.page else None)
        self.loading = True
        self.more.setEnabled(False)
        self.status.setText("Searching Wallhaven...")
        client = self.client
        self._run(self.search_pool, page_number, lambda: client.search(params), self._results, self._search_failed)

    def _search_failed(self, _tag, message):
        self.loading = False
        self.more.setEnabled(bool(self.page and self.page.has_more))
        self.status.setText("<span style='color:#d9534f'>%s</span>" % message)

    def _results(self, _tag, page):
        self.loading = False
        self.page = page
        layout = self.get_layout()
        client = self.client
        for w in page.items:
            if w.id in self.items:
                continue
            soft = wallhaven.soft_monitors(layout, w.size) if layout else []
            text = w.resolution + ("\nsoft on %d monitor%s" % (len(soft), "" if len(soft) == 1 else "s") if soft else "")
            item = QListWidgetItem(self._placeholder, text)
            item.setData(Qt.UserRole, w)
            item.setSizeHint(QSize(TILE.width() + 12, TILE.height() + 42))
            if soft:
                item.setForeground(QColor("#f0ad4e"))
                labels = [m.label or m.key for m in layout.monitors if m.key in soft]
                item.setToolTip("%s\nWould be enlarged more than %.1fx on: %s\nClick to preview" % (
                    w.resolution, cut.UPSCALE_WARN, ", ".join(labels)))
            else:
                item.setToolTip("%s\nSharp on every monitor\nClick to preview" % w.resolution)
            self.list.addItem(item)
            self.items[w.id] = item
            self._run(self.thumb_pool, w.id, lambda w=w: client.thumbnail(w, "thumb"), self._thumb_ready, lambda *_a: None)
        self.more.setEnabled(page.has_more)
        if not self.items:
            self.status.setText("Nothing found. Try another search, or relax Size / Match desk shape.")
        else:
            self.status.setText("%d of %d images%s. Safe-for-work only. Images come from wallhaven.cc; "
                                "their terms and each image's licence apply." % (
                                    len(self.items), max(page.total, len(self.items)),
                                    "" if page.has_more else " (end of results)"))

    def _thumb_ready(self, wid, path):
        item = self.items.get(wid)
        pm = QPixmap(path)
        if item is not None and not pm.isNull():
            item.setIcon(QIcon(pm.scaled(TILE, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)))

    def _scrolled(self, value):
        bar = self.list.verticalScrollBar()
        if bar.maximum() > 0 and value >= bar.maximum() - 300:
            self.load_more()

    def _clicked(self, item):
        w = item.data(Qt.UserRole)
        if w is not None:
            self.picked.emit(w)

    def shutdown(self):
        self.generation += 1
        self.thumb_pool.clear()
        self.search_pool.clear()
        self.thumb_pool.waitForDone(3000)
        self.search_pool.waitForDone(3000)
