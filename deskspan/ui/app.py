"""Main window, tray icon, rotation timer and the mouse helper's lifecycle.

DeskSpan runs as one app with a tray (menu bar) icon. Closing the window keeps it
running there so rotation and the mouse fix keep working; Quit stops everything.
A second launch just brings the running one to the front.
"""
import datetime
import sys
import time

from PySide6.QtCore import Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QMainWindow, QMenu, QMessageBox, QProgressDialog, QPushButton,
                               QSystemTrayIcon, QTabWidget)

from .. import APP_NAME, __version__
from ..core import library, manager, mouse, paths, rotation, updater, wallhaven
from .browse import BrowseTab
from .common import app_icon, start_job
from .create_tab import CreateTab
from .library_tab import LibraryTab
from .monitors_tab import MonitorsTab
from .mouse_tab import MouseTab
from .desktop_tab import DesktopTab
from .welcome import WelcomeDialog
from . import style
from .rotation_tab import RotationTab

SERVER_NAME = "DeskSpan-single-instance"
CHECK_SECONDS = 20
UPDATE_FIRST_CHECK_SECONDS = 15


class MainWindow(QMainWindow):
    def __init__(self, start_hidden=False):
        super().__init__()
        self.setWindowTitle("%s %s" % (APP_NAME, __version__))
        self.setWindowIcon(app_icon())
        self.resize(1140, 800)
        self.settings = paths.load_settings()
        self._quitting = False
        self._rotating = False
        self.next_due = None
        self._last_source = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self._migrate_scheduled_task()

        self.monitors = MonitorsTab(self.settings)
        self.create = CreateTab(self.settings)
        self.library = LibraryTab(self.settings, lambda: self.monitors.layout_)
        self.browse = BrowseTab(lambda: self.monitors.layout_, self.settings)
        self.rotation = RotationTab(self.settings)
        self.mouse = MouseTab(self.settings)
        self.desktop = DesktopTab(lambda: getattr(self.monitors, "layout_", None), self.settings)

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        for widget, text in ((self.library, "Library"), (self.create, "Create"), (self.browse, "Find images"),
                             (self.rotation, "Rotation"), (self.monitors, "Monitors"), (self.mouse, "Mouse"),
                             (self.desktop, "Desktop")):
            self.tabs.addTab(widget, text)
        self.tabs.currentChanged.connect(self._tab_changed)

        for tab in (self.monitors, self.create, self.library, self.desktop):
            tab.message.connect(lambda text: self.statusBar().showMessage(text, 8000))
        self.monitors.layout_changed.connect(self._layout_changed)
        self.browse.picked.connect(self._wallhaven_picked)
        self.create.saved.connect(self._set_saved)
        self.library.edit_requested.connect(self._edit_set)
        self.library.changed.connect(self._library_changed)
        self.rotation.settings_changed.connect(self._rotation_settings_changed)
        self.mouse.changed.connect(self._mouse_changed)

        self._build_tray()
        self._build_update_button()
        self.monitors.detect(initial=True)
        self.library.refresh()

        # watch for monitors being plugged, unplugged or rearranged
        self._screens_timer = QTimer(self, singleShot=True, interval=1500, timeout=self._screens_changed)
        app = QGuiApplication.instance()
        app.screenAdded.connect(lambda *_: self._screens_timer.start())
        app.screenRemoved.connect(lambda *_: self._screens_timer.start())
        for s in app.screens():
            s.geometryChanged.connect(lambda *_: self._screens_timer.start())

        self.check_timer = QTimer(self, interval=CHECK_SECONDS * 1000, timeout=self._rotation_tick)
        self.check_timer.start()
        self._rotation_settings_changed(first=True)
        self._mouse_changed()
        manager.refresh_startup()

        # look for a new release shortly after start, then once a day (check() skips if checked recently)
        self._update_busy = False
        self._available = None
        self.update_timer = QTimer(self, interval=3600 * 1000, timeout=lambda: self.check_for_updates(manual=False))
        if self.settings.get("check_updates", True):
            QTimer.singleShot(UPDATE_FIRST_CHECK_SECONDS * 1000, lambda: self.check_for_updates(manual=False))
            self.update_timer.start()

        if not self.monitors.layout_.name:
            self.tabs.setCurrentWidget(self.monitors)
        elif not library.list_sets():
            self.tabs.setCurrentWidget(self.create)
        self.welcome = None
        if not start_hidden:
            self.show()
            if not self.settings.get("welcome_done"):
                QTimer.singleShot(400, self.show_guide)

    # ================================================================ tabs and layout
    def _tab_changed(self, _i):
        w = self.tabs.currentWidget()
        if w is self.library:
            self.library.refresh()
        elif w is self.browse:
            self.browse.first_show()
        elif w is self.desktop:
            self.desktop.refresh()
        elif w is self.rotation:
            self.rotation.refresh_sources()
            self._update_rotation_status()

    def _layout_changed(self):
        lay = self.monitors.layout_
        self.create.set_layout(lay)
        self.browse.layout_changed()
        self.mouse.set_layout(lay, self.monitors.calibrated())
        self.desktop.layout_changed()
        self._write_mouse_config()

    def _screens_changed(self):
        self.monitors.detect(initial=False)
        self.desktop.screens_changed()
        for s in QGuiApplication.instance().screens():
            try:
                s.geometryChanged.disconnect()
            except (RuntimeError, TypeError):
                pass
            s.geometryChanged.connect(lambda *_: self._screens_timer.start())

    # ================================================================ creating and editing
    def _wallhaven_picked(self, w):
        self.create.pick_wallhaven(w, self.browse.client_for(w.source))
        self.tabs.setCurrentWidget(self.create)

    def _edit_set(self, info):
        self.create.edit_set(info)
        self.tabs.setCurrentWidget(self.create)

    def _set_saved(self, _name, _applied):
        self.library.refresh()
        self._library_changed()

    def _library_changed(self):
        self.rotation.refresh_sources()
        self._update_tray()

    # ================================================================ rotation
    def _migrate_scheduled_task(self):
        """Versions before 0.2 rotated with a Windows scheduled task; rotation now runs inside the app."""
        if sys.platform != "win32":
            return
        try:
            minutes = rotation.interval_minutes()
        except Exception:
            return
        if minutes is not None:
            rotation.disable()
            rot = manager.rotation_settings(self.settings)
            rot.update(enabled=True, minutes=minutes or rot["minutes"], order="sequence")
            self.settings["rotation"] = rot
            paths.save_settings(self.settings)

    def _rotation_settings_changed(self, first=False):
        rot = manager.rotation_settings(self.settings)
        now = datetime.datetime.now()
        self._last_source = manager.active_source(rot, now)
        if rot["enabled"]:
            if first and rot["on_start"]:
                self.next_due = now
            elif first or self.next_due is None or self.next_due > now + datetime.timedelta(minutes=rot["minutes"]):
                self.next_due = now + datetime.timedelta(minutes=rot["minutes"])
        else:
            self.next_due = None
        self._update_rotation_status()
        self._update_tray()
        if first and self.next_due and self.next_due <= now:
            QTimer.singleShot(2000, self._rotation_tick)

    def _rotation_tick(self):
        rot = manager.rotation_settings(self.settings)
        if not rot["enabled"] or self._rotating:
            return
        now = datetime.datetime.now()
        source = manager.active_source(rot, now)
        if source != self._last_source or (self.next_due and now >= self.next_due):
            self._last_source = source
            self.next_wallpaper(automatic=True)

    def next_wallpaper(self, automatic=False):
        if self._rotating:
            return
        self._rotating = True
        settings, layout = dict(self.settings), self.monitors.layout_.copy()
        rot = manager.rotation_settings(self.settings)
        self.statusBar().showMessage("Changing wallpaper...")

        def work(_progress):
            return manager.next_wallpaper(settings, layout=layout)

        def done(result):
            self._rotating = False
            name, report = result
            fitted = (". %s." % library.FITTED_NOTE) if library.was_fitted(report) else ""
            self._after_change("Changed to '%s'%s" % (name, fitted))

        def failed(message):
            self._rotating = False
            self.statusBar().showMessage("Could not change the wallpaper: %s" % message, 15000)
            if automatic:
                self.next_due = datetime.datetime.now() + datetime.timedelta(minutes=max(5, min(rot["minutes"], 30)))
                self._update_rotation_status()
            elif self.isVisible():
                QMessageBox.warning(self, APP_NAME, "Could not change the wallpaper:\n%s" % message)
            else:
                self.tray.showMessage(APP_NAME, "Could not change the wallpaper: %s" % message)
        if rot["enabled"]:
            self.next_due = datetime.datetime.now() + datetime.timedelta(minutes=rot["minutes"])
        start_job(self.pool, work, done, failed)

    def previous_wallpaper(self):
        try:
            name, _ = library.previous()
        except Exception as e:
            self.statusBar().showMessage(str(e), 8000)
            return
        self._after_change("Back to '%s'" % name)

    def _after_change(self, text):
        self.statusBar().showMessage(text, 8000)
        self.library.refresh()
        self._library_changed()
        self._update_rotation_status()

    def _update_rotation_status(self):
        rot = manager.rotation_settings(self.settings)
        current = library.current_set()
        parts = ["On the desktop: <b>%s</b>." % current if current else "Nothing from DeskSpan on the desktop yet."]
        if rot["enabled"] and self.next_due:
            parts.append("Next change at %s, from %s." % (
                self.next_due.strftime("%H:%M"), library.source_label(manager.active_source(rot))))
            nr = manager.next_rule_time(rot)
            if nr:
                parts.append("Schedule switches at %s." % nr.strftime("%H:%M"))
        elif not rot["enabled"]:
            parts.append("Automatic changes are off.")
        self.rotation.set_status(" ".join(parts))

    # ================================================================ mouse
    def _write_mouse_config(self):
        opts = self.mouse.options()
        if opts["enabled"] and self.monitors.layout_.monitors:
            try:
                mouse.write_config(self.monitors.layout_, opts)
            except OSError as e:
                self.statusBar().showMessage("Could not update the mouse fix: %s" % e, 8000)

    def _mouse_changed(self):
        opts = self.mouse.options()
        if not mouse.supported():
            return
        if opts["enabled"]:
            self._write_mouse_config()
            mouse.start_helper()
        else:
            if self.monitors.layout_.monitors:
                mouse.write_config(self.monitors.layout_, opts)     # enabled false: a running helper exits
            mouse.stop_helper()
        self._update_tray()

    # ================================================================ updates
    # ================================================================ the guide
    def show_guide(self):
        """The first-open guide: calibration, then what each tab does. Also behind the Guide button."""
        if self.welcome is None:
            self.welcome = WelcomeDialog(
                lambda: (len(self.monitors.layout_.monitors), self.monitors.layout_.name), self)
            self.welcome.calibrate_requested.connect(self._guide_calibrate)
            self.welcome.show_tab.connect(self._guide_show_tab)
            self.welcome.finished_guide.connect(self._guide_done)
        self.show_window()
        self.welcome.go(0)
        self.welcome.show()
        self.welcome.raise_()
        self.welcome.activateWindow()

    def _guide_calibrate(self):
        self.tabs.setCurrentWidget(self.monitors)
        self.welcome.hide()                       # the calibration grid needs every screen
        self.monitors.calibrate()
        if self.monitors.session:
            self.monitors.session.finished.connect(self._guide_after_calibration)
        else:
            self._guide_after_calibration()

    def _guide_after_calibration(self, *_a):
        def back():
            self.welcome.refresh()
            self.welcome.show()
            self.welcome.raise_()
            self.welcome.activateWindow()
        QTimer.singleShot(200, back)              # after the Monitors tab has stored the result

    def _guide_show_tab(self, name):
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == name:
                self.tabs.setCurrentIndex(i)

    def _guide_done(self):
        if not self.settings.get("welcome_done"):
            self.settings["welcome_done"] = True
            paths.save_settings(self.settings)

    def _build_update_button(self):
        self.guide_btn = QPushButton("Guide")
        self.guide_btn.setFlat(True)
        self.guide_btn.setCursor(Qt.PointingHandCursor)
        self.guide_btn.setToolTip("How to calibrate your screens, and what each tab does")
        self.guide_btn.clicked.connect(self.show_guide)
        self.statusBar().addPermanentWidget(self.guide_btn)
        self.update_btn = QPushButton("Check for updates")
        self.update_btn.setFlat(True)
        self.update_btn.setCursor(Qt.PointingHandCursor)
        self.update_btn.setToolTip("You have %s %s. Look for a newer version on GitHub." % (APP_NAME, __version__))
        self.update_btn.clicked.connect(lambda: self.check_for_updates(manual=True))
        self.statusBar().addPermanentWidget(self.update_btn)

    def _set_update_label(self):
        if self._available:
            text = "Update to %s" % self._available.version
            self.update_btn.setStyleSheet("color: #ffaa3c; font-weight: bold;")
        else:
            text = "Check for updates"
            self.update_btn.setStyleSheet("")
        self.update_btn.setText(text)
        self.update_action.setText(text)

    def check_for_updates(self, manual=True):
        """Ask GitHub for a newer release. manual: the user asked, so always answer them."""
        if self._update_busy:
            return
        if self._available and manual:
            self._offer_update(self._available)
            return
        if not manual and time.time() - float(self.settings.get("update_checked_at") or 0) < updater.CHECK_EVERY_HOURS * 3600:
            return
        self._update_busy = True
        if manual:
            self.update_btn.setText("Checking...")

        def work(_progress):
            return updater.latest_release()

        def done(latest):
            self._update_busy = False
            self.settings["update_checked_at"] = time.time()
            paths.save_settings(self.settings)
            rel = latest if updater.is_newer(latest.version) else None
            self._available = rel
            self._set_update_label()
            if rel is None:
                if manual:
                    QMessageBox.information(self, APP_NAME, "You have the latest version (%s)." % __version__)
                return
            if manual:
                self._offer_update(rel)
            else:
                self.statusBar().showMessage("%s %s is available - click 'Update to %s'." % (APP_NAME, rel.version, rel.version), 20000)
                self.tray.showMessage(APP_NAME, "Version %s is available. Open DeskSpan and click 'Update to %s'."
                                      % (rel.version, rel.version))

        def failed(message):
            self._update_busy = False
            self._set_update_label()
            if manual:
                QMessageBox.warning(self, APP_NAME, "Could not check for updates:\n%s" % message)
        start_job(QThreadPool.globalInstance(), work, done, failed)

    def _offer_update(self, rel):
        self.show_window()
        notes = rel.notes.strip()
        if len(notes) > 1200:
            notes = notes[:1200].rsplit("\n", 1)[0] + "\n..."
        if not updater.can_self_install():
            if QMessageBox.question(self, APP_NAME, "%s %s is available (you have %s).\n\n%s\n\nOpen the download page?"
                                    % (APP_NAME, rel.version, __version__, notes)) == QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl(rel.page_url))
            return
        if QMessageBox.question(self, APP_NAME, "%s %s is available (you have %s).\n\n%s\n\n"
                                "Download and install it now? DeskSpan will restart."
                                % (APP_NAME, rel.version, __version__, notes)) != QMessageBox.Yes:
            return
        self._update_busy = True
        dlg = QProgressDialog(self)
        dlg.setLabelText("Downloading %s %s..." % (APP_NAME, rel.version))
        dlg.setCancelButton(None)
        dlg.setRange(0, 100)
        dlg.setWindowTitle(APP_NAME)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setValue(0)

        def progress(done_bytes, total):
            if total:
                dlg.setValue(int(done_bytes * 100 / total))

        def work(report):
            return updater.download(rel, progress=report)

        def done(path):
            dlg.setLabelText("Installing...")
            try:
                updater.install(path)
            except updater.UpdateError as e:
                dlg.close()
                self._update_busy = False
                QMessageBox.warning(self, APP_NAME, "Could not install the update:\n%s" % e)
                return
            dlg.close()
            self.quit()

        def failed(message):
            dlg.close()
            self._update_busy = False
            QMessageBox.warning(self, APP_NAME, "Could not download the update:\n%s" % message)
        start_job(QThreadPool.globalInstance(), work, done, failed, progress)

    # ================================================================ tray
    def _build_tray(self):
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu()
        menu.addAction("Open %s" % APP_NAME, self.show_window)
        menu.addSeparator()
        menu.addAction("Next wallpaper", self.next_wallpaper)
        menu.addAction("Previous wallpaper", self.previous_wallpaper)
        self.fav_action = menu.addAction("Favourite this wallpaper", self._toggle_current_favorite)
        self.source_action = menu.addAction("Open image source", self._open_current_source)
        menu.addSeparator()
        self.rot_action = QAction("Change automatically", menu, checkable=True)
        self.rot_action.toggled.connect(self._tray_rotation)
        menu.addAction(self.rot_action)
        self.mouse_action = QAction("Mouse fix", menu, checkable=True)
        self.mouse_action.toggled.connect(self._tray_mouse)
        menu.addAction(self.mouse_action)
        menu.addSeparator()
        self.update_action = menu.addAction("Check for updates", lambda: self.check_for_updates(manual=True))
        menu.addAction("Quit %s" % APP_NAME, self.quit)
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        menu.aboutToShow.connect(self._update_tray)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def _update_tray(self):
        current = library.load_set(library.current_set())
        self.fav_action.setEnabled(current is not None)
        self.fav_action.setText("Unfavourite this wallpaper" if current and current.favorite else "Favourite this wallpaper")
        self.source_action.setEnabled(bool(current and current.source_url))
        rot = manager.rotation_settings(self.settings)
        for action, value in ((self.rot_action, rot["enabled"]), (self.mouse_action, self.mouse.options()["enabled"])):
            action.blockSignals(True)
            action.setChecked(bool(value))
            action.blockSignals(False)
        self.mouse_action.setVisible(mouse.supported())
        self.tray.setToolTip("%s%s" % (APP_NAME, (" - " + current.name) if current else ""))

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) and sys.platform != "darwin":
            self.show_window()

    def _toggle_current_favorite(self):
        current = library.load_set(library.current_set())
        if current:
            library.update_set(current.name, favorite=not current.favorite)
            self.library.refresh()
            self._update_tray()

    def _open_current_source(self):
        current = library.load_set(library.current_set())
        if current and current.source_url:
            QDesktopServices.openUrl(QUrl(current.source_url))

    def _tray_rotation(self, on):
        self.rotation.enabled.setChecked(on)      # saves and re-arms through settings_changed

    def _tray_mouse(self, on):
        self.mouse.enabled.setChecked(on)

    def show_window(self):
        self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.raise_()
        self.activateWindow()

    # ================================================================ closing
    def closeEvent(self, e):
        if not self._quitting and self.settings.get("close_to_tray", True) and QSystemTrayIcon.isSystemTrayAvailable():
            e.ignore()
            self.hide()
            if not self.settings.get("tray_hint_shown"):
                self.tray.showMessage(APP_NAME, "DeskSpan keeps running here so rotation and the mouse fix keep "
                                                "working. Right-click the icon to quit.")
                self.settings["tray_hint_shown"] = True
                paths.save_settings(self.settings)
            return
        self._shutdown()
        super().closeEvent(e)
        QApplication.instance().quit()

    def quit(self):
        self._quitting = True
        self.close()

    def _shutdown(self):
        self.monitors.cancel_calibration()
        self.check_timer.stop()
        self.update_timer.stop()
        self.create.shutdown()
        self.browse.shutdown()
        self.desktop.shutdown()
        self.pool.waitForDone(5000)
        if mouse.supported():
            mouse.stop_helper()
        wallhaven.prune_thumbnails()
        self.tray.hide()


def _already_running():
    """Ask a running DeskSpan to show itself. True if there was one."""
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if sock.waitForConnected(500):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
        return True
    return False


def run(argv=None):
    argv = list(argv or [])
    if "--after-update" in argv:                 # started by the previous version: let it finish quitting
        i = argv.index("--after-update")
        pid = argv[i + 1] if i + 1 < len(argv) else None
        del argv[i:i + 2]
        updater.wait_for_exit(pid)
        if updater.can_self_install():
            updater.clean_after_update()
    start_hidden = "--tray" in argv
    app = QApplication.instance() or QApplication([sys.argv[0]] + argv)
    app.setApplicationName(APP_NAME)
    style.apply(app)
    app.setQuitOnLastWindowClosed(False)
    if _already_running():
        return 0
    server = QLocalServer()
    QLocalServer.removeServer(SERVER_NAME)       # a stale socket from a crash
    server.listen(SERVER_NAME)
    win = MainWindow(start_hidden=start_hidden and QSystemTrayIcon.isSystemTrayAvailable())

    def incoming():
        conn = server.nextPendingConnection()
        if conn:
            conn.readyRead.connect(lambda: (conn.readAll(), win.show_window()))
    server.newConnection.connect(incoming)
    return app.exec()
