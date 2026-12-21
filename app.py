"""The running app: overlay window, tray icon, picker panel, control socket."""

import signal
import sys
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QPoint, QRect, QSize, QSocketNotifier, Qt, QTimer, pyqtSignal
from PyQt6.QtDBus import QDBus, QDBusConnection, QDBusMessage
from PyQt6.QtGui import QAction, QGuiApplication, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtNetwork import QLocalServer
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

import assets
import x11
from config import APP, HERE, ConfigError

EDGE = 24  # px; see Controller.left_window
STILL = 0.1  # seconds
ICON = str(HERE / "examples" / "crosshair.png")


class Overlay(QWidget):
    """Click-through window over all screens that paints one image."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         # Unmanaged: no focus, no taskbar entry, and KWin
                         # stacks it above fullscreen windows.
                         | Qt.WindowType.X11BypassWindowManagerHint)
        self.setWindowTitle(APP)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.image = None
        self.hotspot = QPoint()
        self.spot = QRect()
        self.cover_screens()
        QGuiApplication.primaryScreen().virtualGeometryChanged.connect(self.cover_screens)

    def cover_screens(self):
        self.setGeometry(QGuiApplication.primaryScreen().virtualGeometry())

    def set_image(self, image, hotspot=None):
        self.image = image
        if image:
            self.hotspot = QPoint(*(hotspot or (image.width() // 2, image.height() // 2)))
        self.update(self.spot)
        self.spot = QRect()

    def move_cursor(self, x, y):
        top_left = QPoint(x, y) - self.hotspot - self.pos()
        if self.spot.isEmpty() or top_left != self.spot.topLeft():
            old, self.spot = self.spot, QRect(top_left, self.image.size())
            self.update(old)
            self.update(self.spot)
        if not self.isVisible():
            self.show()

    def paintEvent(self, event):
        if self.image and not self.spot.isEmpty():
            QPainter(self).drawImage(self.spot.topLeft(), self.image)


class DragLock:
    """Holds the cursor where a right-drag began, as Roblox does.

    Roblox locks the pointer while right-dragging, but XWayland keeps reporting
    a drifting position. It stays wrong after release, and jumps back to where
    the drag began only once the mouse moves again.
    """

    NEAR = 24  # px from the start that counts as having jumped back
    GIVE_UP = 0.1  # seconds of movement without that: it was never locked

    def __init__(self):
        self.reset()

    def reset(self):
        self.pin = self.released = self.moved_at = None
        self.held = False

    def update(self, pos, over, held, now):
        """The position to draw at."""
        pressed, self.held = held and not self.held, held
        if pressed and over and self.pin is None:
            self.pin = pos
        if self.pin is None:
            return pos
        if held:
            self.released = self.moved_at = None
            return self.pin
        if self.released is None:
            self.released = pos
        if pos != self.released and self.moved_at is None:
            self.moved_at = now
        if self.moved_at is not None:
            near = max(abs(pos[0] - self.pin[0]), abs(pos[1] - self.pin[1])) <= self.NEAR
            if near or now - self.moved_at > self.GIVE_UP:
                self.pin = self.released = self.moved_at = None
                return pos
        return self.pin


class Controller(QObject):
    """Decides when the overlay shows, and where."""

    changed = pyqtSignal()
    _fetched = pyqtSignal(str, object)  # cursor name, AssetError or None

    def __init__(self, config):
        super().__init__()
        self.config = config
        self.enabled = True
        self.status = ""
        self.tray = None
        self.overlay = Overlay()
        self.focus = x11.Focus()
        self.focus.skip_close_animation(int(self.overlay.winId()))
        self.drag = DragLock()
        self.locked = False  # holding the real pointer still
        self.last_pos = None
        self.last_move = 0.0
        self.hotkey = (self.focus.parse_hotkey(config.hotkey)
                       if config.hotkey else (None, 0))
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.poll)
        self.notifier = QSocketNotifier(self.focus.fileno(), QSocketNotifier.Type.Read)
        self.notifier.activated.connect(self.on_events)
        self._fetched.connect(self.on_fetched)
        self.on_focus()

    # --- cursors ---

    def load_all(self):
        for cursor in self.config.cursors.values():
            if cursor.asset_id and not assets.cached(cursor.asset_id):
                self.fetch(cursor)
        self.use_selected()

    def image_path(self, cursor):
        return assets.cached(cursor.asset_id) if cursor.asset_id else cursor.image

    def use_selected(self):
        cursor = self.config.cursors.get(self.config.selected)
        path = cursor and self.image_path(cursor)
        image = QImage(str(path)) if path else QImage()
        if image.isNull():
            self.overlay.set_image(None)
            if cursor and not cursor.asset_id:
                self.status = "Can't read image"
        else:
            image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(1)
            self.overlay.set_image(image, cursor.hotspot)
        self.update_timer()
        self.changed.emit()

    def select(self, name):
        self.status = ""
        self.save(self.config.set, "selected", name)
        self.use_selected()

    def add(self, text):
        """Add a cursor from an asset ID or an image path, and select it."""
        text = text.strip().removeprefix("rbxassetid://")
        if text.isascii() and text.isdigit() and int(text):
            name, value = text, int(text)
        else:
            path = Path(text.removeprefix("file://")).expanduser()
            if not path.is_absolute() or QImage(str(path)).isNull():
                self.status = "Not an asset ID or image"
                self.changed.emit()
                return
            name, value = path.stem, str(path)
        base, n = name, 2
        while name in self.config.cursors:
            old = self.config.cursors[name]
            if value in (old.asset_id, str(old.image)):
                break
            name, n = f"{base} {n}", n + 1
        else:
            self.save(self.config.add_cursor, name, value)
        self.select(name)
        cursor = self.config.cursors.get(name)
        if cursor and cursor.asset_id and not assets.cached(cursor.asset_id):
            self.fetch(cursor)

    def remove(self, name):
        self.save(self.config.remove_cursor, name)
        if name == self.config.selected and self.config.cursors:
            self.select(next(iter(self.config.cursors)))
        else:
            self.use_selected()

    def save(self, change, *args):
        try:
            change(*args)
        except (ConfigError, OSError) as exc:
            print(f"{APP}: {exc}", file=sys.stderr)
            self.status = "Can't save config"

    def fetch(self, cursor):
        self.status = "Downloading…"
        self.changed.emit()
        key = self.config.api_key

        def work():
            error = None
            try:
                assets.fetch(cursor.asset_id, key)
            except assets.AssetError as exc:
                error = exc
            except Exception as exc:
                print(f"{APP}: {cursor.name}: {exc!r}", file=sys.stderr)
                error = assets.AssetError("Download failed")
            self._fetched.emit(cursor.name, error)

        threading.Thread(target=work, daemon=True).start()

    def on_fetched(self, name, error):
        self.status = f"{name}: {error}" if error else ""
        if error:
            print(f"{APP}: {self.status}", file=sys.stderr)
        self.use_selected()

    # --- showing and hiding ---

    def on_events(self):
        try:
            events = list(self.focus.drain())
        except x11.error.ConnectionClosedError:
            QApplication.quit()
            return
        if "hotkey" in events:
            self.toggle()
        if "focus" in events:
            self.on_focus()
        elif "geometry" in events and self.focus.target:
            self.focus.refresh_geometry()
            self.update_timer()

    def on_focus(self):
        window = self.focus.active_window()
        if window and not window.matches(self.config.match):
            window = None
        self.focus.set_target(window, *self.hotkey)
        self.update_timer()

    def toggle(self):
        self.enabled = not self.enabled
        self.update_timer()
        self.changed.emit()

    def update_timer(self):
        """Poll at the refresh rate, and only while there is work to do."""
        if self.enabled and self.focus.target and self.overlay.image:
            self.timer.start(self.interval())
            self.poll()
        else:
            self.timer.stop()
            self.drag.reset()
            self.locked = False
            self.hide()

    def interval(self):
        pointer = self.focus.pointer()
        screen = pointer and QGuiApplication.screenAt(QPoint(*pointer[0]))
        screen = screen or QGuiApplication.primaryScreen()
        return max(1, int(1000 / (screen.refreshRate() or 60)))

    def poll(self):
        pointer = self.focus.pointer()
        if pointer is None:
            self.hide()
            return
        real, over, right_held = pointer
        now = time.monotonic()
        pos = real
        if self.config.lock_on_right_drag:
            pos = self.drag.update(real, over, right_held, now)
        was_locked = self.locked
        self.locked = (self.config.lock_real_cursor and right_held
                       and self.drag.pin is not None)
        if self.locked or was_locked:
            # Hidden first: XWayland ignores warps while the cursor shows.
            self.focus.hide_system_cursor(True)
            if real != self.drag.pin and self.drag.pin is not None:
                self.focus.warp(*self.drag.pin)
        if pos != self.last_pos:
            self.last_pos, self.last_move = pos, now
        if self.drag.pin is None and (not over or self.left_window(pos)):
            self.hide()
            return
        self.overlay.move_cursor(*pos)
        self.focus.hide_system_cursor(self.config.hide_real_cursor or self.locked)

    def left_window(self, pos):
        """Guess whether the pointer has moved off Sober onto a Wayland surface.

        XWayland isn't told where the pointer goes then, and keeps reporting
        the last spot inside Sober. So treat a pointer that stopped right by
        an edge as gone, if there is any screen past that edge to go to.
        """
        if time.monotonic() - self.last_move < STILL:
            return False
        window = QRect(QPoint(*self.focus.origin), QSize(*self.focus.size))
        around = [QPoint(*pos) + QPoint(*step) for step in
                  ((EDGE, 0), (-EDGE, 0), (0, EDGE), (0, -EDGE))]
        return any(not window.contains(p) and QGuiApplication.screenAt(p) for p in around)

    def hide(self):
        if self.overlay.isVisible():
            self.overlay.hide()
        self.focus.hide_system_cursor(False)


class Panel(QWidget):
    """The small window behind the tray icon."""

    def __init__(self, controller, warning):
        super().__init__(None, Qt.WindowType.Dialog)
        self.controller = controller
        self.setWindowTitle("Sober Cursor")
        self.setWindowIcon(QIcon(ICON))

        self.enabled = QCheckBox("Overlay")
        self.enabled.clicked.connect(controller.toggle)
        self.hide_real = QCheckBox("Hide real cursor")
        self.hide_real.clicked.connect(
            lambda on: controller.save(controller.config.set, "hide_real_cursor", on))

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setIconSize(QSize(48, 48))
        self.list.setGridSize(QSize(88, 80))
        self.list.itemClicked.connect(lambda item: controller.select(item.text()))

        self.entry = QLineEdit(placeholderText="Asset ID or PNG path")
        self.entry.returnPressed.connect(self.add)
        add = QPushButton("Add", clicked=self.add)
        self.remove = QPushButton("Remove", clicked=self.remove_selected)
        self.key = QPushButton("API key…", clicked=self.ask_key)
        self.status = QLabel(wordWrap=True)

        layout = QVBoxLayout(self)
        if warning:
            layout.addWidget(QLabel(warning, wordWrap=True))
        for row in ((self.enabled, self.hide_real), (self.list,),
                    (self.entry, add), (self.remove, self.key)):
            line = QHBoxLayout()
            for widget in row:
                line.addWidget(widget)
            layout.addLayout(line)
        layout.addWidget(self.status)
        self.resize(320, 360)
        controller.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        c = self.controller
        self.enabled.setChecked(c.enabled)
        self.hide_real.setChecked(c.config.hide_real_cursor)
        self.remove.setEnabled(len(c.config.cursors) > 1)
        self.status.setText(c.status)
        self.list.clear()
        for cursor in c.config.cursors.values():
            path = c.image_path(cursor)
            pixmap = QPixmap(str(path)) if path else QPixmap()
            if pixmap.width() > 48 or pixmap.height() > 48:
                pixmap = pixmap.scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            icon = QIcon.fromTheme("image-missing") if pixmap.isNull() else QIcon(pixmap)
            item = QListWidgetItem(icon, cursor.name)
            self.list.addItem(item)
            if cursor.name == c.config.selected:
                self.list.setCurrentItem(item)

    def add(self):
        if self.entry.text().strip():
            self.controller.add(self.entry.text())
            self.entry.clear()

    def remove_selected(self):
        self.controller.remove(self.controller.config.selected)

    def ask_key(self):
        key, ok = QInputDialog.getText(
            self, "API key", "Open Cloud key (legacy-asset:manage)",
            QLineEdit.EchoMode.Password)
        if ok:
            self.controller.save(self.controller.config.set, "api_key", key.strip())
            self.controller.status = ""
            self.controller.load_all()

    def toggle_visible(self):
        if self.isVisible():
            self.hide()
            return
        # The tray doesn't say where it is, so open by the usual corner.
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 12, area.bottom() - self.height() - 48)
        self.show()
        self.raise_()
        self.activateWindow()


class Tray(QSystemTrayIcon):
    def __init__(self, controller, panel):
        super().__init__()
        self.controller = controller
        pixmap = QPixmap(ICON)
        self.on_icon = QIcon(pixmap)
        self.off_icon = QIcon(self.on_icon.pixmap(pixmap.size(), QIcon.Mode.Disabled))
        self.menu = QMenu()
        self.enabled = QAction("Overlay", self.menu, checkable=True)
        self.enabled.triggered.connect(controller.toggle)
        self.menu.addAction(self.enabled)
        self.menu.addAction("Cursors…", panel.toggle_visible)
        self.menu.addSeparator()
        self.menu.addAction("Quit", QApplication.quit)
        self.setContextMenu(self.menu)
        self.activated.connect(
            lambda reason: reason == self.ActivationReason.Trigger and panel.toggle_visible())
        controller.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        on = self.controller.enabled
        self.enabled.setChecked(on)
        self.setIcon(self.on_icon if on else self.off_icon)
        self.setToolTip(f"Sober Cursor: {'on' if on else 'off'}")


def tray_ready():
    name = "org.kde.StatusNotifierWatcher"
    ask = QDBusMessage.createMethodCall(
        name, "/StatusNotifierWatcher", "org.freedesktop.DBus.Properties", "Get")
    ask.setArguments([name, "IsStatusNotifierHostRegistered"])
    reply = QDBusConnection.sessionBus().call(ask, QDBus.CallMode.Block, 500)
    return reply.arguments() == [True]


def show_tray(controller, panel, tries=60):
    """Show the tray icon once Plasma's tray is up.

    At login we can start before it. Qt checks for the tray only once, so
    creating the icon too early would lose it for good.
    """
    if tries and not tray_ready():
        QTimer.singleShot(500, lambda: show_tray(controller, panel, tries - 1))
        return
    controller.tray = Tray(controller, panel)
    controller.tray.show()


def listen(path, commands):
    """Serve one-word commands from `sober-cursor --toggle` and friends."""
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def on_connection():
        while conn := server.nextPendingConnection():
            def on_read(conn=conn):
                if action := commands.get(bytes(conn.readAll()).decode(errors="replace")):
                    action()
            conn.readyRead.connect(on_read)
            conn.disconnected.connect(conn.deleteLater)
            if conn.bytesAvailable():
                on_read()

    server.newConnection.connect(on_connection)
    QLocalServer.removeServer(str(path))  # left over from a crash
    if not server.listen(str(path)):
        print(f"Warning: --toggle won't work: {server.errorString()}", file=sys.stderr)
    return server


def run(config, socket_path, warning):
    app = QApplication([APP])
    app.setQuitOnLastWindowClosed(False)
    app.setDesktopFileName(APP)
    controller = Controller(config)
    panel = Panel(controller, warning)
    show_tray(controller, panel)
    controller.load_all()
    server = listen(socket_path, {
        "toggle": controller.toggle, "show": panel.toggle_visible, "quit": app.quit})
    # Default handler ends the process at once; X restores the real cursor.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    print(f"Running. Toggle: {config.hotkey or '--toggle'}", flush=True)
    code = app.exec()
    server.close()
    if controller.tray:
        controller.tray.hide()
    return code
