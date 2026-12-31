"""Fetching theme registries, and the tab that offers their themes."""

import logging
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QSettings, QTimer, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import (
    QNetworkAccessManager,
    QNetworkProxyFactory,
    QNetworkReply,
    QNetworkRequest,
    QSslSocket,
)
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dashb import __version__
from dashb.registry import (
    STOCK_NAME,
    STOCK_REGISTRY,
    Listing,
    Registry,
    check_address,
    parse_registry,
)
from dashb.theme import ThemeError
from dashb.theme_install import MAX_THEME_ZIP_UNCOMPRESSED_BYTES
from dashb.ui_theme_details import ThemeDetails

logger = logging.getLogger(__name__)

MAX_REGISTRY_BYTES = 4 * 1024 * 1024
MAX_PREVIEW_BYTES = 4 * 1024 * 1024
MAX_PACKAGE_BYTES = MAX_THEME_ZIP_UNCOMPRESSED_BYTES
# Give up when nothing arrives for this long.
STALL_TIMEOUT_MS = 20_000
AUTO_CHECK_S = 24 * 60 * 60
AUTO_TICK_MS = 15 * 60 * 1000
FIRST_AUTO_CHECK_MS = 30_000

ADDRESSES_KEY = "theme_registries"
AUTO_CHECK_KEY = "theme_update_check"

# Called with the content, or None and the reason.
Done = Callable[[Optional[bytes], str], None]


class RegistryService(QObject):
    """Fetches registries. Goes online only when asked, or if automatic checks are on."""

    changed = Signal()
    # An automatic check finished.
    checked = Signal()

    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.registries: dict[str, Registry] = {}
        self.errors: dict[str, str] = {}
        self.refreshed_at: Optional[float] = None
        self._pending: set[str] = set()
        self._automatic = False

        # Use Windows' own TLS, which also has its up-to-date certificates. Qt prefers
        # OpenSSL, loads whichever copy it finds on the PC, and crashes on every https
        # request if that one doesn't suit it. Must happen before the first request.
        if "schannel" in QSslSocket.availableBackends():
            QSslSocket.setActiveBackend("schannel")
        QNetworkProxyFactory.setUseSystemConfiguration(True)
        self.network = QNetworkAccessManager(self)

        timer = QTimer(self)
        timer.timeout.connect(self._auto_check)
        timer.start(AUTO_TICK_MS)
        QTimer.singleShot(FIRST_AUTO_CHECK_MS, self, self._auto_check)

    @property
    def loading(self) -> bool:
        return bool(self._pending)

    def extra_addresses(self) -> list[str]:
        # One text value, because QSettings returns a one-item list as text anyway.
        return self.settings.value(ADDRESSES_KEY, "", type=str).split()

    def addresses(self) -> list[str]:
        return [STOCK_REGISTRY, *self.extra_addresses()]

    def set_extra_addresses(self, addresses: list[str]) -> None:
        self.settings.setValue(ADDRESSES_KEY, "\n".join(addresses))
        for known in (self.registries, self.errors):
            for url in set(known) - set(self.addresses()):
                del known[url]
        self.changed.emit()

    def auto_check(self) -> bool:
        return self.settings.value(AUTO_CHECK_KEY, False, type=bool)

    def set_auto_check(self, enabled: bool) -> None:
        self.settings.setValue(AUTO_CHECK_KEY, enabled)
        self._auto_check()

    def _auto_check(self) -> None:
        now = time.time()
        last = self.refreshed_at or 0
        if not self.auto_check() or self.loading or now - last < AUTO_CHECK_S:
            return
        self._automatic = True
        self.refresh()

    def refresh(self) -> None:
        if self.loading:
            return
        self._pending = set(self.addresses())
        self.errors.clear()
        self.changed.emit()
        for url in self.addresses():
            self.fetch(url, MAX_REGISTRY_BYTES, self._on_registry(url))

    def _on_registry(self, url: str) -> Done:
        def done(content: Optional[bytes], error: str) -> None:
            self._pending.discard(url)
            if url in self.addresses():
                try:
                    if content is None:
                        raise ThemeError(error)
                    self.registries[url] = parse_registry(content, url)
                    # Offline at sign-in is common, so only a success counts for a day.
                    self.refreshed_at = time.time()
                except ThemeError as ex:
                    # An earlier successful load stays usable.
                    self.errors[url] = str(ex)
                    logger.info(f"Theme registry {url}: {ex}")
            self.changed.emit()
            if not self._pending and self._automatic:
                self._automatic = False
                self.checked.emit()

        return done

    def fetch(self, url: str, limit: int, done: Done) -> None:
        """Download without blocking. Redirects may not leave https."""
        try:
            request = QNetworkRequest(QUrl(check_address(url)))
        except ThemeError as ex:
            reason = str(ex)
            QTimer.singleShot(0, self, lambda: done(None, reason))
            return
        request.setHeader(
            QNetworkRequest.KnownHeaders.UserAgentHeader, f"Dashb/{__version__}"
        )
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
        )
        request.setTransferTimeout(STALL_TIMEOUT_MS)
        reply = self.network.get(request)
        too_large = False

        def on_progress(received: int, total: int) -> None:
            nonlocal too_large
            if max(received, total) > limit and not too_large:
                too_large = True
                reply.abort()

        def on_finished() -> None:
            reply.deleteLater()
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            if too_large:
                done(None, "The file is too large")
            elif reply.error() == QNetworkReply.NetworkError.NoError:
                done(reply.readAll().data(), "")
            elif status and status >= 400:
                done(None, "Not found (404)" if status == 404 else f"Server error ({status})")
            elif reply.error() == QNetworkReply.NetworkError.OperationCanceledError:
                done(None, "The server took too long to answer")
            else:
                done(None, reply.errorString())

        reply.downloadProgress.connect(on_progress)
        reply.finished.connect(on_finished)


class RegistriesDialog(QDialog):
    def __init__(self, service: RegistryService, parent=None):
        super().__init__(parent)
        self.service = service
        self.setWindowTitle("Registries")
        self.resize(520, 240)

        note = QLabel(
            "A registry lists themes to install. Add one only if you trust its author.", self
        )
        note.setWordWrap(True)
        self.list = QListWidget(self)
        self.list.currentRowChanged.connect(self._update_buttons)
        self.button_add = QPushButton("Add...", self)
        self.button_add.clicked.connect(self.on_add)
        self.button_remove = QPushButton("Remove", self)
        self.button_remove.clicked.connect(self.on_remove)
        button_close = QPushButton("Close", self)
        button_close.clicked.connect(self.accept)

        buttons = QHBoxLayout()
        buttons.addWidget(self.button_add)
        buttons.addWidget(self.button_remove)
        buttons.addStretch()
        buttons.addWidget(button_close)
        layout = QVBoxLayout(self)
        layout.addWidget(note)
        layout.addWidget(self.list)
        layout.addLayout(buttons)
        self._fill()

    def _fill(self) -> None:
        self.list.clear()
        self.list.addItem(f"{STOCK_NAME} (built in)")
        self.list.addItems(self.service.extra_addresses())
        self._update_buttons()

    def _update_buttons(self, *_args) -> None:
        self.button_remove.setEnabled(self.list.currentRow() > 0)

    def on_add(self) -> None:
        url, ok = QInputDialog.getText(self, "Add Registry", "Address of the registry file:")
        # Addresses are stored separated by white space.
        url = "".join(url.split())
        if not ok or not url:
            return
        try:
            check_address(url)
        except ThemeError as ex:
            QMessageBox.warning(self, "Add Registry", str(ex))
            return
        if url not in self.service.addresses():
            self.service.set_extra_addresses([*self.service.extra_addresses(), url])
            self._fill()

    def on_remove(self) -> None:
        addresses = self.service.extra_addresses()
        del addresses[self.list.currentRow() - 1]
        self.service.set_extra_addresses(addresses)
        self._fill()


class RegistryTab(QWidget):
    """Themes offered by the registries. The window decides what a listing's status is and
    does the installing."""

    install_requested = Signal(object)

    def __init__(
        self, service: RegistryService, status_of: Callable[[Listing], tuple[str, str]], parent=None
    ):
        super().__init__(parent)
        self.service = service
        # listing -> (status text, install button text or "" if there is nothing to do)
        self.status_of = status_of
        self.busy = False
        self.previews: dict[str, QPixmap] = {}
        self.listings: list[Listing] = []

        self.message = QLabel(self)
        self.message.setWordWrap(True)
        self.table = QTreeWidget(self)
        self.table.setHeaderLabels(["Theme", "Version", "Registry", "Status"])
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.currentItemChanged.connect(self._show_details)
        self.details = ThemeDetails(self)

        self.button_install = QPushButton("Install", self)
        self.button_install.clicked.connect(
            lambda: self.install_requested.emit(self.current())
        )
        self.button_refresh = QPushButton("Refresh", self)
        self.button_refresh.clicked.connect(service.refresh)
        self.button_registries = QPushButton("Registries...", self)
        self.button_registries.clicked.connect(self.on_registries)

        buttons = QHBoxLayout()
        buttons.addWidget(self.button_install)
        buttons.addStretch()
        buttons.addWidget(self.button_refresh)
        buttons.addWidget(self.button_registries)
        layout = QVBoxLayout(self)
        layout.addWidget(self.message)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.details)
        layout.addLayout(buttons)

    def showEvent(self, event):
        super().showEvent(event)
        if self.service.refreshed_at is None and not self.service.errors:
            self.service.refresh()

    def on_registries(self) -> None:
        before = self.service.addresses()
        RegistriesDialog(self.service, self).exec()
        if set(self.service.addresses()) - set(before):
            self.service.refresh()

    def current(self) -> Optional[Listing]:
        row = self.table.indexOfTopLevelItem(self.table.currentItem())
        return self.listings[row] if row >= 0 else None

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.refresh_table()

    def refresh_table(self) -> None:
        current = self.current() if self.table.topLevelItemCount() else None
        lines = [
            f"{self._registry_name(url)} could not be loaded: {error}"
            for url, error in self.service.errors.items()
        ]
        if self.service.loading:
            lines.append("Loading...")
        if self.busy:
            lines.append("Downloading...")
        self.message.setText("\n".join(lines))
        self.message.setVisible(bool(lines))
        self.button_refresh.setEnabled(not self.service.loading)

        self.listings = []
        self.table.clear()
        for url in self.service.addresses():
            registry = self.service.registries.get(url)
            for listing in registry.listings if registry else ():
                release = listing.best
                item = QTreeWidgetItem(
                    [
                        listing.name,
                        release.version if release else "",
                        listing.registry_name,
                        self.status_of(listing)[0],
                    ]
                )
                self.listings.append(listing)
                self.table.addTopLevelItem(item)
                if current and (listing.registry, listing.id) == (current.registry, current.id):
                    self.table.setCurrentItem(item)
        if not self.table.currentItem():
            self.table.setCurrentItem(self.table.topLevelItem(0))
        self._show_details()

    def _registry_name(self, url: str) -> str:
        registry = self.service.registries.get(url)
        return registry.name if registry else STOCK_NAME if url == STOCK_REGISTRY else url

    def _show_details(self, *_args) -> None:
        listing = self.current()
        action = self.status_of(listing)[1] if listing else ""
        self.button_install.setText(action or "Install")
        self.button_install.setEnabled(bool(action) and not self.busy)
        self.details.clear()
        if not listing:
            return
        self.details.set_theme(
            listing.name, listing.id, listing.author, [listing.description]
        )
        if not listing.preview:
            return
        if listing.preview in self.previews:
            self.details.set_preview(self.previews[listing.preview])
            return

        self.previews[listing.preview] = QPixmap()

        def done(content: Optional[bytes], _error: str) -> None:
            if content:
                self.previews[listing.preview].loadFromData(content)
            current = self.current()
            if current and current.preview == listing.preview:
                self.details.set_preview(self.previews[listing.preview])

        self.service.fetch(listing.preview, MAX_PREVIEW_BYTES, done)
