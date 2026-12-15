"""Small UI pieces shared by the tabs."""
from PySide6.QtCore import QObject, QRunnable, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QColorDialog, QLabel, QPushButton, QSizePolicy

from ..core import compose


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
    im = im.convert("RGB")
    data = im.tobytes("raw", "RGB")
    return QPixmap.fromImage(QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888).copy())


class PreviewLabel(QLabel):
    """Shows a pixmap scaled to fit, keeping its shape."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._pm = None
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(320, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setStyleSheet("background: #1b1d22; color: #999; border-radius: 4px;")
        self.setWordWrap(True)

    def set_image(self, pixmap):
        self._pm = pixmap
        self._rescale()

    def clear_image(self, text=""):
        self._pm = None
        self.setPixmap(QPixmap())
        self.setText(text)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._rescale()

    def _rescale(self):
        if self._pm is not None and not self._pm.isNull():
            self.setPixmap(self._pm.scaled(self.size() - QSize(12, 12), Qt.KeepAspectRatio, Qt.SmoothTransformation))


class ColorButton(QPushButton):
    """A button showing a colour; click to choose another."""
    color_changed = Signal(str)

    def __init__(self, color="#000000", parent=None):
        super().__init__(parent)
        self.setFixedWidth(64)
        self.set_color(color)
        self.clicked.connect(self._choose)

    def color(self):
        return self._color

    def set_color(self, color):
        self._color = compose.color_hex(compose.parse_color(color))
        self.setStyleSheet("background: %s; border: 1px solid #666; min-height: 20px;" % self._color)
        self.setToolTip(self._color)

    def _choose(self):
        c = QColorDialog.getColor(QColor(self._color), self, "Choose a colour")
        if c.isValid():
            self.set_color(c.name())
            self.color_changed.emit(self._color)


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)


class Job(QRunnable):
    """Run fn(progress) on a pool thread; results come back on the UI thread."""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()
        self.setAutoDelete(False)

    def run(self):
        try:
            result = self.fn(lambda a, b: self.signals.progress.emit(a, b))
        except Exception as e:  # never let a worker die silently
            self.signals.failed.emit(str(e) or e.__class__.__name__)
        else:
            self.signals.done.emit(result)


_alive = set()


def start_job(pool, fn, done=None, failed=None, progress=None):
    """Start fn(progress) on pool; keeps the job alive until it reports."""
    job = Job(fn)
    _alive.add(job)

    def finish(handler):
        def inner(payload):
            _alive.discard(job)
            if handler:
                handler(payload)
        return inner
    job.signals.done.connect(finish(done))
    job.signals.failed.connect(finish(failed))
    if progress:
        job.signals.progress.connect(progress)
    pool.start(job)
    return job
