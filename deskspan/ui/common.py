"""Small UI pieces shared by the tabs."""
from PySide6.QtCore import QObject, QPoint, QRect, QRunnable, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QColorDialog, QLabel, QLayout, QPushButton, QSizePolicy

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


class FlowLayout(QLayout):
    """Lays widgets out left to right and wraps them onto new rows when they do not fit."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _arrange(self, rect, move):
        """Place the items (when move) and return the height they need at this width."""
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, row_h = r.x(), r.y(), 0
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            if x + hint.width() > r.right() + 1 and row_h > 0:
                x, y, row_h = r.x(), y + row_h + self._spacing, 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            row_h = max(row_h, hint.height())
        return y + row_h - rect.y() + m.bottom()
