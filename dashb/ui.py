import os
import sys
import logging
import logging.config
from pathlib import Path
from PySide6.QtWidgets import (
    QMainWindow,
    QSystemTrayIcon,
    QMenu,
    QApplication,
    QPlainTextEdit,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QFrame,
    QWidget,
    QCheckBox,
    QLineEdit,
    QMessageBox,
    QSpinBox,
)
from PySide6.QtGui import QIcon, QIntValidator, QGuiApplication
from PySide6.QtCore import QSettings, QProcess, QProcessEnvironment, QTimer, Qt, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from dashb.paths import app_root
from dashb import auth, startup
from dashb.server_constants import DEFAULT_MAX_CLIENTS, MAX_CLIENTS_LIMIT
from dashb.metric_report import REPORT_ENV, MetricReport
from dashb.ui_metrics import MetricsWindow
from dashb.theme import default_starter_theme_root, default_user_theme_root
from dashb.theme_install import install_starter_themes
from dashb.ui_themes import ThemesWindow

ICON_DIR = app_root() / "dashb" / "assets"


def _theme_icon_path() -> Path:
    """Pick the icon variant that stays legible against the current OS tray/title
    bar background: a light (near-white) glyph for a dark system theme, a dark
    glyph for a light one.
    """
    scheme = QGuiApplication.styleHints().colorScheme()
    name = "icon-dark.svg" if scheme == Qt.ColorScheme.Dark else "icon-light.svg"
    return ICON_DIR / name


SINGLE_INSTANCE_KEY = "dashb-gui-singleton"
SETTINGS_ORG = "4piu"
SETTINGS_APP = "Dashb"
# Builds before the org rename stored settings (including a plaintext Basic Auth
# password) under HKCU\Software\MyApp\Dashb.
LEGACY_SETTINGS_ORG = "MyApp"
# The server logs every websocket message at DEBUG; cap the in-window log so a
# tray app left running for weeks doesn't grow without bound.
MAX_LOG_LINES = 5000

# Set up logging
logging.config.dictConfig(
    {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {
                "format": "%(asctime)s %(filename)s(%(lineno)d) [%(levelname)s] %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S",
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "default",
            },
        },
        "loggers": {
            "": {
                "handlers": ["console"],
                "level": "DEBUG",
            },
        },
    }
)

logger = logging.getLogger(__name__)

logger.debug(sys.executable)
logger.debug(sys.version)


class MainWindow(QMainWindow):
    def __init__(self):
        super(MainWindow, self).__init__()

        # set window title and icon
        self.setWindowTitle("Dashb")
        self.setWindowIcon(QIcon(str(_theme_icon_path())))

        # Create a tray icon
        self.tray_icon = QSystemTrayIcon(self)
        self.tray_icon.setIcon(QIcon(str(_theme_icon_path())))
        self.tray_icon.setToolTip("Dashb")
        self.tray_icon.show()

        # Keep the tray icon legible if the user switches OS theme while the
        # app is running (e.g. Windows' scheduled light/dark switch).
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._update_tray_icon)

        # tray menu
        self.tray_menu = QMenu()
        self.tray_icon.setContextMenu(self.tray_menu)
        quit_action = self.tray_menu.addAction("Quit")
        quit_action.triggered.connect(QApplication.quit)
        # click tray icon to show window
        self.tray_icon.activated.connect(
            lambda reason: reason == QSystemTrayIcon.ActivationReason.Trigger
            and self.show()
        )

        # Create a read-only text for showing server log
        self.text_log = QPlainTextEdit(self)
        self.text_log.setReadOnly(True)
        self.text_log.setMaximumBlockCount(MAX_LOG_LINES)

        # Create a button for start/stop the server
        self.btn_server_toggle = QPushButton("Start Server", self)
        self.btn_server_toggle.setCheckable(True)
        self.btn_server_toggle.clicked.connect(self.on_server_toggle)

        # Create a button for clearing the log
        self.button_clear_log = QPushButton("Clear Log", self)
        self.button_clear_log.clicked.connect(self.text_log.clear)

        self.settings_window = SettingsWindow()
        self.settings_window.server_settings_changed.connect(self.offer_restart)
        self.restart_pending = False

        # Create buttons for the themes and metrics windows
        self.themes_window = ThemesWindow(self.settings_window.settings, self)
        self.themes_window.updates_found.connect(self.on_theme_updates)
        self.tray_icon.messageClicked.connect(lambda: self._show_window(self.themes_window))
        self.button_themes = QPushButton("Themes", self)
        self.button_themes.clicked.connect(lambda: self._show_window(self.themes_window))
        self.metrics_window = MetricsWindow(self)
        self.button_metrics = QPushButton("Metrics", self)
        self.button_metrics.clicked.connect(lambda: self._show_window(self.metrics_window))

        # Create a button for opening settings
        self.button_settings = QPushButton("Settings", self)
        self.button_settings.clicked.connect(lambda: self.settings_window.show())

        # Create a button for quitting the application
        self.button_quit = QPushButton("Quit", self)
        self.button_quit.clicked.connect(QApplication.quit)

        # Give every button some breathing room instead of a wall of edge-to-edge text.
        central_widget = QWidget(self)
        central_widget.setStyleSheet("QPushButton { padding: 6px 14px; }")

        # Row 1: server lifecycle controls, with Settings pulled to the far side
        # so it doesn't compete for attention with the primary Start/Stop action.
        server_row = QHBoxLayout()
        server_row.setSpacing(8)
        server_row.addWidget(self.btn_server_toggle)
        server_row.addWidget(self.button_clear_log)
        server_row.addStretch()
        server_row.addWidget(self.button_settings)

        # Row 2: other windows, with Quit isolated on the far side so it isn't
        # adjacent to frequently-used buttons (avoids accidental clicks).
        theme_row = QHBoxLayout()
        theme_row.setSpacing(8)
        theme_row.addWidget(self.button_themes)
        theme_row.addWidget(self.button_metrics)
        theme_row.addStretch()
        theme_row.addWidget(self.button_quit)

        button_layout = QVBoxLayout()
        button_layout.setSpacing(8)
        button_layout.addLayout(server_row)
        button_layout.addLayout(theme_row)

        # Create a separator (horizontal line)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)

        # Main layout
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)
        main_layout.addLayout(button_layout)  # Add button layout to main layout
        main_layout.addWidget(separator)  # Add separator after the buttons
        main_layout.addWidget(self.text_log)  # Add the log area after the separator

        # Set the layout to the central widget
        central_widget.setLayout(main_layout)

        # Set the central widget to the QMainWindow
        self.setCentralWidget(central_widget)
        self.resize(560, 420)

        # Start the server
        self.btn_server_toggle.click()

    def start_server(self):
        """Start the server."""
        if (
            hasattr(self, "server_process")
            and self.server_process.state() != QProcess.NotRunning
        ):
            logger.warning("Server process is already running")
            return

        host = self.settings_window.settings.value("host", "0.0.0.0", type=str)
        port = self.settings_window.settings.value("port", 8080, type=int)
        max_clients = self.settings_window.settings.value(
            "max_clients", DEFAULT_MAX_CLIENTS, type=int
        )
        basic_auth = self.settings_window.settings.value("basic_auth", False, type=bool)
        username = (
            self.settings_window.settings.value("username", "", type=str)
            if basic_auth
            else ""
        )
        password_hash = (
            self.settings_window.settings.value("password_hash", "", type=str)
            if basic_auth
            else ""
        )

        # Run server.py in QProcess
        self.server_process = QProcess()
        self.server_process.setProgram(sys.executable)

        # pass config as environment vars to the server.py script
        env = QProcessEnvironment.systemEnvironment()
        env.insert("DASHB_HOST", host)
        env.insert("DASHB_PORT", str(port))
        env.insert("DASHB_MAX_CLIENTS", str(max_clients))
        env.insert("DASHB_USERNAME", username)
        env.insert("DASHB_PASSWORD_HASH", password_hash)
        env.insert(REPORT_ENV, "1")
        # Only turn the helper off here, so the variable still works when set by hand.
        if not self.settings_window.settings.value("sensor_helper", True, type=bool):
            env.insert("DASHB_SENSOR_HELPER", "0")
        self.server_process.setProcessEnvironment(env)

        self.server_process.setWorkingDirectory(str(app_root()))
        if getattr(sys, "frozen", False):
            # A packaged build has no `-m` to fall back on; the frozen exe
            # relaunches itself and dispatches on this flag (see dashb/entry.py).
            self.server_process.setArguments(["--server"])
        else:
            # Run as a module from source so imports resolve the same way.
            self.server_process.setArguments(["-m", "dashb", "--server"])

        # Standard output carries the metric report, standard error the log
        self.set_metric_report(None)
        self.server_process.readyReadStandardOutput.connect(self.on_server_output)
        self.server_process.readyReadStandardError.connect(
            lambda: self.log_message(
                self.server_process.readAllStandardError()
                .data()
                .decode(errors="replace")
            )
        )
        # Handle server process started and finished signals
        self.server_process.started.connect(self.on_server_started)
        self.server_process.finished.connect(self.on_server_stopped)

        logger.info(f"Starting server at {host}:{port}")
        self.server_process.start()

    def stop_server(self):
        """Stop the server."""
        if not hasattr(self, "server_process"):
            logger.warning("Server process not found")
            return
        if self.server_process.state() == QProcess.NotRunning:
            logger.warning("Server process is not running")
            return

        if os.name == "nt":
            # On Windows, simply kill the process with no mercy. See https://doc.qt.io/qt-6/qprocess.html#terminate
            self.server_process.kill()
            logger.warning("Server process killed")
            return

        # Attempt to terminate the process
        logger.info("Terminating server process")
        self.server_process.terminate()

        # Use a QTimer to kill the process after 3 seconds if it doesn't terminate
        self.server_kill_timer = QTimer(self)
        self.server_kill_timer.setSingleShot(True)

        self.server_kill_timer.timeout.connect(self.kill_server)
        self.server_kill_timer.start(3000)

    def kill_server(self):
        if self.server_process.state() != QProcess.NotRunning:
            logger.warning("Killing server process")
            self.server_process.kill()

    def on_server_output(self):
        self.server_process.setReadChannel(QProcess.ProcessChannel.StandardOutput)
        while self.server_process.canReadLine():
            line = self.server_process.readLine().data().decode(errors="replace")
            report = MetricReport.from_line(line)
            if report:
                self.set_metric_report(report)
            else:
                self.log_message(line)

    def set_metric_report(self, report: MetricReport | None):
        self.themes_window.set_report(report)
        self.metrics_window.set_report(report)

    def offer_restart(self):
        """Server settings only apply when it starts."""
        if not self.btn_server_toggle.isChecked():
            return
        answer = QMessageBox.question(
            self,
            "Restart Server",
            "The new settings apply when the server restarts. Restart it now?\n\n"
            "Open dashboards reconnect by themselves.",
        )
        # It may have stopped while the question was open.
        if (
            answer == QMessageBox.StandardButton.Yes
            and self.btn_server_toggle.isEnabled()
            and self.btn_server_toggle.isChecked()
        ):
            self.restart_pending = True
            self.btn_server_toggle.click()

    def on_server_started(self):
        """Handle server started event."""
        self.btn_server_toggle.setText("Stop Server")
        self.btn_server_toggle.setEnabled(True)
        self.btn_server_toggle.setChecked(True)

    def on_server_stopped(self):
        """Handle server stopped event."""
        if hasattr(self, "server_kill_timer"):
            self.server_kill_timer.stop()
            self.server_kill_timer.deleteLater()

        self.btn_server_toggle.setText("Start Server")
        self.btn_server_toggle.setEnabled(True)
        self.btn_server_toggle.setChecked(False)
        if self.restart_pending:
            self.restart_pending = False
            # Not from inside the old process's signal: starting replaces that object.
            QTimer.singleShot(0, self.btn_server_toggle.click)

    def on_server_toggle(self):
        """Start or stop the server."""
        logger.debug(f"Switch checked: {self.btn_server_toggle.isChecked()}")
        if self.btn_server_toggle.isChecked():
            self.btn_server_toggle.setText("Starting...")
            self.btn_server_toggle.setEnabled(False)
            self.start_server()
        else:
            self.btn_server_toggle.setText("Stopping...")
            self.btn_server_toggle.setEnabled(False)
            self.stop_server()

    def _update_tray_icon(self):
        """Re-pick the tray icon variant after a live OS theme change."""
        icon = QIcon(str(_theme_icon_path()))
        self.tray_icon.setIcon(icon)
        self.setWindowIcon(icon)

    def on_theme_updates(self, names: list[str]):
        self.tray_icon.showMessage(
            "Theme updates available", ", ".join(names), self.windowIcon()
        )

    @staticmethod
    def _show_window(window: QWidget):
        window.show()
        window.raise_()
        window.activateWindow()

    # close to tray
    def closeEvent(self, event):
        event.ignore()
        self.settings_window.hide()
        self.themes_window.hide()
        self.metrics_window.hide()
        self.hide()

    def log_message(self, message: str):
        """Logs message to the text area."""
        message = message.rstrip()
        if not message:
            return
        logging.info(message)
        self.text_log.appendPlainText(message)


class SettingsWindow(QMainWindow):
    server_settings_changed = Signal()

    def __init__(self):
        super(SettingsWindow, self).__init__()

        # Set window title and icon
        self.setWindowTitle("Settings")
        self.setWindowIcon(QIcon(str(_theme_icon_path())))

        # Initialize QSettings
        _remove_legacy_settings()
        self.settings = QSettings(SETTINGS_ORG, SETTINGS_APP)

        # Create a QLineEdit with label for server host
        self.host_label = QLabel("Host:", self)
        self.host_input = QLineEdit(self)
        self.host_input.setFixedWidth(100)

        # Create a QLineEdit with label for server port
        self.port_label = QLabel("Port:", self)
        self.port_input = QLineEdit(self)
        self.port_input.setFixedWidth(50)
        self.port_input.setValidator(QIntValidator(1, 65535))  # 1-65535 numbers only

        # Create a spin box with label for the connected client limit
        self.max_clients_label = QLabel("Max clients:", self)
        self.max_clients_input = QSpinBox(self)
        self.max_clients_input.setRange(1, MAX_CLIENTS_LIMIT)
        self.max_clients_input.setToolTip(
            "How many dashboards can be open at once, across all devices."
        )

        # create a checkbox for Basic Auth
        self.basic_auth = QCheckBox("Basic Auth", self)
        self.basic_auth.toggled.connect(self.on_basic_auth_toggle)

        # Create a QLineEdit with label for username
        self.username_label = QLabel("Username:", self)
        self.username_input = QLineEdit(self)
        self.username_input.setFixedWidth(100)

        # Create a QLineEdit with label for password
        self.password_label = QLabel("Password:", self)
        self.password_input = QLineEdit(self)
        self.password_input.setFixedWidth(100)
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)

        # Create a check box for run on startup
        self.run_on_startup = QCheckBox("Run on startup", self)
        if not startup.is_supported():
            self.run_on_startup.setEnabled(False)
            self.run_on_startup.setToolTip(
                "Run on startup is currently supported only on Windows."
            )

        # Create a check box for the sensor helper
        self.sensor_helper = QCheckBox("Read protected sensors", self)
        self.sensor_helper.setToolTip(
            "CPU temperature, power and clock, and GPUs other than NVIDIA.\n"
            "Windows asks for permission each time the server starts."
        )
        if os.name != "nt":
            self.sensor_helper.setEnabled(False)

        # Create a button for canceling settings
        self.button_cancel = QPushButton("Cancel", self)
        self.button_cancel.clicked.connect(self.close)

        # Create a button for saving settings
        self.button_save = QPushButton("Save", self)
        self.button_save.clicked.connect(self.save_settings)

        # Create the form layout for the label and input
        port_settings_layout = QFormLayout()
        port_settings_layout.addRow(self.host_label, self.host_input)
        port_settings_layout.addRow(self.port_label, self.port_input)
        port_settings_layout.addRow(self.max_clients_label, self.max_clients_input)

        auth_settings_layout = QFormLayout()
        auth_settings_layout.addRow(self.username_label, self.username_input)
        auth_settings_layout.addRow(self.password_label, self.password_input)

        # Create the layout for buttons (Save and Cancel)
        button_layout = QHBoxLayout()
        button_layout.addStretch()  # Add spacer to push buttons to the right
        button_layout.addWidget(self.button_cancel)
        button_layout.addWidget(self.button_save)

        # Main layout
        main_layout = QVBoxLayout()
        main_layout.addLayout(port_settings_layout)
        main_layout.addWidget(self.basic_auth)
        main_layout.addLayout(auth_settings_layout)
        main_layout.addWidget(self.sensor_helper)
        main_layout.addWidget(self.run_on_startup)
        main_layout.addStretch()  # Add spacer to push buttons to the bottom
        main_layout.addLayout(button_layout)  # Add the button layout

        # Set the layout to the central widget
        central_widget = QWidget(self)
        central_widget.setLayout(main_layout)
        self.setCentralWidget(central_widget)

        self.refresh_startup_registration()

    def on_basic_auth_toggle(self, checked):
        """Toggle the username and password input fields."""
        self.username_input.setEnabled(checked)
        self.password_input.setEnabled(checked)

    def showEvent(self, event):
        # Always show what's actually stored, so edits abandoned via Cancel or
        # the close button (e.g. a typed but unsaved password) don't linger.
        self.load_settings()
        super().showEvent(event)

    def save_settings(self):
        """Save settings to persistent storage."""
        basic_auth = self.basic_auth.isChecked()
        username = self.username_input.text().strip()
        new_password = self.password_input.text()
        has_stored_password = auth.is_valid_hash(
            self.settings.value("password_hash", "", type=str)
        )
        if basic_auth and not username:
            QMessageBox.warning(self, "Basic Auth", "Enter a username.")
            return
        if basic_auth and not new_password and not has_stored_password:
            QMessageBox.warning(self, "Basic Auth", "Enter a password.")
            return

        try:
            startup.set_enabled(self.run_on_startup.isChecked())
        except (OSError, startup.StartupRegistrationError) as ex:
            QMessageBox.critical(
                self,
                "Startup Setting Failed",
                f"Dashb could not update the Windows startup setting:\n\n{ex}",
            )
            return

        before = self._server_settings()
        self.settings.setValue("host", self.host_input.text())
        self.settings.setValue("port", self.port_input.text())
        self.settings.setValue("max_clients", self.max_clients_input.value())
        self.settings.setValue("sensor_helper", self.sensor_helper.isChecked())
        self.settings.setValue("basic_auth", basic_auth)
        self.settings.setValue("username", username)
        if new_password:
            # Only a salted hash is stored; the password itself is never saved.
            self.settings.setValue("password_hash", auth.hash_password(new_password))
        self.close()
        if self._server_settings() != before:
            self.server_settings_changed.emit()

    def _server_settings(self) -> list:
        """The stored settings that the server reads at start, for comparing."""
        defaults = {
            "host": "0.0.0.0",
            "port": 8080,
            "max_clients": DEFAULT_MAX_CLIENTS,
            "sensor_helper": True,
            "basic_auth": False,
            "username": "",
            "password_hash": "",
        }
        return [
            self.settings.value(key, default, type=type(default))
            for key, default in defaults.items()
        ]

    def load_settings(self):
        """Load settings from persistent storage into the form."""
        basic_auth = self.settings.value("basic_auth", False, type=bool)
        has_stored_password = auth.is_valid_hash(
            self.settings.value("password_hash", "", type=str)
        )

        self.host_input.setText(self.settings.value("host", "0.0.0.0", type=str))
        self.port_input.setText(self.settings.value("port", "8080", type=str))
        self.max_clients_input.setValue(
            self.settings.value("max_clients", DEFAULT_MAX_CLIENTS, type=int)
        )
        self.sensor_helper.setChecked(self.settings.value("sensor_helper", True, type=bool))
        self.basic_auth.setChecked(basic_auth)
        self.username_input.setText(self.settings.value("username", "", type=str))
        # The stored hash can't be shown; leave the field empty to keep it.
        self.password_input.clear()
        self.password_input.setPlaceholderText(
            "(unchanged)" if has_stored_password else ""
        )
        self.username_input.setEnabled(basic_auth)
        self.password_input.setEnabled(basic_auth)
        self.run_on_startup.setChecked(startup.is_enabled())

    def refresh_startup_registration(self):
        """Re-point an existing startup registration at this exe, in case the
        portable exe has been moved since it was registered."""
        if not (startup.is_supported() and startup.is_enabled()):
            return
        try:
            startup.set_enabled(True)
        except OSError as ex:
            logger.warning("Could not refresh Dashb startup registration: %s", ex)


def _remove_legacy_settings() -> None:
    """Delete settings left by builds that used the placeholder "MyApp" org,
    which included a plaintext Basic Auth password."""
    legacy = QSettings(LEGACY_SETTINGS_ORG, SETTINGS_APP)
    if legacy.allKeys():
        legacy.clear()
        legacy.sync()
    if os.name != "nt":
        return

    import winreg

    try:
        winreg.DeleteKey(
            winreg.HKEY_CURRENT_USER,
            rf"Software\{LEGACY_SETTINGS_ORG}\{SETTINGS_APP}",
        )
    except OSError:
        pass
    # Remove the parent too, but only if nothing else lives under "MyApp".
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, rf"Software\{LEGACY_SETTINGS_ORG}"
        ) as key:
            subkeys, values, _modified = winreg.QueryInfoKey(key)
        if subkeys == 0 and values == 0:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"Software\{LEGACY_SETTINGS_ORG}")
    except OSError:
        pass


def _notify_running_instance() -> bool:
    """Ping the single-instance server; True if another instance is running."""
    socket = QLocalSocket()
    socket.connectToServer(SINGLE_INSTANCE_KEY)
    connected = socket.waitForConnected(500)
    if connected:
        socket.disconnectFromServer()
    return connected


def _claim_single_instance() -> QLocalServer | None:
    """Claim the app-wide lock before starting any server/helper processes."""
    server = QLocalServer()
    if server.listen(SINGLE_INSTANCE_KEY):
        return server

    if _notify_running_instance():
        return None

    # The name was occupied but could not be contacted, so it is safe to clean
    # up a stale Unix socket. This is a no-op for Windows named pipes.
    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    server = QLocalServer()
    if server.listen(SINGLE_INSTANCE_KEY):
        return server

    # Close the remaining race where another launch claimed it after cleanup.
    if _notify_running_instance():
        return None
    raise RuntimeError(
        server.errorString() or "could not claim the single-instance lock"
    )


def _activate_window_for_later_launches(
    server: QLocalServer, window: "MainWindow"
) -> None:
    """Raise the existing window when a second Dashb launch pings it."""

    def _on_new_connection():
        connection = server.nextPendingConnection()
        if connection is not None:
            connection.disconnectFromServer()
            connection.deleteLater()
        window.show()
        window.raise_()
        window.activateWindow()

    server.newConnection.connect(_on_new_connection)
    # A second launch can connect in the short interval between claiming the
    # name and constructing MainWindow. Drain that already-queued activation.
    if server.hasPendingConnections():
        _on_new_connection()


def launch_application(args):
    app = QApplication()

    try:
        single_instance_server = _claim_single_instance()
    except RuntimeError as ex:
        QMessageBox.critical(None, "Dashb Could Not Start", str(ex))
        sys.exit(1)

    if single_instance_server is None:
        logger.warning("Dashb is already running; showing the existing window instead.")
        sys.exit(0)

    install_starter_themes(default_starter_theme_root(), default_user_theme_root())
    window = MainWindow()
    _activate_window_for_later_launches(single_instance_server, window)
    # Keep the listener alive for the app's lifetime by anchoring it to the window.
    window._single_instance_server = single_instance_server

    if startup.STARTUP_ARGUMENT not in args:
        window.show()
    app.exec()
    sys.exit()
