"""Create tab: make a wallpaper set of any kind, adjust it, and save or apply it.

Kinds: span one image across the physical desk, a different image per monitor, the
same image on each monitor, or generated colours and patterns. Adjustments
(brightness, contrast, colour, blur, vignette, grain, tint, mirror) apply to all of them. A set from the library can be opened here
again and saved over itself.
"""
import os
import time

from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QSlider, QSpinBox, QStackedWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import APP_NAME
from ..core import compose, cut, library, paths
from .browse import Task
from .common import ColorButton, PreviewLabel, pil_to_pixmap
from .crop_view import CropView

IMAGE_FILTER = "Images (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff);;All files (*)"
PREVIEW_MAX = 2400
THUMB_MAX = 1600
PREVIEW_PX_PER_IN = 24


class CreateTab(QWidget):
    saved = Signal(str, bool)        # set name, applied
    message = Signal(str)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.layout_ = None
        self.editing = ""            # name of the library set being edited, if any
        # span state
        self.image = None
        self.image_path = ""
        self.source = None           # wallhaven.Wallpaper the span image came from
        self.preview_base = None     # small PIL copy of the span image for live adjustments
        # same / each state
        self.same_path, self.same_url = "", ""
        self.slots, self.slot_urls = {}, {}
        self._thumbs = {}
        self._pick = 0
        self._tasks = set()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self._filling = False
        self._render_timer = QTimer(self, singleShot=True, interval=140, timeout=self._render)

        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Make:"))
        self.kind = QComboBox()
        for key, text in compose.KINDS:
            self.kind.addItem(text, key)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        top.addWidget(self.kind)
        self.edit_label = QLabel()
        top.addWidget(self.edit_label, 1)
        self.cancel_edit_btn = QPushButton("Stop editing")
        self.cancel_edit_btn.clicked.connect(lambda: self.set_editing(""))
        top.addWidget(self.cancel_edit_btn)
        v.addLayout(top)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._span_page())
        self.pages.addWidget(self._each_page())
        self.pages.addWidget(self._same_page())
        self.pages.addWidget(self._color_page())
        v.addWidget(self.pages, 1)

        v.addWidget(self._adjust_box())

        row = QHBoxLayout()
        row.addWidget(QLabel("Name:"))
        self.set_name = QLineEdit()
        row.addWidget(self.set_name, 2)
        row.addWidget(QLabel("Tags:"))
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("comma separated, e.g. night, space")
        row.addWidget(self.tags, 2)
        self.save_btn = QPushButton("Add to library")
        self.save_btn.clicked.connect(lambda: self.save(apply=False))
        row.addWidget(self.save_btn)
        self.apply_btn = QPushButton("Apply now")
        self.apply_btn.setStyleSheet("font-weight: bold; padding: 6px 16px;")
        self.apply_btn.clicked.connect(lambda: self.save(apply=True))
        row.addWidget(self.apply_btn)
        v.addLayout(row)
        self.set_editing("")
        self._style_changed()
        self._kind_changed()

    # ================================================================ pages
    def _span_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        b = QPushButton("Open image...")
        b.clicked.connect(self.choose_span_image)
        row.addWidget(b)
        self.image_label = QLabel("No image yet. Pick one on the Find images tab, open your own, or drop a file here. "
                                  "Bigger is better: the picture has to cover the whole desk.")
        self.image_label.setTextFormat(Qt.RichText)
        self.image_label.setOpenExternalLinks(True)
        self.image_label.setWordWrap(True)
        row.addWidget(self.image_label, 1)
        v.addLayout(row)
        self.crop_view = CropView()
        self.crop_view.changed.connect(self._crop_changed)
        self.crop_view.file_dropped.connect(lambda p: self.load_span_image(p))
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
        return w

    def _each_page(self):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        left.addWidget(QLabel("Choose an image for each monitor. Select a row, then <b>Choose image</b> "
                              "(or click a result on the Find images tab to use it for the selected monitor)."))
        self.each_table = QTableWidget(0, 4)
        self.each_table.setHorizontalHeaderLabels(["Monitor", "Image", "Fit", "Border"])
        self.each_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.each_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.each_table.verticalHeader().setVisible(False)
        self.each_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.each_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.each_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.each_table.cellDoubleClicked.connect(lambda r, _c: self.choose_slot_image(r))
        left.addWidget(self.each_table, 1)
        row = QHBoxLayout()
        b = QPushButton("Choose image...")
        b.clicked.connect(lambda: self.choose_slot_image(self.each_table.currentRow()))
        row.addWidget(b)
        b = QPushButton("Same image on all")
        b.setToolTip("Use the selected monitor's image on every monitor")
        b.clicked.connect(self._slot_to_all)
        row.addWidget(b)
        b = QPushButton("Clear")
        b.clicked.connect(self._clear_slot)
        row.addWidget(b)
        row.addStretch(1)
        left.addLayout(row)
        self.each_info = QLabel()
        self.each_info.setWordWrap(True)
        left.addWidget(self.each_info)
        h.addLayout(left, 3)
        self.each_preview = PreviewLabel("The desk preview appears here.")
        h.addWidget(self.each_preview, 4)
        return w

    def _same_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        b = QPushButton("Open image...")
        b.clicked.connect(self.choose_same_image)
        row.addWidget(b)
        self.same_label = QLabel("No image yet. Each monitor gets the whole image, fitted to its own shape.")
        self.same_label.setTextFormat(Qt.RichText)
        self.same_label.setOpenExternalLinks(True)
        row.addWidget(self.same_label, 1)
        row.addWidget(QLabel("Fit:"))
        self.same_fit = QComboBox()
        for key, text in compose.FITS:
            self.same_fit.addItem(text, key)
        self.same_fit.currentIndexChanged.connect(self._schedule_render)
        row.addWidget(self.same_fit)
        row.addWidget(QLabel("Border:"))
        self.same_bg = ColorButton("#000000")
        self.same_bg.color_changed.connect(self._schedule_render)
        row.addWidget(self.same_bg)
        v.addLayout(row)
        self.same_preview = PreviewLabel("The desk preview appears here.")
        v.addWidget(self.same_preview, 1)
        self.same_info = QLabel()
        v.addWidget(self.same_info)
        return w

    def _color_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Style:"))
        self.style = QComboBox()
        for key, text in compose.STYLES:
            self.style.addItem(text, key)
        self.style.setCurrentIndex(1)
        self.style.currentIndexChanged.connect(self._style_changed)
        row.addWidget(self.style)
        row.addSpacing(10)
        row.addWidget(QLabel("Colours:"))
        self.colors = [ColorButton(c) for c in ("#0f2027", "#203a43", "#2c5364")]
        for cb in self.colors:
            cb.color_changed.connect(self._schedule_render)
            row.addWidget(cb)
        self.three = QCheckBox("3 colours")
        self.three.setChecked(True)
        self.three.toggled.connect(self._style_changed)
        row.addWidget(self.three)
        b = QPushButton("Reverse")
        b.clicked.connect(self._reverse_colors)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        row = QHBoxLayout()
        self.angle_label = QLabel("Angle:")
        row.addWidget(self.angle_label)
        self.angle = QSpinBox()
        self.angle.setRange(0, 359)
        self.angle.setValue(90)
        self.angle.setSuffix("\u00b0")
        self.angle.setWrapping(True)
        self.angle.setToolTip("0 = left to right, 90 = top to bottom")
        self.angle.valueChanged.connect(self._schedule_render)
        row.addWidget(self.angle)
        self.shuffle_btn = QPushButton("Shuffle")
        self.shuffle_btn.setToolTip("A new random arrangement")
        self.shuffle_btn.clicked.connect(self._new_seed)
        row.addWidget(self.shuffle_btn)
        self.seed = 1
        row.addSpacing(16)
        row.addWidget(QLabel("Presets:"))
        self.presets = QComboBox()
        self.presets.addItem("Choose...")
        for name, cols in compose.PRESETS:
            self.presets.addItem(name, cols)
        self.presets.activated.connect(self._preset)
        row.addWidget(self.presets)
        row.addStretch(1)
        v.addLayout(row)
        note = QLabel("Patterns run across the whole physical desk, so they continue smoothly from one monitor "
                      "to the next. Add grain or a vignette below for texture.")
        note.setWordWrap(True)
        v.addWidget(note)
        self.color_preview = PreviewLabel()
        v.addWidget(self.color_preview, 1)
        return w

    def _style_changed(self, *_):
        style = self.style.currentData()
        self.colors[2].setVisible(self.three.isChecked() and style != "solid")
        self.colors[1].setVisible(style != "solid")
        self.three.setVisible(style != "solid")
        self.angle.setVisible(style == "linear")
        self.angle_label.setVisible(style == "linear")
        self.shuffle_btn.setVisible(style in ("aurora", "noise"))
        self._schedule_render()

    def pattern_colors(self):
        if self.style.currentData() == "solid":
            return [self.colors[0].color()]
        return [c.color() for c in self.colors[:3 if self.three.isChecked() else 2]]

    def _reverse_colors(self):
        cols = self.pattern_colors()[::-1]
        for cb, c in zip(self.colors, cols):
            cb.set_color(c)
        self._schedule_render()

    def _new_seed(self):
        import random
        self.seed = random.randrange(1, 1 << 30)
        self._schedule_render()

    def _preset(self, index):
        cols = self.presets.itemData(index)
        if cols:
            for cb, c in zip(self.colors, cols):
                cb.set_color(c)
            self.three.setChecked(len(cols) > 2)
            if not self.editing:
                self.set_name.setText(self.presets.itemText(index).lower())
        self.presets.setCurrentIndex(0)
        self._schedule_render()

    def _adjust_box(self):
        box = QGroupBox("Adjust")
        g = QGridLayout(box)
        g.setHorizontalSpacing(8)
        self.bright = self._slider(g, 0, 0, "Brightness", 20, 150, 100, "%")
        self.contrast = self._slider(g, 0, 3, "Contrast", 50, 150, 100, "%")
        self.sat = self._slider(g, 0, 6, "Saturation", 0, 200, 100, "%")
        self.warmth = self._slider(g, 0, 9, "Warmth", -100, 100, 0, "")
        self.vignette = self._slider(g, 1, 0, "Vignette", 0, 100, 0, "%")
        self.grain = self._slider(g, 1, 3, "Grain", 0, 100, 0, "%")
        self.sharpen = self._slider(g, 1, 6, "Sharpen", 0, 200, 0, "%")
        self.tint_amount = self._slider(g, 1, 9, "Tint", 0, 100, 0, "%")
        row = QHBoxLayout()
        row.addWidget(QLabel("Blur"))
        self.blur = QDoubleSpinBox()
        self.blur.setRange(0.0, 3.0)
        self.blur.setSingleStep(0.05)
        self.blur.setSuffix(" in")
        self.blur.setToolTip("Blur radius in inches: looks the same on every monitor")
        self.blur.valueChanged.connect(self._adjust_changed)
        row.addWidget(self.blur)
        row.addSpacing(10)
        row.addWidget(QLabel("Tint colour"))
        self.tint = ColorButton("#ff8a3d")
        self.tint.color_changed.connect(self._adjust_changed)
        row.addWidget(self.tint)
        row.addSpacing(10)
        self.gray = QCheckBox("Black and white")
        self.gray.toggled.connect(self._adjust_changed)
        row.addWidget(self.gray)
        self.mirror = QCheckBox("Mirror")
        self.mirror.toggled.connect(self._adjust_changed)
        row.addWidget(self.mirror)
        row.addStretch(1)
        b = QPushButton("Reset all")
        b.clicked.connect(self.reset_adjust)
        row.addWidget(b)
        g.addLayout(row, 2, 0, 1, 12)
        return box

    def _slider(self, grid, r, c, text, lo, hi, value, suffix):
        grid.addWidget(QLabel(text), r, c)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(value)
        s.setMinimumWidth(90)
        label = QLabel("%d%s" % (value, suffix))
        label.setMinimumWidth(36)
        s.valueChanged.connect(lambda val: label.setText("%d%s" % (val, suffix)))
        s.valueChanged.connect(self._adjust_changed)
        grid.addWidget(s, r, c + 1)
        grid.addWidget(label, r, c + 2)
        return s

    # ================================================================ shared state
    def kind_key(self):
        return self.kind.currentData()

    def set_layout(self, layout):
        self.layout_ = layout
        self.crop_view.set_layout(layout)
        self._fill_each_table()
        self._schedule_render()

    def adjust(self):
        return compose.Adjust(
            brightness=self.bright.value() / 100.0, saturation=self.sat.value() / 100.0,
            contrast=self.contrast.value() / 100.0, warmth=self.warmth.value() / 100.0,
            blur_in=round(self.blur.value(), 3), sharpen=self.sharpen.value() / 100.0,
            grayscale=self.gray.isChecked(), tint=self.tint.color() if self.tint_amount.value() else compose.Adjust.tint,
            tint_amount=self.tint_amount.value() / 100.0,
            vignette=self.vignette.value() / 100.0, grain=self.grain.value() / 100.0, mirror=self.mirror.isChecked())

    def set_adjust(self, a):
        self._filling = True
        for slider, value in ((self.bright, a.brightness), (self.sat, a.saturation), (self.contrast, a.contrast),
                              (self.warmth, a.warmth), (self.sharpen, a.sharpen), (self.tint_amount, a.tint_amount),
                              (self.vignette, a.vignette), (self.grain, a.grain)):
            slider.setValue(int(round(value * 100)))
        self.blur.setValue(a.blur_in)
        self.gray.setChecked(a.grayscale)
        self.mirror.setChecked(a.mirror)
        self.tint.set_color(a.tint if a.tint_amount > 0 else "#ff8a3d")
        self._filling = False
        self._adjust_changed()

    def reset_adjust(self):
        self.set_adjust(compose.Adjust())

    def _adjust_changed(self, *_):
        if not self._filling:
            self.sat.setEnabled(not self.gray.isChecked())
            self._schedule_render()

    def _kind_changed(self, *_):
        self.pages.setCurrentIndex(self.kind.currentIndex())
        if self.kind_key() == "color" and not self.set_name.text().strip():
            self.set_name.setText("pattern")
        self._schedule_render()
        self._update_buttons()

    def set_editing(self, name):
        self.editing = name
        self.edit_label.setText(("  Editing <b>%s</b>: saving replaces it in the library." % name) if name else "")
        self.cancel_edit_btn.setVisible(bool(name))
        self.save_btn.setText("Save changes" if name else "Add to library")

    def _ready(self):
        if not self.layout_ or not self.layout_.monitors:
            return False
        k = self.kind_key()
        if k == "span":
            return self.crop_view.ready() and self.image is not None
        if k == "same":
            return bool(self.same_path)
        if k == "each":
            return any(s.path for s in self.slots.values())
        return True

    def _update_buttons(self):
        ok = self._ready()
        self.save_btn.setEnabled(ok)
        self.apply_btn.setEnabled(ok)

    # ================================================================ previews
    def _thumb(self, path):
        """A small copy of an image for previews (cached)."""
        im = self._thumbs.get(path)
        if im is None:
            im = cut.open_image(path)
            im.thumbnail((THUMB_MAX, THUMB_MAX))
            if len(self._thumbs) > 12:
                self._thumbs.clear()
            self._thumbs[path] = im
        return im

    def _preview_scale(self):
        return min(1.0, PREVIEW_PX_PER_IN * 1.5 / max(m.ppi for m in self.layout_.monitors))

    def _schedule_render(self, *_):
        self._render_timer.start()
        self._update_buttons()

    def _render(self):
        if not self.layout_ or not self.layout_.monitors:
            return
        k = self.kind_key()
        try:
            if k == "span":
                self._render_span()
                return
            scale = self._preview_scale()
            if k == "each":
                if not any(s.path for s in self.slots.values()):
                    self.each_preview.clear_image("Choose an image for at least one monitor.")
                    return
                tiles = compose.tiles_each(self.slots, self.layout_, self.adjust(), scale, open_image=self._thumb)
                target = self.each_preview
                self._each_info(scale)
            elif k == "same":
                if not self.same_path:
                    self.same_preview.clear_image("Open an image to see it on every monitor.")
                    return
                tiles = compose.tiles_same(self._thumb(self.same_path), self.layout_, self.same_fit.currentData(),
                                           self.same_bg.color(), self.adjust(), scale)
                target = self.same_preview
                self._same_info()
            else:
                tiles = compose.tiles_pattern(self.layout_, self.pattern_colors(), self.style.currentData(),
                                              self.angle.value(), self.seed, self.adjust(), scale)
                target = self.color_preview
            target.set_image(pil_to_pixmap(cut.make_preview(tiles, self.layout_, PREVIEW_PX_PER_IN)))
        except Exception as e:
            self.message.emit("Preview failed: %s" % e)
        self._update_buttons()

    def _render_span(self):
        if self.preview_base is None or not self.crop_view.ready():
            return
        a = self.adjust()
        im = self.preview_base
        if not a.is_identity():
            s, _ox, _oy = cut.source_density(self.layout_, self.crop_view.image_size, self.crop_view.crop)
            px_per_in = s * im.width / self.crop_view.image_size[0]
            im = compose.adjust_preview(im, a, px_per_in)
        self.crop_view.replace_image(pil_to_pixmap(im), self.crop_view.image_size)

    def _each_info(self, _scale):
        labels = {m.key: m.label or m.key for m in self.layout_.monitors}
        soft = []
        for m in self.layout_.monitors:
            slot = self.slots.get(m.key)
            if slot and slot.path:
                size = self._full_size(slot.path)
                if size and compose.fit_upscale(size, (m.px_w, m.px_h), slot.fit) > cut.UPSCALE_WARN:
                    soft.append(labels[m.key])
        self.each_info.setText(("<span style='color:#d9534f'>Will look soft on: %s (image smaller than the screen)."
                                "</span>" % ", ".join(soft)) if soft else "")

    def _same_info(self):
        size = self._full_size(self.same_path)
        fit = self.same_fit.currentData()
        soft = [m.label or m.key for m in self.layout_.monitors
                if size and compose.fit_upscale(size, (m.px_w, m.px_h), fit) > cut.UPSCALE_WARN]
        self.same_info.setText(("<span style='color:#d9534f'>Will look soft on: %s.</span>" % ", ".join(soft))
                               if soft else "")

    _sizes = {}

    def _full_size(self, path):
        if path not in self._sizes:
            try:
                from PIL import Image
                with Image.open(path) as im:
                    self._sizes[path] = im.size
            except Exception:
                self._sizes[path] = None
        return self._sizes[path]

    # ================================================================ span image
    def choose_span_image(self):
        path = self._ask_image()
        if path:
            self.load_span_image(path)

    def _ask_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose an image", self.settings.get("image_dir", ""), IMAGE_FILTER)
        if path:
            self.settings["image_dir"] = os.path.dirname(path)
            paths.save_settings(self.settings)
        return path

    def load_span_image(self, path, source=None, keep_crop=False, crop=None):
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
        self.image, self.image_path, self.source, self.preview_base = image, path, source, preview
        if source is None:
            self.image_label.setText("%s   (%d x %d)" % (os.path.basename(path), image.width, image.height))
        else:
            self.image_label.setText("%s <a href='%s'>%s</a>   (%d x %d)" % (
                source.site, source.page_url, source.id, image.width, image.height))
        if not self.editing:
            self.set_name.setText(source.name if source else os.path.splitext(os.path.basename(path))[0])
        if keep_crop:
            self.crop_view.replace_image(pixmap, image.size)
        else:
            self.crop_view.set_image(pixmap, image.size)
        if crop is not None:
            self.crop_view.set_crop(crop)
        self._schedule_render()
        return True

    def _crop_changed(self):
        ready = self.crop_view.ready()
        self._update_buttons()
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

    # ================================================================ same image
    def choose_same_image(self):
        path = self._ask_image()
        if path:
            self.set_same_image(path)

    def set_same_image(self, path, url=""):
        self.same_path, self.same_url = path, url
        size = self._full_size(path)
        name = os.path.basename(path)
        self.same_label.setText(("<a href='%s'>%s</a>" % (url, name) if url else name)
                                + ("   (%d x %d)" % size if size else ""))
        if not self.editing:
            self.set_name.setText(os.path.splitext(name)[0])
        self._schedule_render()

    # ================================================================ each monitor
    def _fill_each_table(self):
        if not self.layout_:
            return
        current = self.each_table.currentRow()
        self.each_table.setRowCount(0)
        self.each_table.setRowCount(len(self.layout_.monitors))
        keys = [m.key for m in self.layout_.monitors]
        self.slots = {k: v for k, v in self.slots.items() if k in keys}
        for row, m in enumerate(self.layout_.monitors):
            slot = self.slots.setdefault(m.key, compose.Slot())
            item = QTableWidgetItem("%s  (%d x %d)" % (m.label or m.key, m.px_w, m.px_h))
            item.setData(Qt.UserRole, m.key)
            self.each_table.setItem(row, 0, item)
            self.each_table.setItem(row, 1, QTableWidgetItem(os.path.basename(slot.path) if slot.path else "(none)"))
            fit = QComboBox()
            for key, text in compose.FITS:
                fit.addItem(text, key)
            fit.setCurrentIndex(max(0, [k for k, _ in compose.FITS].index(slot.fit) if slot.fit in dict(compose.FITS) else 0))
            fit.currentIndexChanged.connect(lambda _i, k=m.key, box=fit: self._slot_fit(k, box.currentData()))
            self.each_table.setCellWidget(row, 2, fit)
            bg = ColorButton(slot.background)
            bg.color_changed.connect(lambda c, k=m.key: self._slot_bg(k, c))
            self.each_table.setCellWidget(row, 3, bg)
        self.each_table.selectRow(min(max(0, current), len(keys) - 1))

    def _slot_key(self, row):
        item = self.each_table.item(row, 0) if row >= 0 else None
        return item.data(Qt.UserRole) if item else None

    def choose_slot_image(self, row):
        key = self._slot_key(row)
        if key is None:
            QMessageBox.information(self, APP_NAME, "Select a monitor first.")
            return
        path = self._ask_image()
        if path:
            self.set_slot_image(key, path)

    def set_slot_image(self, key, path, url=""):
        self.slots.setdefault(key, compose.Slot()).path = path
        self.slot_urls[key] = url
        if not self.editing and not self.set_name.text().strip():
            self.set_name.setText("mix")
        self._fill_each_table()
        self._schedule_render()

    def _slot_fit(self, key, fit):
        self.slots.setdefault(key, compose.Slot()).fit = fit
        self._schedule_render()

    def _slot_bg(self, key, color):
        self.slots.setdefault(key, compose.Slot()).background = color
        self._schedule_render()

    def _slot_to_all(self):
        key = self._slot_key(self.each_table.currentRow())
        src = self.slots.get(key)
        if not src or not src.path:
            return
        for k in self.slots:
            self.slots[k] = compose.Slot(path=src.path, fit=src.fit, background=src.background)
            self.slot_urls[k] = self.slot_urls.get(key, "")
        self._fill_each_table()
        self._schedule_render()

    def _clear_slot(self):
        key = self._slot_key(self.each_table.currentRow())
        if key:
            self.slots[key] = compose.Slot()
            self.slot_urls.pop(key, None)
            self._fill_each_table()
            self._schedule_render()

    # ================================================================ picks from the Find tab
    def pick_wallhaven(self, w, client):
        """Use a Find-tab result (Wallhaven or another site) for whatever is being made now."""
        self._pick += 1
        gen = self._pick
        kind = self.kind_key()
        slot_key = self._slot_key(self.each_table.currentRow()) if kind == "each" else None
        if kind == "each" and slot_key is None:
            slot_key = self.layout_.monitors[0].key if self.layout_ and self.layout_.monitors else None
        if kind == "span":
            self.image, self.image_path, self.source, self.preview_base = None, "", w, None
            if not self.editing:
                self.set_name.setText(w.name)
            self.image_label.setText("%s <a href='%s'>%s</a>   (%s)   getting preview..." % (
                w.site, w.page_url, w.id, w.resolution))
            self.crop_view.clear_image()

            def preview_ready(path):
                if self.image is None and gen == self._pick:
                    pm = QPixmap(path)
                    if not pm.isNull():
                        self.crop_view.set_image(pm, w.size)
            self._start(gen, lambda: client.thumbnail(w, "preview"), preview_ready, lambda _m: None)
        else:
            self.message.emit("Downloading %s %s..." % (w.site, w.id))

        last = [0.0]

        def progress(done, total):
            now = time.monotonic()
            if gen != self._pick or (now - last[0] < 0.2 and done != total):
                return
            last[0] = now
            pct = (" %d%%" % (100 * done // total)) if total else " %.1f MB" % (done / 1e6)
            if kind == "span":
                self.image_label.setText("%s <a href='%s'>%s</a>   (%s)   downloading full size...%s" % (
                    w.site, w.page_url, w.id, w.resolution, pct))
            else:
                self.message.emit("Downloading %s %s...%s" % (w.site, w.id, pct))

        def failed(message):
            if kind == "span":
                self.image_label.setText("<span style='color:#d9534f'>%s</span>" % message)
            else:
                self.message.emit(message)

        def downloaded(path):
            if kind == "span":
                if not self.load_span_image(path, source=w, keep_crop=self.crop_view.ready()):
                    self.image_label.setText("<span style='color:#d9534f'>The downloaded file could not be opened.</span>")
            elif kind == "same":
                self.set_same_image(path, w.page_url)
                self.message.emit("Using %s %s on every monitor" % (w.site, w.id))
            elif slot_key:
                self.set_slot_image(slot_key, path, w.page_url)
                self.message.emit("Using %s %s on %s" % (w.site, w.id, self.layout_.get(slot_key).label or slot_key))

        self._start(gen, lambda report: client.download(w, report), downloaded, failed, progress)

    def _start(self, gen, fn, done, failed, progress=None):
        task = Task(gen, "", fn)
        task.setAutoDelete(False)
        if progress:
            task.fn = lambda: fn(lambda a, b: task.signals.progress.emit(gen, a, b))
            task.signals.progress.connect(lambda g, a, b: progress(a, b))
        self._tasks.add(task)

        def wrap(handler):
            def inner(g, _tag, payload):
                self._tasks.discard(task)
                if g == self._pick:
                    handler(payload)
            return inner
        task.signals.done.connect(wrap(done))
        task.signals.failed.connect(wrap(failed))
        self.pool.start(task)

    # ================================================================ editing a library set
    def edit_set(self, info):
        """Open a library set again with the choices it was made with."""
        r = info.recipe or {}
        self._filling = True
        self.kind.setCurrentIndex([k for k, _ in compose.KINDS].index(info.kind) if info.kind in dict(compose.KINDS) else 0)
        self._filling = False
        self.set_editing(info.name)
        self.set_name.setText(info.name)
        self.tags.setText(", ".join(info.tags))
        self.set_adjust(compose.Adjust.from_dict(r.get("adjust")))
        if info.kind == "span":
            c = r.get("crop") or {}
            self.load_span_image(info.source_path, crop=cut.Crop(float(c.get("zoom", 1)), float(c.get("fx", .5)),
                                                                   float(c.get("fy", .5))))
            if info.source_url:
                self.image_label.setText("<a href='%s'>%s</a>   (%d x %d)" % (
                    info.source_url, os.path.basename(info.source_path), self.image.width, self.image.height))
                self.source = None
                self._span_url = info.source_url
        elif info.kind == "same":
            i = [k for k, _ in compose.FITS].index(r.get("fit", "fill")) if r.get("fit") in dict(compose.FITS) else 0
            self.same_fit.setCurrentIndex(i)
            self.same_bg.set_color(r.get("background", "#000000"))
            self.set_same_image(info.source_path, info.source_url)
        elif info.kind == "each":
            self.slots = {k: compose.Slot.from_dict(v) for k, v in (r.get("slots") or {}).items()}
            for s in self.slots.values():
                if s.path and not os.path.isfile(s.path):
                    s.path = ""
            self.slot_urls = dict(r.get("urls") or {})
            self._fill_each_table()
        else:
            colors, style, angle, seed = compose.pattern_from_recipe(r)
            for cb, c in zip(self.colors, colors):
                cb.set_color(c)
            self.three.setChecked(len(colors) > 2)
            self.style.setCurrentIndex(max(0, self.style.findData(style)))
            self.angle.setValue(int(angle) % 360)
            self.seed = seed or 1
            self._style_changed()
        self._kind_changed()

    # ================================================================ saving
    def save(self, apply):
        if not self._ready():
            return None
        name = self.set_name.text().strip() or "wallpaper"
        tags = [t.strip() for t in self.tags.text().split(",") if t.strip()]
        k = self.kind_key()
        a = self.adjust()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.message.emit("Making the wallpaper...")
        QApplication.processEvents()
        try:
            source_path, source_url, source_size = "", "", None
            recipe = {"adjust": a.to_dict()} if not a.is_identity() else {}
            if k == "span":
                crop = self.crop_view.crop
                tiles = compose.tiles_span(self.image, self.layout_, crop, a)
                recipe["crop"] = {"zoom": crop.zoom, "fx": crop.fx, "fy": crop.fy}
                source_path, source_size = self.image_path, self.image.size
                source_url = self.source.page_url if self.source else getattr(self, "_span_url", "")
            elif k == "same":
                image = cut.open_image(self.same_path)
                tiles = compose.tiles_same(image, self.layout_, self.same_fit.currentData(), self.same_bg.color(), a)
                recipe.update(fit=self.same_fit.currentData(), background=self.same_bg.color())
                source_path, source_url, source_size = self.same_path, self.same_url, image.size
            elif k == "each":
                tiles = compose.tiles_each(self.slots, self.layout_, a)
                recipe["slots"] = {key: s.to_dict() for key, s in self.slots.items()}
                recipe["urls"] = {key: u for key, u in self.slot_urls.items() if u}
                source_url = next((u for u in self.slot_urls.values() if u), "")
                source_path = next((s.path for s in self.slots.values() if s.path), "")
            else:
                colors, style = self.pattern_colors(), self.style.currentData()
                tiles = compose.tiles_pattern(self.layout_, colors, style, self.angle.value(), self.seed, a)
                recipe.update(colors=colors, style=style, angle=self.angle.value(), seed=self.seed)
            info = library.create_set(name, tiles, self.layout_, source=source_path, source_url=source_url,
                                      source_size=source_size, kind=k, source_path=source_path, recipe=recipe,
                                      tags=tags, replace=self.editing or None)
            was_current = self.editing and library.current_set() == info.name
            report = library.apply_set(info.name) if (apply or was_current) else []
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, "Could not make the wallpaper:\n%s" % e)
            return None
        QApplication.restoreOverrideCursor()
        self.set_editing("")
        self._span_url = ""
        n = sum(1 for line in report if line.startswith("set "))
        self.message.emit("Saved '%s'%s" % (info.name, " and applied it to %d monitor(s)" % n if report else ""))
        self.saved.emit(info.name, bool(report))
        return info

    def shutdown(self):
        self._pick += 1
        self.pool.waitForDone(3000)
