import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dashb.registry import STOCK_REGISTRY, parse_registry  # noqa: E402
from dashb.theme import ThemeError  # noqa: E402
from dashb.theme_install import install_theme_from_zip  # noqa: E402
from dashb.ui_themes import ThemesWindow  # noqa: E402


class ThemesWindowTests(unittest.TestCase):
    def setUp(self):
        # Qt prints exceptions in slots and carries on.
        hook = patch.object(sys, "excepthook")
        self.addCleanup(lambda: self.assertEqual(hook_calls.call_args_list, []))
        self.addCleanup(hook.stop)
        hook_calls = hook.start()
        self.app = QApplication.instance() or QApplication([])
        # Windows keeps the settings file open for a moment.
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        builtin = self.tmp / "builtin"
        (builtin / "debug").mkdir(parents=True)
        (builtin / "debug/index.html").write_text("")
        (builtin / "debug/theme.json").write_text(self.manifest("debug"))
        for id in ("one", "two"):
            install_theme_from_zip(self.write_zip(id), self.tmp / "user/themes", STOCK_REGISTRY)
        settings = QSettings(str(self.tmp / "s.ini"), QSettings.Format.IniFormat)
        self.window = ThemesWindow(settings, None, builtin, self.tmp / "user/themes")
        self.addCleanup(self.window.deleteLater)
        self.tab = self.window.registry_tab

    def manifest(self, id):
        return json.dumps(
            {"apiVersion": 1, "id": id, "name": id, "version": "1.0.0", "metrics": {}}
        )

    def write_zip(self, id):
        path = self.tmp / "theme.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("theme.json", self.manifest(id))
            archive.writestr("index.html", "")
        return path

    def offer(self, **versions):
        themes = [
            {
                "id": id,
                "versions": [
                    {"version": version, "apiVersion": 1, "url": "x.zip", "sha256": "0" * 64}
                ],
            }
            for id, version in versions.items()
        ]
        content = json.dumps({"formatVersion": 1, "themes": themes}).encode()
        self.window.service.registries = {STOCK_REGISTRY: parse_registry(content, STOCK_REGISTRY)}
        self.window.refresh()

    def test_refreshing_keeps_the_selection_and_the_button_says_what_it_does(self):
        self.offer(one="1.0.0", two="2.0.0", three="1.0.0", debug="9.0.0")
        buttons = []
        for row in range(4):
            self.tab.table.setCurrentItem(self.tab.table.topLevelItem(row))
            selected = self.tab.current()
            self.window.refresh()
            self.assertEqual(self.tab.current(), selected)
            buttons.append((self.tab.button_install.text(), self.tab.button_install.isEnabled()))
        self.assertEqual(
            buttons,
            [("Installed", False), ("Update", True), ("Install", True), ("Install", False)],
        )
        # The selected one is no longer offered.
        self.offer(one="1.0.0")
        self.assertEqual(self.tab.current().id, "one")
        self.offer()
        self.assertIsNone(self.tab.current())

    def test_only_the_built_in_theme_cannot_be_removed_or_replaced(self):
        table, removable = self.window.table, {}
        for row in range(table.topLevelItemCount()):
            table.setCurrentItem(table.topLevelItem(row))
            removable[table.currentItem().text(0)] = self.window.button_remove.isEnabled()
        self.assertEqual(removable, {"one": True, "two": True, "debug": False})
        with self.assertRaisesRegex(ThemeError, "built into Dashb"):
            self.window._install(self.write_zip("debug"))


if __name__ == "__main__":
    unittest.main()
