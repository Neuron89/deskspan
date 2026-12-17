"""Screen saver: your library's wallpapers as a slideshow, each monitor showing its own part.

A normal screen saver stretches or repeats one picture per screen. This one uses the
images DeskSpan already cut for each monitor, so a picture that spans the desk lines up
across the screens exactly as the wallpaper does. It runs inside DeskSpan (nothing is
installed in Windows): any key, click or real mouse movement ends it."""
import random

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from ..core import library

MOVE_TOLERANCE = 12       # pixels the mouse may drift (a bumped desk) before the saver ends


def screen_for(rect, screens):
    """The screen whose top-left corner is nearest a monitor rectangle's."""
    return min(screens, key=lambda s: abs(s.geometry().x() - rect[0]) + abs(s.geometry().y() - rect[1]))


class _Pane(QWidget):
    wake = Signal()

    def __init__(self, screen):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet("background: black;")
        self.setCursor(Qt.BlankCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setGeometry(screen.geometry())
        self.pixmap = QPixmap()

    def show_image(self, path):
        self.pixmap = QPixmap(path) if path else QPixmap()
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.black)
        if not self.pixmap.isNull():
            pm = self.pixmap.scaled(self.size() * self.devicePixelRatioF(), Qt.KeepAspectRatioByExpanding,
                                    Qt.SmoothTransformation)
            pm.setDevicePixelRatio(self.devicePixelRatioF())
            w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            p.drawPixmap(QPoint(round((self.width() - w) / 2), round((self.height() - h) / 2)), pm)

    def keyPressEvent(self, _e):
        self.wake.emit()

    def mousePressEvent(self, _e):
        self.wake.emit()

    def wheelEvent(self, _e):
        self.wake.emit()


class ScreenSaver(QObject):
    stopped = Signal()

    def __init__(self, get_layout, parent=None):
        super().__init__(parent)
        self.get_layout = get_layout
        self.panes = []
        self.names = []
        self.seconds = 30
        self._start_pos = None
        self.timer = QTimer(self, timeout=self.next)
        self.watch = QTimer(self, interval=200, timeout=self._watch_mouse)

    @property
    def active(self):
        return bool(self.panes)

    def files_for(self, name):
        """[(rect, file)] of a set for the monitors attached now, or None when it cannot be shown."""
        try:
            info = library.load_set(name)
            rects = [tuple(m.rect) for m in self.get_layout().monitors]
            if info.complete() and library.covers(info, rects):
                return info.wanted()
            return library._fitted(info, self.get_layout())
        except Exception:
            return None

    def start(self, seconds=30):
        """Cover every screen and begin. Returns False when the library has nothing to show."""
        if self.active:
            return True
        self.names = library.candidates("all")
        random.shuffle(self.names)
        if not self.names:
            return False
        self.seconds = max(5, int(seconds))
        self.panes = [_Pane(s) for s in QGuiApplication.screens()]
        for pane in self.panes:
            pane.wake.connect(self.stop)
        if not self.next():
            self.stop()
            return False
        for pane in self.panes:
            pane.show()
            pane.raise_()
        self.panes[0].activateWindow()
        self._start_pos = QCursor.pos()
        self.timer.start(self.seconds * 1000)
        self.watch.start()
        return True

    def next(self):
        """Show the next set that can be shown on these monitors. False when none can."""
        screens = QGuiApplication.screens()
        for _try in range(len(self.names)):
            name = self.names.pop(0)
            self.names.append(name)
            files = self.files_for(name)
            if not files:
                continue
            by_screen = {id(screen_for(rect, screens)): path for rect, path in files}
            for pane in self.panes:
                pane.show_image(by_screen.get(id(pane.screen())))
            return True
        return False

    def _watch_mouse(self):
        pos = QCursor.pos()
        if self._start_pos is not None and (pos - self._start_pos).manhattanLength() > MOVE_TOLERANCE:
            self.stop()

    def stop(self):
        if not self.active:
            return
        self.timer.stop()
        self.watch.stop()
        panes, self.panes = self.panes, []
        for pane in panes:
            pane.close()
        self.stopped.emit()
