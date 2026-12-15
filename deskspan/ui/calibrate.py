"""Live calibration: a full-screen grid on every monitor plus a small control panel.

The user selects a monitor and nudges its physical position (and, if needed, its
density) until lines and circles meet across the bezels. Every screen redraws at once.
"""
import ctypes
import sys

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core import grid
from . import grid_painter

STEP, STEP_COARSE, STEP_FINE = 0.05, 0.5, 0.01            # inches per arrow press
SCALE, SCALE_COARSE, SCALE_FINE = 0.0025, 0.01, 0.0005     # fraction of ppi per +/- press
UNDO_LIMIT = 500

HELP = (
    "<b>Tab</b> / <b>1-9</b> / click a screen: select monitor<br>"
    "<b>Arrows</b>: move 0.05 in &nbsp; <b>Shift</b>: 0.5 in &nbsp; <b>Ctrl</b>: 0.01 in<br>"
    "<b>+</b> / <b>-</b>: picture larger / smaller on this monitor (Shift coarse, Ctrl fine)<br>"
    "<b>Ctrl+Z</b>: undo &nbsp; <b>R</b>: reset &nbsp; <b>G</b>: re-centre markers &nbsp; <b>H</b>: hide panel<br>"
    "<b>Enter</b>: keep and close &nbsp; <b>Esc</b>: cancel"
)


def screen_for(monitor):
    """The QScreen showing this monitor.

    Qt keeps each screen's top-left corner in real desktop pixels (only sizes are
    scaled), so the position identifies the screen; the device name is a fallback."""
    screens = QGuiApplication.screens()
    for s in screens:
        g = s.geometry()
        if (g.x(), g.y()) == (monitor.rect[0], monitor.rect[1]):
            return s
    for s in screens:
        if s.name() == monitor.device:
            return s
    return None


def native_rect(widget):
    """The window's rectangle in real pixels, straight from Windows."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes
    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(int(widget.winId())), ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def force_native_rect(widget, rect):
    """Put a window exactly on a pixel rectangle, bypassing Qt's scaled coordinates."""
    if sys.platform != "win32":
        return
    l, t, r, b = rect
    user32 = ctypes.windll.user32
    user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    user32.SetWindowPos(ctypes.c_void_p(int(widget.winId())), ctypes.c_void_p(-1), l, t, r - l, b - t, 0x0010)  # topmost, no activate


class LayoutMap(QWidget):
    """Small picture of the desk. Click selects a monitor; dragging moves it (if editable)."""
    selected = Signal(str)
    drag_started = Signal()
    dragged = Signal(str, float, float)   # key, new x_in, new y_in
    drag_finished = Signal()

    def __init__(self, editable=False, parent=None):
        super().__init__(parent)
        self.layout_ = None
        self.current = None
        self.editable = editable
        self._frame = None       # (x0, y0, scale) frozen while dragging
        self._drag = None
        self.setMinimumSize(240, 150)

    def set_layout(self, layout, current=None):
        self.layout_ = layout
        self.current = current
        self.update()

    def _fit(self):
        if self._frame:
            return self._frame
        x0, y0, x1, y1 = self.layout_.bounds()
        margin = 2.0 if self.editable else 0.6
        x0, y0, x1, y1 = x0 - margin, y0 - margin, x1 + margin, y1 + margin
        s = min(self.width() / max(x1 - x0, 1e-6), self.height() / max(y1 - y0, 1e-6))
        return (x0 - (self.width() / s - (x1 - x0)) / 2, y0 - (self.height() / s - (y1 - y0)) / 2, s)

    def _rect(self, m):
        x0, y0, s = self._fit()
        return QRectF((m.x_in - x0) * s, (m.y_in - y0) * s, m.w_in * s, m.h_in * s)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(24, 28, 34))
        if not self.layout_ or not self.layout_.monitors:
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        f = QFont(self.font())
        f.setBold(True)
        p.setFont(f)
        for m in self.layout_.monitors:
            r = self._rect(m)
            sel = m.key == self.current
            p.setBrush(QColor(70, 90, 110) if sel else QColor(46, 56, 68))
            p.setPen(QPen(QColor(*grid.SELECT) if sel else QColor(150, 170, 185), 2 if sel else 1))
            p.drawRect(r)
            p.setPen(QColor(235, 235, 235))
            p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, m.label or m.key)

    def _hit(self, pos):
        for m in reversed(self.layout_.monitors):
            if self._rect(m).contains(QPointF(pos)):
                return m
        return None

    def mousePressEvent(self, e):
        if not self.layout_ or e.button() != Qt.LeftButton:
            return
        m = self._hit(e.position())
        if not m:
            return
        self.selected.emit(m.key)
        if self.editable:
            self._frame = self._fit()
            self._drag = (m.key, e.position(), m.x_in, m.y_in, False)

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        key, start, x, y, moved = self._drag
        d = e.position() - start
        if not moved:
            if abs(d.x()) + abs(d.y()) < 3:
                return
            self.drag_started.emit()
            self._drag = (key, start, x, y, True)
        s = self._frame[2]
        self.dragged.emit(key, x + d.x() / s, y + d.y() / s)

    def mouseReleaseEvent(self, _e):
        if self._drag:
            moved = self._drag[4]
            self._drag = None
            self._frame = None
            if moved:
                self.drag_finished.emit()
            self.update()


class GridWindow(QWidget):
    """Borderless window covering one monitor's pixels exactly."""

    def __init__(self, session, monitor_key):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.session = session
        self.key = monitor_key
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowTitle("DeskSpan calibration")

    def paintEvent(self, _event):
        m = self.session.layout.get(self.key)
        p = QPainter(self)
        dpr = self.devicePixelRatioF()
        p.scale(1.0 / dpr, 1.0 / dpr)   # from here on, one unit is one real pixel
        grid_painter.paint(p, grid.items_for(self.session.scene, self.key), (m.x_in, m.y_in), m.ppi,
                           (round(self.width() * dpr), round(self.height() * dpr)))

    def focusNextPrevChild(self, _next):
        return False   # let Tab reach keyPressEvent

    def keyPressEvent(self, e):
        self.session.handle_key(e)

    def mousePressEvent(self, _e):
        self.session.select(self.key)
        self.activateWindow()

    def closeEvent(self, e):
        self.session.window_closed()
        super().closeEvent(e)


class Hud(QFrame):
    """Floating control panel with the overview map. Drag it by its title."""

    def __init__(self, session):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.session = session
        self._grab = None
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet(
            "Hud { background: #14181e; border: 2px solid #ffaa3c; }"
            "QLabel { color: #e6e6e6; } QLabel#title { font-weight: bold; font-size: 15px; color: #ffaa3c; }"
            "QPushButton { padding: 5px 10px; }")
        v = QVBoxLayout(self)
        title = QLabel("DeskSpan calibration  (drag this panel by its title)")
        title.setObjectName("title")
        v.addWidget(title)
        self.map = LayoutMap(editable=True)
        self.map.setFixedSize(430, 250)
        v.addWidget(self.map)
        self.info = QLabel()
        self.info.setTextFormat(Qt.RichText)
        v.addWidget(self.info)
        help_label = QLabel(HELP)
        help_label.setTextFormat(Qt.RichText)
        v.addWidget(help_label)
        g = QGridLayout()
        buttons = [
            ("Next monitor (Tab)", session.select_next), ("Undo (Ctrl+Z)", session.undo), ("Reset (R)", session.reset),
            ("Smaller (-)", lambda: session.scale(-SCALE)), ("Larger (+)", lambda: session.scale(SCALE)),
            ("Re-centre markers (G)", session.rebuild_markers),
            ("Cancel (Esc)", session.cancel), ("Keep and close (Enter)", session.accept),
        ]
        for i, (text, slot) in enumerate(buttons):
            b = QPushButton(text)
            b.setFocusPolicy(Qt.NoFocus)   # keys must keep going to the session
            b.clicked.connect(slot)
            if i < 6:
                g.addWidget(b, i // 3, i % 3)
            else:
                g.addWidget(b, 2, 0 if i == 6 else 1, 1, 1 if i == 6 else 2)
        v.addLayout(g)
        self.map.selected.connect(session.select)
        self.map.drag_started.connect(session.push_undo)
        self.map.dragged.connect(session.place)
        self.map.drag_finished.connect(session.rebuild_markers)

    def focusNextPrevChild(self, _next):
        return False   # let Tab reach keyPressEvent

    def keyPressEvent(self, e):
        self.session.handle_key(e)

    def mousePressEvent(self, e):
        self._grab = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._grab is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._grab)

    def mouseReleaseEvent(self, _e):
        self._grab = None

    def closeEvent(self, e):
        self.session.window_closed()
        super().closeEvent(e)


class CalibrationSession(QObject):
    """Owns the grid windows and the working copy of the layout."""
    finished = Signal(object)   # the calibrated Layout (normalised), or None if cancelled

    def __init__(self, layout, parent=None):
        super().__init__(parent)
        self.original = layout.copy()
        self.layout = layout.copy()   # positions are not normalised while editing, so the grid stays put
        self.selected = self.layout.monitors[0].key
        self.markers = grid.build_markers(self.layout)
        self.scene = None
        self.windows = {}
        self.hud = None
        self._undo = []
        self._done = False
        self._rebuild()

    # ---- lifecycle
    def start(self):
        for m in self.layout.monitors:
            screen = screen_for(m)
            if screen is None:
                continue
            w = GridWindow(self, m.key)
            w.setScreen(screen)
            w.setGeometry(screen.geometry())
            w.show()
            if native_rect(w) != tuple(m.rect):
                force_native_rect(w, m.rect)
            self.windows[m.key] = w
        self.hud = Hud(self)
        self._refresh_hud()
        self.hud.adjustSize()
        primary = QGuiApplication.primaryScreen().availableGeometry()
        self.hud.move(primary.center().x() - self.hud.width() // 2, primary.bottom() - self.hud.height() - 40)
        self.hud.show()
        self.hud.raise_()
        self.hud.activateWindow()
        return bool(self.windows)

    def native_rects(self):
        return {k: native_rect(w) for k, w in self.windows.items()}

    def _close_all(self):
        self._done = True
        for w in list(self.windows.values()) + ([self.hud] if self.hud else []):
            w.close()
        self.windows = {}
        self.hud = None

    def accept(self):
        if self._done:
            return
        result = self.layout.normalised()
        self._close_all()
        self.finished.emit(result)

    def cancel(self):
        if self._done:
            return
        self._close_all()
        self.finished.emit(None)

    def window_closed(self):
        """A window was closed from outside (Alt+F4): treat as cancel, never strand the others."""
        if not self._done:
            self.cancel()

    # ---- state
    def _rebuild(self):
        self.scene = grid.build_scene(self.layout, self.markers, self.selected, "Arrows move   Tab next   Esc exit")
        for w in self.windows.values():
            w.update()
        self._refresh_hud()

    def _refresh_hud(self):
        if not self.hud:
            return
        m = self.layout.get(self.selected)
        self.hud.map.set_layout(self.layout, self.selected)
        self.hud.info.setText(
            "<b>%s</b> &nbsp; X %.2f in &nbsp; Y %.2f in &nbsp; %.2f PPI &nbsp; (%.2f x %.2f in, %.1f in diagonal)"
            % (m.label or m.key, m.x_in, m.y_in, m.ppi, m.w_in, m.h_in, m.diagonal_in))

    def _snapshot(self):
        return [(m.key, m.x_in, m.y_in, m.ppi, m.ppi_source) for m in self.layout.monitors]

    def _restore(self, snap):
        for key, x, y, ppi, src in snap:
            m = self.layout.get(key)
            m.x_in, m.y_in, m.ppi, m.ppi_source = x, y, ppi, src

    def push_undo(self):
        self._undo.append(self._snapshot())
        del self._undo[:-UNDO_LIMIT]

    def undo(self):
        if self._undo:
            self._restore(self._undo.pop())
            self._rebuild()

    def reset(self):
        self.push_undo()
        self._restore([(m.key, m.x_in, m.y_in, m.ppi, m.ppi_source) for m in self.original.monitors])
        self.markers = grid.build_markers(self.layout)
        self._rebuild()

    def rebuild_markers(self):
        self.markers = grid.build_markers(self.layout)
        self._rebuild()

    def select(self, key):
        if key != self.selected:
            self.selected = key
            self._rebuild()

    def select_next(self, step=1):
        keys = [m.key for m in self.layout.monitors]
        self.select(keys[(keys.index(self.selected) + step) % len(keys)])

    def nudge(self, dx, dy):
        self.push_undo()
        m = self.layout.get(self.selected)
        m.x_in += dx
        m.y_in += dy
        self._rebuild()

    def place(self, key, x_in, y_in):
        m = self.layout.get(key)
        m.x_in, m.y_in = x_in, y_in
        self._rebuild()

    def scale(self, fraction):
        """Make the picture on the selected monitor larger (+) or smaller (-).

        Larger picture = the screen is physically smaller than assumed = higher ppi.
        The centre of the screen stays where it is on the canvas."""
        self.push_undo()
        m = self.layout.get(self.selected)
        cx, cy = m.x_in + m.w_in / 2, m.y_in + m.h_in / 2
        m.ppi *= (1.0 + fraction)
        m.ppi_source = "user"
        m.x_in, m.y_in = cx - m.w_in / 2, cy - m.h_in / 2
        self._rebuild()

    # ---- keyboard
    def handle_key(self, e):
        key, mods = e.key(), e.modifiers()
        shift, ctrl = bool(mods & Qt.ShiftModifier), bool(mods & Qt.ControlModifier)
        step = STEP_COARSE if shift else STEP_FINE if ctrl else STEP
        sc = SCALE_COARSE if shift else SCALE_FINE if ctrl else SCALE
        if key == Qt.Key_Escape:
            self.cancel()
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            self.accept()
        elif key == Qt.Key_Left:
            self.nudge(-step, 0)
        elif key == Qt.Key_Right:
            self.nudge(step, 0)
        elif key == Qt.Key_Up:
            self.nudge(0, -step)
        elif key == Qt.Key_Down:
            self.nudge(0, step)
        elif key in (Qt.Key_Plus, Qt.Key_Equal):
            self.scale(sc)
        elif key in (Qt.Key_Minus, Qt.Key_Underscore):
            self.scale(-sc)
        elif key == Qt.Key_Z and ctrl:
            self.undo()
        elif key == Qt.Key_Tab:
            self.select_next(1)
        elif key == Qt.Key_Backtab:
            self.select_next(-1)
        elif key == Qt.Key_R:
            self.reset()
        elif key == Qt.Key_G:
            self.rebuild_markers()
        elif key == Qt.Key_H and self.hud:
            self.hud.setVisible(not self.hud.isVisible())
            target = self.hud if self.hud.isVisible() else self.windows.get(self.selected)
            if target:
                target.activateWindow()
        elif Qt.Key_1 <= key <= Qt.Key_9:
            i = key - Qt.Key_1
            if i < len(self.layout.monitors):
                self.select(self.layout.monitors[i].key)
        else:
            e.ignore()
