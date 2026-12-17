"""One look for the whole app: a dark palette, roomier tabs, grouped settings as cards, clear buttons."""
import os

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen, QPixmap

from ..core import paths

ACCENT = "#ffaa3c"
BG, PANEL, FIELD, LINE, TEXT, DIM = "#16181d", "#1e2128", "#262a33", "#343946", "#e8e8ea", "#9aa0ab"

QSS = """
QMainWindow, QDialog { background: %(BG)s; }
QToolTip { background: %(FIELD)s; color: %(TEXT)s; border: 1px solid %(LINE)s; padding: 4px 6px; }

QTabWidget::pane { border: none; border-top: 1px solid %(LINE)s; }
QTabBar::tab { background: transparent; color: %(DIM)s; padding: 9px 18px; margin-right: 2px; font-weight: 600;
               border: none; border-bottom: 3px solid transparent; }
QTabBar::tab:hover { color: %(TEXT)s; }
QTabBar::tab:selected { color: %(TEXT)s; border-bottom: 3px solid %(ACCENT)s; }

QGroupBox { background: %(PANEL)s; border: 1px solid %(LINE)s; border-radius: 8px; margin-top: 22px;
            padding: 12px 12px 10px 12px; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 4px; top: 2px; padding: 0 2px;
                   color: %(ACCENT)s; font-weight: 600; background: transparent; }

QPushButton { background: %(FIELD)s; color: %(TEXT)s; border: 1px solid %(LINE)s; border-radius: 6px;
              padding: 6px 14px; }
QPushButton:hover { background: #2f3440; border-color: #4a5162; }
QPushButton:pressed { background: #23262e; }
QPushButton:disabled { color: #666b76; background: #1f2229; border-color: #2a2e38; }
QPushButton:default { border-color: %(ACCENT)s; }
QPushButton:flat { background: transparent; border: none; color: %(DIM)s; padding: 4px 10px; }
QPushButton:flat:hover { color: %(ACCENT)s; }

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit { background: %(FIELD)s; color: %(TEXT)s;
    border: 1px solid %(LINE)s; border-radius: 6px; padding: 5px 8px; min-height: 18px;
    selection-background-color: %(ACCENT)s; selection-color: #16181d; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus { border-color: %(ACCENT)s; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: %(FIELD)s; color: %(TEXT)s; border: 1px solid %(LINE)s;
    selection-background-color: #3a4050; selection-color: %(TEXT)s; outline: none; }

QCheckBox, QRadioButton { spacing: 8px; padding: 2px 0; }
QCheckBox::indicator, QRadioButton::indicator { width: 15px; height: 15px; border: 1px solid #5a6172;
    background: %(FIELD)s; border-radius: 4px; }
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: %(ACCENT)s; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked { background: %(ACCENT)s; border-color: %(ACCENT)s; }
QCheckBox::indicator:checked { image: url("%(TICK)s"); }
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { border-color: #343946; background: #1f2229; }

QListWidget, QTableWidget, QTreeWidget { background: %(PANEL)s; border: 1px solid %(LINE)s; border-radius: 8px;
    alternate-background-color: #22252d; }
QHeaderView::section { background: %(PANEL)s; color: %(DIM)s; border: none; border-bottom: 1px solid %(LINE)s;
    padding: 6px 8px; font-weight: 600; }
QTableWidget { gridline-color: #2a2e38; }

QScrollBar:vertical { background: transparent; width: 11px; margin: 2px; }
QScrollBar::handle:vertical { background: #3c4250; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #505768; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 2px; }
QScrollBar::handle:horizontal { background: #3c4250; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QStatusBar { background: %(BG)s; color: %(DIM)s; border-top: 1px solid %(LINE)s; }
QStatusBar::item { border: none; }
QMenu { background: %(FIELD)s; color: %(TEXT)s; border: 1px solid %(LINE)s; padding: 4px; }
QMenu::item { padding: 6px 22px; border-radius: 4px; }
QMenu::item:selected { background: #3a4050; }
QMenu::separator { height: 1px; background: %(LINE)s; margin: 4px 8px; }
QSlider::groove:horizontal { height: 4px; background: %(LINE)s; border-radius: 2px; }
QSlider::handle:horizontal { background: %(ACCENT)s; width: 14px; margin: -6px 0; border-radius: 7px; }
QProgressBar { background: %(FIELD)s; border: 1px solid %(LINE)s; border-radius: 6px; text-align: center; }
QProgressBar::chunk { background: %(ACCENT)s; border-radius: 5px; }
""" 
_NAMES = {"ACCENT": ACCENT, "BG": BG, "PANEL": PANEL, "FIELD": FIELD, "LINE": LINE, "TEXT": TEXT, "DIM": DIM}


def palette():
    p = QPalette()
    for role, colour in ((QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, PANEL),
                         (QPalette.AlternateBase, "#22252d"), (QPalette.Text, TEXT), (QPalette.Button, FIELD),
                         (QPalette.ButtonText, TEXT), (QPalette.ToolTipBase, FIELD), (QPalette.ToolTipText, TEXT),
                         (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, "#16181d"),
                         (QPalette.PlaceholderText, "#737986"), (QPalette.Link, ACCENT), (QPalette.BrightText, "#ffffff")):
        p.setColor(role, QColor(colour))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor("#666b76"))
    return p


def _tick_file():
    """A small tick image for ticked boxes (style sheets can only take one from a file)."""
    path = os.path.join(paths.sub_dir("cache"), "tick.png")
    if not os.path.isfile(path):
        pm = QPixmap(30, 30)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor("#16181d"), 4.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(7, 15.5), QPointF(12.5, 21), QPointF(23, 9.5)])
        p.end()
        pm.save(path, "PNG")
    return path.replace("\\", "/")


def apply(app):
    """Give the application DeskSpan's look (the same in Windows' light and dark modes)."""
    app.setStyle("Fusion")
    app.setPalette(palette())
    app.setStyleSheet(QSS % dict(_NAMES, TICK=_tick_file()))
