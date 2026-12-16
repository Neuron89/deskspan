"""Find images inside the app: one search across every source at once (Wallhaven, Wikimedia Commons,
NASA, museums, and Unsplash and Pexels once they have a key), or one source alone; thumbnails that fit
the layout, pick one."""
from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QPushButton,
    QVBoxLayout, QWidget,
)

from ..core import cut, paths, photos, wallhaven
from .common import FlowLayout

FITS = [("Sharp on every monitor", cut.UPSCALE_WARN), ("Allow some softness (up to 2x)", 2.0), ("Any size", None)]
TILE = QSize(300, 200)
CREDITS = {
    "wallhaven": "Safe-for-work results only. Images come from wallhaven.cc; their terms and each image's licence apply.",
    "unsplash": "Photos from Unsplash with its safe-search on, free to use under the Unsplash License. "
                "Each saved wallpaper links to the photo and its photographer.",
    "pexels": "Photos from Pexels, free to use under the Pexels License. Each saved wallpaper links to the photo.",
    "commons": "Files from Wikimedia Commons, each under its own free licence (most ask for credit). "
               "Each saved wallpaper links to the file's page, which names the author and licence.",
    "nasa": "Images from NASA's image library. NASA's media guidelines apply.",
    "artic": "Public-domain artworks from the Art Institute of Chicago (CC0), up to 3000 pixels wide.",
    "cleveland": "Open-access artworks from the Cleveland Museum of Art (CC0).",
    "picsum": "Photos from Lorem Picsum (taken from Unsplash, Unsplash License). There is no search: scroll the list.",
    "bing": "Bing's images of the day from the last two weeks, for use as wallpaper. Microsoft's terms apply.",
}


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
    picked = Signal(object)   # a wallhaven.Wallpaper (from any source)

    def __init__(self, get_layout, settings, parent=None):
        super().__init__(parent)
        self.get_layout = get_layout
        self.settings = settings
        self._clients = {}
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
        self.source = QComboBox()
        for key, name, needs_key, *_rest in photos.SOURCES:
            self.source.addItem(name + (" (free key)" if needs_key else ""), key)
        self.source.setCurrentIndex(max(0, self.source.findData(settings.get("find_from", photos.ALL))))
        self.source.setToolTip("Where to look for images. 'All sources' searches every site at once.")
        self.source.currentIndexChanged.connect(self._source_changed)
        row.addWidget(self.source)
        self.query = QLineEdit()
        self.query.returnPressed.connect(self.search)
        row.addWidget(self.query, 1)
        self.search_btn = QPushButton("Search")
        self.search_btn.clicked.connect(self.search)
        row.addWidget(self.search_btn)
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

        self.chips = QWidget()
        flow = FlowLayout(self.chips, spacing=4)
        for theme in wallhaven.THEMES:
            chip = QPushButton(theme)
            chip.setStyleSheet("padding: 3px 10px; border-radius: 10px;")
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda _checked=False, t=theme: self._chip(t))
            flow.addWidget(chip)
        v.addWidget(self.chips)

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
        self.key_btn.clicked.connect(self._key_clicked)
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
        self.status = QLabel(CREDITS["wallhaven"])
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        self.more = QPushButton("Load more")
        self.more.clicked.connect(self.load_more)
        self.more.setEnabled(False)
        row.addWidget(self.more)
        v.addLayout(row)
        self._show_controls()
        self._sort_changed()

    # ---- sources and keys
    def source_key(self):
        return self.source.currentData() or "wallhaven"

    def client_for(self, key=None):
        """The client of a source (the current one by default), with the API key saved for it."""
        key = key or self.source_key()
        if key not in self._clients:
            # "All sources" shares this tab's clients, so a key added here reaches it too
            extra = {"clients": self._clients} if key == photos.ALL else {}
            self._clients[key] = photos.make_client(key, self.settings, **extra)
        return self._clients[key]

    @property
    def client(self):
        return self.client_for()

    def _source_changed(self):
        self.settings["find_from"] = self.source_key()
        paths.save_settings(self.settings)
        self._show_controls()
        if self.loaded_once:
            self.search()

    def _show_controls(self):
        """Show only the controls the chosen source understands."""
        info = photos.source_info(self.source_key())
        wh = info["key"] == "wallhaven"
        for w in (self.query, self.search_btn, self.chips):
            w.setVisible(info["search"])
        everything = info["key"] == photos.ALL
        self.query.setPlaceholderText("Search every source at once, e.g. night city" if everything
                                      else "Search %s, e.g. night city" % info["name"])
        self.sort.setVisible(wh)
        self.range.setVisible(wh and self.sort.currentData() == "toplist")
        for box in self.cats.values():
            box.setVisible(wh)
        self.key_btn.setVisible(everything or bool(info["setting"]))
        self._key_label()

    def _key_label(self):
        info = photos.source_info(self.source_key())
        if info["key"] == photos.ALL:
            waiting = photos.waiting_for_key(self.settings)
            self.key_btn.setText("API keys..." if not waiting else "Add %s (free key)..." % " / ".join(waiting))
            self.key_btn.setToolTip("Unsplash and Pexels join the search once you add a free key for them.")
            return
        self.key_btn.setToolTip("")
        if not info["setting"]:
            return
        has = bool(self.client.api_key)
        self.key_btn.setText("API key: set" if has else ("API key..." if info["needs_key"] else "API key (optional)..."))

    def _key_clicked(self):
        if self.source_key() != photos.ALL:
            self.edit_api_key()
            return
        menu = QMenu(self)
        for key, name, needs_key, _search, setting, _url in photos.SOURCES:
            if setting:
                state = "set" if self.settings.get(setting) else ("needed, free" if needs_key else "optional")
                menu.addAction("%s key (%s)..." % (name, state), lambda k=key: self.edit_api_key(k))
        menu.exec(self.key_btn.mapToGlobal(self.key_btn.rect().bottomLeft()))

    def edit_api_key(self, key=None):
        info = photos.source_info(key or self.source_key())
        need = ("%s needs a free API key. Get one at\n%s" if info["needs_key"]
                else "Optional. An API key from your %s account (%s).") % (info["name"], info["key_url"])
        text, ok = QInputDialog.getText(
            self, "%s API key" % info["name"],
            need + "\nIt is stored only in this PC's DeskSpan settings and sent only to %s. "
            "Leave empty to remove it.\nDeskSpan always asks for safe-for-work results only." % info["name"],
            QLineEdit.Password, self.client_for(info["key"]).api_key)
        if not ok:
            return
        key = text.strip()
        if key:
            self.settings[info["setting"]] = key
        else:
            self.settings.pop(info["setting"], None)
        paths.save_settings(self.settings)
        self._clients.pop(info["key"], None)
        self._key_label()
        self.search()

    def categories(self):
        return {c: box.isChecked() for c, box in self.cats.items()}

    def _categories_changed(self):
        self.settings["wallhaven_categories"] = self.categories()
        paths.save_settings(self.settings)
        self.search()

    def _sort_changed(self):
        self.range.setVisible(self.source_key() == "wallhaven" and self.sort.currentData() == "toplist")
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
        self._empty_pages = 0
        self.list.clear()
        self._describe_need()
        self._load(1)

    def load_more(self):
        if self.page and self.page.has_more and not self.loading:
            self._load(self.page.current + 1)

    def _load(self, page_number):
        atleast, ratios = self.requirements()
        layout = self.get_layout()
        shape = wallhaven.canvas_ratio(layout) if layout and layout.monitors and self.shape.isChecked() else None
        opts = {"sorting": self.sort.currentData(), "top_range": self.range.currentData(),
                "categories": self.categories(), "atleast": atleast, "ratios": ratios, "shape": shape,
                "seed": self.page.seed if self.page else None}
        info = photos.source_info(self.source_key())
        query = self.query.text() if info["search"] else ""
        self.loading = True
        self.more.setEnabled(False)
        self.status.setText("Looking on %s..." % info["name"])
        client = self.client
        self._run(self.search_pool, page_number, lambda: client.find(query, page_number, opts), self._results,
                  self._search_failed)

    def _search_failed(self, _tag, message):
        self.loading = False
        self.more.setEnabled(bool(self.page and self.page.has_more))
        self.status.setText("<span style='color:#d9534f'>%s</span>" % message)

    def _results(self, _tag, page):
        self.loading = False
        self.page = page
        layout = self.get_layout()
        client = self.client
        everything = self.source_key() == photos.ALL
        credit = self._all_credit(client) if everything else CREDITS.get(self.source_key(), "")
        for w in page.items:
            if w.name in self.items:
                continue
            soft = wallhaven.soft_monitors(layout, w.size) if layout else []
            text = w.resolution + ("  ·  " + w.site if everything else "")
            text += "\nsoft on %d monitor%s" % (len(soft), "" if len(soft) == 1 else "s") if soft else ""
            item = QListWidgetItem(self._placeholder, text)
            item.setData(Qt.UserRole, w)
            item.setSizeHint(QSize(TILE.width() + 12, TILE.height() + 42))
            by = "\nFrom %s" % w.site + (("\nBy: %s" % w.author[:120]) if w.author else "")
            if soft:
                item.setForeground(QColor("#f0ad4e"))
                labels = [m.label or m.key for m in layout.monitors if m.key in soft]
                item.setToolTip("%s%s\nWould be enlarged more than %.1fx on: %s\nClick to use it" % (
                    w.resolution, by, cut.UPSCALE_WARN, ", ".join(labels)))
            else:
                item.setToolTip("%s%s\nSharp on every monitor\nClick to use it" % (w.resolution, by))
            self.list.addItem(item)
            self.items[w.name] = item
            self._run(self.thumb_pool, w.name, lambda w=w: client.thumbnail(w, "thumb"), self._thumb_ready, lambda *_a: None)
        self.more.setEnabled(page.has_more)
        self._empty_pages = 0 if self.items else self._empty_pages + 1
        if not self.items and page.has_more and self._empty_pages < 3:
            self.load_more()            # everything on this page was filtered out: try the next one
        elif not self.items:
            self.status.setText("Nothing found. Try another search, or relax Size / Match desk shape. %s" % (
                credit if everything and getattr(client, "problems", None) else ""))
        elif page.total > len(self.items):
            self.status.setText("%d of %d images%s. %s" % (len(self.items), page.total,
                                                           "" if page.has_more else " (end of results)", credit))
        else:
            self.status.setText("%d image%s%s. %s" % (len(self.items), "" if len(self.items) == 1 else "s",
                                                       "" if page.has_more else " (end of results)", credit))

    def _all_credit(self, client):
        """Status text for an all-sources search: where the images came from, and what is missing."""
        seen = []
        for i in range(self.list.count()):
            w = self.list.item(i).data(Qt.UserRole)
            if w is not None and w.site not in seen:
                seen.append(w.site)
        for w in self.page.items if self.page else []:
            if w.site not in seen:
                seen.append(w.site)
        text = "From %s. Each site's terms and each image's licence apply." % ", ".join(seen) if seen else ""
        quiet = [photos.source_name(k) for k in getattr(client, "problems", {})]
        if quiet:
            text += " No answer from %s just now." % ", ".join(quiet)
        waiting = photos.waiting_for_key(self.settings)
        if waiting:
            text += " Add a free key to include %s." % " and ".join(waiting)
        return text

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
