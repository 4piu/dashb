"""Window for viewing, installing, updating and removing themes."""

import tempfile
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEvent, QFile, QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dashb.metric_report import MetricReport
from dashb.registry import (
    Listing,
    Release,
    check_checksum,
    check_package,
    find_update,
    update_source,
)
from dashb.theme import (
    Theme,
    ThemeError,
    default_builtin_theme_root,
    default_user_theme_root,
    discover_themes,
    record_for,
    themes_in,
    version_key,
)
from dashb.theme_install import install_theme_from_zip, read_theme_zip
from dashb.theme_records import read_records, write_record
from dashb.ui_registry import MAX_PACKAGE_BYTES, RegistryService, RegistryTab
from dashb.ui_theme_details import ThemeDetails, missing_text


class ThemesWindow(QDialog):
    # Names of themes with updates found by an automatic check, once per set of updates.
    updates_found = Signal(list)

    def __init__(
        self,
        settings: QSettings,
        parent=None,
        builtin_root: Optional[Path] = None,
        user_root: Optional[Path] = None,
    ):
        super().__init__(parent)
        self.builtin_root = builtin_root or default_builtin_theme_root()
        self.user_root = user_root or default_user_theme_root()
        self.report: Optional[MetricReport] = None
        self.in_use: dict[str, Theme] = {}
        self.records = {}
        self.updates: dict[str, tuple[Listing, Release]] = {}
        self.announced: set[tuple[str, str]] = set()
        self.setWindowTitle("Themes")
        self.resize(700, 520)

        self.service = RegistryService(settings, self)
        self.service.changed.connect(self.refresh)
        self.service.checked.connect(self._announce_updates)

        self.table = QTreeWidget(self)
        self.table.setHeaderLabels(["Theme", "Version", "Source", "Status"])
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.currentItemChanged.connect(self._show_details)
        self.details = ThemeDetails(self)

        self.button_install = QPushButton("Install From Zip...", self)
        self.button_install.clicked.connect(self.on_install_zip)
        self.button_folder = QPushButton("Open Folder", self)
        self.button_folder.clicked.connect(self.on_open_folder)
        self.button_update = QPushButton("Update", self)
        self.button_update.clicked.connect(self.on_update)
        self.button_remove = QPushButton("Remove...", self)
        self.button_remove.clicked.connect(self.on_remove)
        self.button_check = QPushButton("Check for Updates", self)
        self.button_check.clicked.connect(self.service.refresh)
        self.auto_check = QCheckBox("Check daily", self)
        self.auto_check.setChecked(self.service.auto_check())
        self.auto_check.toggled.connect(self.service.set_auto_check)

        check_row = QHBoxLayout()
        check_row.addWidget(self.button_check)
        check_row.addWidget(self.auto_check)
        check_row.addStretch()
        buttons = QHBoxLayout()
        buttons.addWidget(self.button_install)
        buttons.addWidget(self.button_folder)
        buttons.addStretch()
        buttons.addWidget(self.button_update)
        buttons.addWidget(self.button_remove)

        installed = QWidget(self)
        layout = QVBoxLayout(installed)
        layout.addLayout(check_row)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.details)
        layout.addLayout(buttons)

        self.registry_tab = RegistryTab(self.service, self._listing_status, self)
        self.registry_tab.install_requested.connect(self.on_install_listing)
        self.tabs = QTabWidget(self)
        self.tabs.addTab(installed, "Installed")
        self.tabs.addTab(self.registry_tab, "Get More")
        QVBoxLayout(self).addWidget(self.tabs)
        self.refresh()

    def set_report(self, report: Optional[MetricReport]) -> None:
        self.report = report
        self._show_details()

    def event(self, event):
        # The folder may have been changed in the file browser.
        if event.type() == QEvent.Type.WindowActivate:
            self.refresh()
        return super().event(event)

    # The lists

    def _current(self) -> Optional[Theme]:
        item = self.table.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else None

    def _is_installed(self, theme: Theme) -> bool:
        return theme.path.parent == self.user_root

    def _source_name(self, theme: Theme) -> str:
        if not self._is_installed(theme):
            return "Built-in"
        record = record_for(theme, self.records)
        if not record:
            return "Folder"
        return record.registry_name or record.registry or "Zip file"

    def refresh(self) -> None:
        self._fill_table()
        self.registry_tab.refresh_table()

    def _fill_table(self, select: Optional[Path] = None) -> None:
        current = self._current()
        select = select or (current.path if current else None)
        self.records = read_records(self.user_root)
        roots = [self.builtin_root, self.user_root]
        self.in_use = {theme.id: theme for theme in discover_themes(roots)}
        self.updates = {}
        for theme in self.in_use.values():
            source = update_source(theme, self.records)
            update = find_update(theme, source, self.service.registries.values())
            if update:
                self.updates[theme.id] = update

        self.table.clear()
        for root in reversed(roots):
            for theme in themes_in(root):
                used = self.in_use.get(theme.id)
                if theme.problem:
                    status = "Can't be opened"
                elif used and theme.path != used.path:
                    status = f'Not used: same id as "{used.name}" {used.version}'
                elif theme.id in self.updates:
                    status = f"Update available: {self.updates[theme.id][1].version}"
                else:
                    status = "In use"
                item = QTreeWidgetItem(
                    self.table, [theme.name, theme.version, self._source_name(theme), status]
                )
                item.setData(0, Qt.ItemDataRole.UserRole, theme)
                if theme.path == select:
                    self.table.setCurrentItem(item)
        if not self.table.currentItem():
            self.table.setCurrentItem(self.table.topLevelItem(0))
        busy = self.service.loading
        self.button_check.setEnabled(not busy)
        self.button_check.setText("Checking..." if busy else "Check for Updates")
        self._show_details()

    def _update_for(self, theme: Optional[Theme]) -> Optional[tuple[Listing, Release]]:
        used = theme and self.in_use.get(theme.id)
        return self.updates.get(theme.id) if used and used.path == theme.path else None

    def _show_details(self, *_args) -> None:
        theme = self._current()
        self.button_remove.setEnabled(theme is not None and self._is_installed(theme))
        self.button_update.setEnabled(
            self._update_for(theme) is not None and not self.registry_tab.busy
        )
        self.details.clear()
        if theme is None:
            return
        parts = [theme.description]
        if theme.problem:
            parts.append(theme.problem)
        elif self.report is None:
            parts.append("Start the server to check this theme against your PC.")
        else:
            for title, names in (
                ("Won't work properly on this PC without:", theme.required_metrics),
                ("Won't be shown on this PC:", theme.optional_metrics),
            ):
                missing = self.report.missing(names)
                if missing:
                    parts.append(f"{title}\n{missing_text(missing)}")
        self.details.set_theme(theme.name, theme.id, theme.author, parts, theme.homepage)
        if theme.preview:
            self.details.set_preview(QPixmap(str(theme.path / theme.preview)))

    def _listing_status(self, listing: Listing) -> tuple[str, str, bool]:
        """What to say about a registry's theme, its button's text, and whether that works."""
        release = listing.best
        used = self.in_use.get(listing.id)
        if not release:
            return "Needs another version of Dashb", "Install", False
        if used and not self._is_installed(used):
            return "Same id as a built-in theme", "Install", False
        if not used or used.problem:
            return "", "Install", True
        if update_source(used, self.records) != listing.registry:
            return f"You have {used.version} ({self._source_name(used)})", "Replace...", True
        if version_key(release.version) > version_key(used.version):
            return f"You have {used.version}", "Update", True
        return "Installed", "Installed", False

    def _announce_updates(self) -> None:
        found = {(id, release.version) for id, (_, release) in self.updates.items()}
        if found - self.announced:
            self.announced = found
            self.updates_found.emit([listing.name for listing, _ in self.updates.values()])

    # Actions

    def on_open_folder(self) -> None:
        self.user_root.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.user_root)))

    def on_install_zip(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Install Theme", "", "Theme archive (*.zip)"
        )
        if not file_path:
            return
        try:
            self._install(Path(file_path))
        except ThemeError as ex:
            QMessageBox.critical(self, "Install Theme Failed", str(ex))
        self.refresh()

    def on_update(self) -> None:
        update = self._update_for(self._current())
        if update:
            self.on_install_listing(update[0])

    def on_install_listing(self, listing: Optional[Listing]) -> None:
        release = listing.best if listing else None
        if not release or self.registry_tab.busy:
            return
        self.registry_tab.set_busy(True)
        self._show_details()

        def done(content: Optional[bytes], error: str) -> None:
            self.registry_tab.set_busy(False)
            try:
                if content is None:
                    raise ThemeError(f"The theme could not be downloaded: {error}")
                check_checksum(content, release)
                with tempfile.TemporaryDirectory(prefix="dashb-download-") as tmp:
                    path = Path(tmp) / "theme.zip"
                    path.write_bytes(content)
                    self._install(path, listing, release)
            except (ThemeError, OSError) as ex:
                QMessageBox.critical(self, "Install Theme Failed", str(ex))
            self.refresh()

        self.service.fetch(release.url, MAX_PACKAGE_BYTES, done)

    def _install(
        self, path: Path, listing: Optional[Listing] = None, release: Optional[Release] = None
    ) -> None:
        incoming = read_theme_zip(path)
        if listing and release:
            check_package(incoming, listing, release)
        if any(theme.id == incoming.id for theme in themes_in(self.builtin_root)):
            raise ThemeError(f'"{incoming.id}" is built into Dashb and can\'t be replaced')
        question = self._install_question(incoming, listing)
        if question and not self._confirm("Install Theme", question):
            return
        theme = install_theme_from_zip(
            path,
            self.user_root,
            listing.registry if listing else "",
            listing.registry_name if listing else "",
        )
        self._fill_table(select=theme.path)

    def _install_question(self, incoming: Theme, listing: Optional[Listing]) -> str:
        """What to confirm before installing, or "" if nothing."""
        # Look again: the folder may have changed since the list was filled.
        self._fill_table()
        parts = []
        if self.report:
            missing = self.report.missing(incoming.required_metrics)
            if missing:
                parts.append(
                    f'"{incoming.name}" needs metrics that this PC does not have now:\n'
                    + missing_text(missing)
                )

        # The folder that will be overwritten matters most, even if its theme is not in use.
        folder = self.user_root / incoming.id
        old = next((theme for theme in themes_in(self.user_root) if theme.path == folder), None)
        old = old or self.in_use.get(incoming.id)
        if old:
            same_source = (
                listing
                and not old.problem
                and update_source(old, self.records) == listing.registry
            )
            if not same_source:
                version = f" {old.version}" if old.version else ""
                new_source = listing.registry_name if listing else "this zip file"
                parts.append(
                    f'This replaces "{old.name}"{version} ({self._source_name(old)}) '
                    f"with version {incoming.version} from {new_source}."
                )
        return "\n\n".join([*parts, "Install it?"]) if parts else ""

    def on_remove(self) -> None:
        theme = self._current()
        if theme is None or not self._is_installed(theme):
            return
        if not self._confirm(
            "Remove Theme", f'Move "{theme.name}" to the recycle bin?\n\n{theme.path}'
        ):
            return
        if not QFile.moveToTrash(str(theme.path)):
            QMessageBox.critical(
                self,
                "Remove Theme Failed",
                f"The folder could not be moved to the recycle bin:\n\n{theme.path}",
            )
        elif record_for(theme, self.records):
            try:
                write_record(self.user_root, theme.id, None)
            except OSError:
                # Harmless: a record without its theme is ignored.
                pass
        self.refresh()

    def _confirm(self, title: str, text: str) -> bool:
        answer = QMessageBox.question(self, title, text)
        return answer == QMessageBox.StandardButton.Yes
