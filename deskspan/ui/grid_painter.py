"""Qt renderer for the calibration grid primitives from core.grid."""
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

from ..core import grid

_fonts = {}


def _font(px):
    px = max(6, int(round(px)))
    if px not in _fonts:
        f = QFont("Arial")
        f.setBold(True)
        f.setPixelSize(px)
        _fonts[px] = (f, QFontMetricsF(f))
    return _fonts[px]


def _pen(color, width_px):
    pen = QPen(QColor(*color))
    pen.setWidthF(max(1.0, width_px))
    pen.setCapStyle(Qt.FlatCap)
    return pen


def paint(p, items, origin_in, px_per_in, size_px):
    """Draw items with a painter whose units are real device pixels.

    origin_in is the canvas point shown at pixel (0, 0); size_px the drawable size."""
    ox, oy = origin_in
    s = px_per_in
    w, h = size_px
    p.fillRect(QRectF(0, 0, w, h), QColor(*grid.BG))
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)

    def X(v):
        return (v - ox) * s

    def Y(v):
        return (v - oy) * s

    def clamp(x0, y0, bw, bh, clip):
        if clip:
            cx0, cy0 = X(clip[0]) + 2, Y(clip[1]) + 2
            cx1, cy1 = X(clip[0] + clip[2]) - 2, Y(clip[1] + clip[3]) - 2
            x0 = min(max(x0, cx0), max(cx0, cx1 - bw))
            y0 = min(max(y0, cy0), max(cy0, cy1 - bh))
        return x0, y0

    for it in items:
        if isinstance(it, grid.Line):
            straight = it.x0 == it.x1 or it.y0 == it.y1
            p.setRenderHint(QPainter.Antialiasing, not straight)
            p.setPen(_pen(it.color, it.width * s))
            if straight:  # keep grid lines crisp on whole pixels
                p.drawLine(QLineF(round(X(it.x0)), round(Y(it.y0)), round(X(it.x1)), round(Y(it.y1))))
            else:
                p.drawLine(QLineF(X(it.x0), Y(it.y0), X(it.x1), Y(it.y1)))
            p.setRenderHint(QPainter.Antialiasing, True)
        elif isinstance(it, grid.Circle):
            p.setPen(_pen(it.color, it.width * s))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(X(it.cx), Y(it.cy)), it.r * s, it.r * s)
        elif isinstance(it, grid.Rect):
            wd = max(1.0, it.width * s)
            p.setPen(_pen(it.color, wd))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(X(it.x) + wd / 2, Y(it.y) + wd / 2, it.w * s - wd, it.h * s - wd))
        elif isinstance(it, grid.Text):
            f, fm = _font(it.em * s)
            tw, th = fm.horizontalAdvance(it.text), fm.height()
            pad = 0.05 * s if it.boxed else 0
            x0, y0 = clamp(X(it.cx) - tw / 2 - pad, Y(it.cy) - th / 2 - pad, tw + 2 * pad, th + 2 * pad, it.clip)
            box = QRectF(x0, y0, tw + 2 * pad, th + 2 * pad)
            if it.boxed:
                p.fillRect(box, QColor(0, 0, 0))
            p.setFont(f)
            p.setPen(QColor(*it.color))
            p.drawText(box, Qt.AlignCenter, it.text)
        elif isinstance(it, grid.Panel):
            rows = []
            for text, em, col in it.lines:
                f, fm = _font(em * s)
                rows.append((text, f, col, fm.horizontalAdvance(text), fm.height() * 1.08))
            pad = 0.2 * s
            bw = max(r[3] for r in rows) + 2 * pad
            bh = sum(r[4] for r in rows) + 2 * pad
            x0, y0 = clamp(X(it.cx) - bw / 2, Y(it.cy) - bh / 2, bw, bh, it.clip)
            p.setPen(_pen(grid.HEAVY, 0.03 * s))
            p.setBrush(QColor(0, 0, 0))
            p.drawRect(QRectF(x0, y0, bw, bh))
            ty = y0 + pad
            for text, f, col, _tw, lh in rows:
                p.setFont(f)
                p.setPen(QColor(*col))
                p.drawText(QRectF(x0, ty, bw, lh), Qt.AlignCenter, text)
                ty += lh
