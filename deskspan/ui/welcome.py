"""First-open guide: why and how to calibrate, how to do it again, then a short tour of the tabs.

It opens by itself the first time DeskSpan is shown and again from the Guide button at
the bottom of the window. Every page can be skipped."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from .. import APP_NAME

INTRO = (
    "<p>%s puts one picture across all your monitors so it lines up as if the screens were one window, "
    "even when they are different sizes, and it looks after the rest of the desktop too.</p>"
    "<p>This guide takes about two minutes:</p>"
    "<ol><li><b>Calibrate</b> your screens, once, so DeskSpan knows where each one really sits on your desk.</li>"
    "<li>A quick look at <b>what each tab does</b>.</li></ol>"
    "<p>You can skip it and come back any time with the <b>Guide</b> button at the bottom of the window.</p>"
) % APP_NAME

WHY = (
    "<p>Windows only knows your monitors in pixels. It does not know that one is bigger, sits higher, or has "
    "a thick bezel next to its neighbour, so a spanned picture breaks at every edge. Calibration fixes that. "
    "The mouse fix and the screen saver use the same measurements.</p>")

HOW = (
    "<ol>"
    "<li>Press <b>Calibrate now</b>. Every screen shows a grid of lines and circles, and a small control panel opens.</li>"
    "<li>Pick a monitor with <b>Tab</b> (or click it in the panel) and move it with the <b>arrow keys</b> until "
    "the lines run straight across the gap to the next screen. Hold <b>Shift</b> for big steps, <b>Ctrl</b> for tiny ones.</li>"
    "<li>If the circles are a different size on one screen, press <b>+</b> or <b>-</b> to match them.</li>"
    "<li>Press <b>Enter</b> to keep it. It is saved straight away; <b>Esc</b> cancels.</li>"
    "</ol>")

AGAIN = (
    "<p><b>Doing it again:</b> open the <b>Monitors</b> tab and press <b>Calibrate on screens...</b>. "
    "Redo it when you move, add or swap a monitor, or change its resolution or position in Windows' display "
    "settings. DeskSpan keeps one calibration per arrangement and loads the right one by itself.</p>")

ONE_SCREEN = (
    "<p>Only one monitor is attached right now, so there is nothing to line up. If you add another later, "
    "come back here or use the Monitors tab.</p>")

TOUR = [
    ("Library", "Every wallpaper you have made or downloaded. Put any of them on the desktop from here; star "
                "favourites and add tags."),
    ("Create", "Make a wallpaper from your own picture: one image across every screen, a different one per "
               "monitor, or colours and patterns. Crop it and adjust it here."),
    ("Find images", "Search many picture sites at once. Results are filtered to what is big enough for your "
                    "desk. Click one to send it to Create."),
    ("Rotation", "Change the wallpaper by itself: every so many minutes, by time of day, or with fresh "
                 "pictures from the web."),
    ("Monitors", "Your screens, their sizes and the calibration. Come here to calibrate again."),
    ("Mouse", "Makes the pointer cross between screens in a straight line instead of jumping."),
    ("Desktop", "Taskbar per monitor, desktop icons, light and dark, and a screen saver that lines up "
                "across your screens."),
]

TRAY = ("<p>Closing the window keeps DeskSpan running next to the clock, so rotation, the mouse fix and the "
        "desktop settings keep working. Right-click its icon there for quick actions or to quit.</p>")


def _text(html):
    label = QLabel(html)
    label.setTextFormat(Qt.RichText)
    label.setWordWrap(True)
    label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
    return label


class WelcomeDialog(QDialog):
    calibrate_requested = Signal()
    show_tab = Signal(str)          # a tab's name from TOUR
    finished_guide = Signal()       # closed by any route: finish, skip or the window's X

    def __init__(self, get_state, parent=None):
        """get_state() -> (number of monitors, calibrated profile name or "")."""
        super().__init__(parent)
        self.get_state = get_state
        self.setWindowTitle("Welcome to %s" % APP_NAME)
        self.setMinimumSize(640, 470)
        v = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 19px; font-weight: bold; color: #ffaa3c;")
        v.addWidget(self.title)
        self.pages = QStackedWidget()
        v.addWidget(self.pages, 1)
        self.titles = []

        self._page("Welcome to %s" % APP_NAME, [_text(INTRO)])

        self.state = _text("")
        self.calibrate_btn = QPushButton("Calibrate now")
        self.calibrate_btn.setStyleSheet("font-weight: bold; padding: 8px 18px;")
        self.calibrate_btn.clicked.connect(self.calibrate_requested.emit)
        row = QHBoxLayout()
        row.addWidget(self.calibrate_btn)
        row.addWidget(self.state, 1)
        self.how = _text(HOW)
        self._page("Step 1: calibrate your screens", [_text(WHY), self.how, row, _text(AGAIN)])

        tour = []
        for name, what in TOUR:
            row = QHBoxLayout()
            b = QPushButton(name)
            b.setFixedWidth(110)
            b.setToolTip("Open the %s tab behind this guide" % name)
            b.clicked.connect(lambda _c=False, n=name: self.show_tab.emit(n))
            row.addWidget(b, 0, Qt.AlignTop)
            row.addWidget(_text(what), 1)
            tour.append(row)
        self._page("Step 2: what does what", tour + [_text(TRAY)])

        row = QHBoxLayout()
        self.skip = QPushButton("Skip the guide")
        self.skip.setFlat(True)
        self.skip.clicked.connect(self.close)
        self.dots = QLabel()
        self.dots.setStyleSheet("color: #999;")
        self.back = QPushButton("Back")
        self.back.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        self.next = QPushButton()
        self.next.setDefault(True)
        self.next.clicked.connect(self._next)
        row.addWidget(self.skip)
        row.addStretch(1)
        row.addWidget(self.dots)
        row.addSpacing(12)
        row.addWidget(self.back)
        row.addWidget(self.next)
        v.addLayout(row)
        self.go(0)

    def _page(self, title, parts):
        page = QWidget()
        v = QVBoxLayout(page)
        for part in parts:
            v.addLayout(part) if isinstance(part, QHBoxLayout) else v.addWidget(part)
        v.addStretch(1)
        self.titles.append(title)
        self.pages.addWidget(page)

    def go(self, index):
        index = max(0, min(self.pages.count() - 1, index))
        last = index == self.pages.count() - 1
        self.pages.setCurrentIndex(index)
        self.title.setText(self.titles[index])
        self.dots.setText("%d of %d" % (index + 1, self.pages.count()))
        self.back.setEnabled(index > 0)
        self.next.setText("Finish" if last else "Next")
        self.skip.setVisible(not last)
        self.refresh()

    def _next(self):
        if self.pages.currentIndex() == self.pages.count() - 1:
            self.close()
        else:
            self.go(self.pages.currentIndex() + 1)

    def refresh(self):
        """Show whether the screens are calibrated (call again after a calibration)."""
        count, profile = self.get_state()
        if count < 2:
            self.state.setText(ONE_SCREEN)
        elif profile:
            self.state.setText("<span style='color:#5cb85c'><b>Done.</b></span> These %d screens are calibrated "
                               "(profile '%s'). You can adjust it now or move on." % (count, profile))
        else:
            self.state.setText("<span style='color:#f0ad4e'><b>Not calibrated yet.</b></span> "
                               "%d screens found." % count)
        self.calibrate_btn.setEnabled(count >= 2)
        self.calibrate_btn.setText("Calibrate again" if profile and count >= 2 else "Calibrate now")
        self.how.setVisible(count >= 2)

    def closeEvent(self, e):
        self.finished_guide.emit()
        super().closeEvent(e)
