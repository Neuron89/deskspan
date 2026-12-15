"""Crop preview: the desk canvas with monitor outlines over the chosen image.

The monitors stay still; drag to slide the image underneath, wheel to zoom.
"""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..core import cut


class CropView(QWidget):
    changed = Signal()
    file_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout_ = None
        self.pixmap = None
        self.image_size = None
        self.crop = cut.Crop()
        self._drag = None
        self.setMinimumSize(480, 300)
        self.setAcceptDrops(True)
        self.setMouseTracking(False)

    # ---- data
    def set_layout(self, layout):
        self.layout_ = layout.normalised() if layout else None
        self.update()
        self.changed.emit()

    def set_image(self, pixmap, full_size):
        self.pixmap = pixmap
        self.image_size = full_size
        self.crop = cut.Crop()
        self.update()
        self.changed.emit()

    def replace_image(self, pixmap, full_size):
        """Swap in a better picture of the same image (e.g. after download), keeping the crop."""
        self.pixmap = pixmap
        self.image_size = full_size
        self.crop = self.crop.clamped()
        self.update()
        self.changed.emit()

    def clear_image(self):
        self.pixmap = None
        self.image_size = None
        self.crop = cut.Crop()
        self.update()
        self.changed.emit()

    def set_crop(self, crop):
        self.crop = crop.clamped()
        self.update()
        self.changed.emit()

    def ready(self):
        return bool(self.layout_ and self.layout_.monitors and self.pixmap is not None)

    def pieces(self):
        return cut.crop_rects(self.layout_, self.image_size, self.crop) if self.ready() else []

    # ---- geometry
    def _view(self):
        """(left, top, px per inch) placing the canvas in the widget."""
        w_in, h_in = self.layout_.canvas_size()
        margin = 24
        v = min((self.width() - 2 * margin) / w_in, (self.height() - 2 * margin) / h_in)
        return ((self.width() - w_in * v) / 2, (self.height() - h_in * v) / 2, v)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(20, 22, 26))
        if not self.layout_ or not self.layout_.monitors:
            p.setPen(QColor(200, 200, 200))
            p.drawText(self.rect(), Qt.AlignCenter, "No monitors detected")
            return
        left, top, v = self._view()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        mon_rects = [(m, QRectF(left + m.x_in * v, top + m.y_in * v, m.w_in * v, m.h_in * v)) for m in self.layout_.monitors]
        pieces = {}
        if self.pixmap is not None:
            s, ox, oy = cut.source_density(self.layout_, self.image_size, self.crop)
            iw, ih = self.image_size
            target = QRectF(left - ox / s * v, top - oy / s * v, iw / s * v, ih / s * v)
            p.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))
            p.fillRect(self.rect(), QColor(10, 10, 12, 170))      # dim what no monitor shows
            for _m, r in mon_rects:
                p.save()
                p.setClipRect(r)
                p.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))
                p.restore()
            pieces = {pc.key: pc for pc in self.pieces()}
        f = QFont(self.font())
        f.setBold(True)
        p.setFont(f)
        for m, r in mon_rects:
            pc = pieces.get(m.key)
            warn = bool(pc and pc.warn)
            p.setBrush(Qt.NoBrush if self.pixmap is not None else QColor(46, 56, 68))
            p.setPen(QPen(QColor(255, 80, 80) if warn else QColor(255, 255, 255), 2))
            p.drawRect(r)
            text = m.label or m.key
            if pc:
                text += "\n%.2fx%s" % (pc.upscale, "  UPSCALED" if warn else "")
            box = QRectF(r.left() + 6, r.top() + 6, min(r.width() - 12, 220), 38)
            p.fillRect(box, QColor(0, 0, 0, 150))
            p.setPen(QColor(255, 120, 120) if warn else QColor(240, 240, 240))
            p.drawText(box.adjusted(5, 0, -5, 0), Qt.AlignLeft | Qt.AlignVCenter, text)
        if self.pixmap is None:
            p.setPen(QColor(210, 210, 210))
            p.drawText(self.rect().adjusted(0, 0, 0, -8), Qt.AlignHCenter | Qt.AlignBottom,
                       "Open an image, or drop one here")

    # ---- interaction
    def _slack(self):
        s, _, _ = cut.source_density(self.layout_, self.image_size, self.crop)
        w_in, h_in = self.layout_.canvas_size()
        return s, self.image_size[0] - w_in * s, self.image_size[1] - h_in * s

    def mousePressEvent(self, e):
        if self.ready() and e.button() == Qt.LeftButton:
            self._drag = (e.position(), self.crop.fx, self.crop.fy)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        start, fx, fy = self._drag
        d = e.position() - start
        _, _, v = self._view()
        s, slack_x, slack_y = self._slack()
        # dragging the image right moves the canvas left across it
        if slack_x > 1e-6:
            fx -= d.x() / v * s / slack_x
        if slack_y > 1e-6:
            fy -= d.y() / v * s / slack_y
        self.set_crop(cut.Crop(self.crop.zoom, fx, fy))

    def mouseReleaseEvent(self, _e):
        self._drag = None
        self.unsetCursor()

    def wheelEvent(self, e):
        if self.ready():
            self.zoom_to(self.crop.zoom * (1.1 ** (e.angleDelta().y() / 120.0)))

    def zoom_to(self, zoom):
        """Change zoom keeping the middle of the canvas on the same image point."""
        if not self.ready():
            return
        w_in, h_in = self.layout_.canvas_size()
        s, ox, oy = cut.source_density(self.layout_, self.image_size, self.crop)
        cx, cy = ox + w_in * s / 2, oy + h_in * s / 2
        new = cut.Crop(zoom, 0.5, 0.5).clamped()
        s2, _, _ = cut.source_density(self.layout_, self.image_size, new)
        slack_x, slack_y = self.image_size[0] - w_in * s2, self.image_size[1] - h_in * s2
        new.fx = (cx - w_in * s2 / 2) / slack_x if slack_x > 1e-6 else 0.5
        new.fy = (cy - h_in * s2 / 2) / slack_y if slack_y > 1e-6 else 0.5
        self.set_crop(new)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            if url.isLocalFile():
                self.file_dropped.emit(url.toLocalFile())
                break
