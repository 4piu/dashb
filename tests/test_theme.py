import json
import re
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from dashb.probe import PROBE_MODULES, lhm

# See test_auth.py: never launch the elevated helper from a test.
lhm._client, lhm._client_checked = None, True
from dashb import server  # noqa: E402
from dashb.theme import ThemeError, discover_themes, load_theme, parse_manifest  # noqa: E402
from dashb.registry import STOCK_REGISTRY  # noqa: E402
from dashb.theme_install import (  # noqa: E402
    install_starter_themes,
    install_theme_from_zip,
    read_theme_zip,
)
from dashb.theme_records import read_records, write_record  # noqa: E402

THEME_SOURCES = Path(__file__).resolve().parent.parent / "web-app" / "theme"
MANIFEST_CASES = THEME_SOURCES.parent.parent / "theme-sdk" / "test" / "manifest-cases.json"
MANIFEST = {"apiVersion": 1, "id": "demo", "name": "Demo", "version": "1.0.0", "metrics": {}}


def manifest(**changes) -> str:
    merged = {**MANIFEST, **changes}
    return json.dumps({key: value for key, value in merged.items() if value is not ...})


class TempDirTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def write_theme(self, folder: str, text: str | None = None, page: str = "hi") -> Path:
        path = self.tmp / folder
        path.mkdir(parents=True)
        (path / "theme.json").write_text(manifest() if text is None else text, encoding="utf-8")
        (path / "index.html").write_text(page, encoding="utf-8")
        return path

    def write_zip(self, text: str | None = None, prefix: str = "", **files: str) -> Path:
        path = self.tmp / "theme.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(prefix + "theme.json", manifest() if text is None else text)
            archive.writestr(prefix + "index.html", files.pop("page", "hi"))
            for name, content in files.items():
                archive.writestr(name, content)
        return path


class ManifestTests(unittest.TestCase):
    def test_shared_cases(self):
        cases = json.loads(MANIFEST_CASES.read_text(encoding="utf-8"))

        def parse(changes):
            merged = {**cases["base"], **changes}
            merged.pop(merged.pop("$remove", None), None)
            return parse_manifest(json.dumps(merged), Path())

        for changes in cases["accept"]:
            with self.subTest(changes):
                parse(changes)
        for changes, expected in cases["reject"]:
            with self.subTest(changes), self.assertRaisesRegex(ThemeError, re.escape(expected)):
                parse(changes)

    def test_newer_version_is_reported_first(self):
        # Its other fields may look wrong to us; don't complain about those.
        with self.assertRaisesRegex(ThemeError, "newer version of Dashb"):
            parse_manifest(manifest(apiVersion=99, id=["new"]), Path())

    def test_built_in_themes(self):
        known = [name for module in PROBE_MODULES for name in module.METRICS]
        paths = list(THEME_SOURCES.glob("*/public/theme.json"))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path.parent.parent.name):
                theme = parse_manifest(path.read_text(encoding="utf-8"), path.parent)
                self.assertEqual(theme.id, path.parent.parent.name)
                self.assertTrue((path.parent / theme.preview).is_file())
                for pattern in theme.required_metrics + theme.optional_metrics:
                    prefix = pattern.removesuffix("*")
                    self.assertTrue(
                        pattern in known
                        or (pattern != prefix and any(n.startswith(prefix) for n in known)),
                        pattern,
                    )


class DiscoveryTests(TempDirTest):
    def find(self):
        return {theme.id: theme for theme in discover_themes([self.tmp / "a", self.tmp / "b"])}

    def test_built_in_theme_cannot_be_replaced(self):
        self.write_theme("a/demo", manifest(version="1.0.0"))
        self.write_theme("b/demo", manifest(version="2.0.0"))
        self.assertEqual(self.find()["demo"].version, "1.0.0")

    def test_folder_named_after_the_id_wins(self):
        # Otherwise installing over a hand-copied folder would seem to do nothing.
        self.write_theme("a/demo", manifest(version="2.0.0"))
        self.write_theme("a/demo-main", manifest(version="1.0.0"))
        self.assertEqual(self.find()["demo"].version, "2.0.0")
        # Unless it can't be opened.
        (self.tmp / "a/demo/theme.json").write_text(manifest(apiVersion=99))
        self.assertEqual(self.find()["demo"].version, "1.0.0")

    def test_broken_themes_are_listed_with_the_reason(self):
        self.write_theme("a/future", manifest(apiVersion=99, id="future", name="Future"))
        self.write_theme("a/typo", "{")
        (self.tmp / "a/empty").mkdir()
        self.write_theme("a/.new-demo")
        found = self.find()
        self.assertEqual(set(found), {"future", "typo", "empty"})
        self.assertEqual(found["future"].name, "Future")
        self.assertIn("newer version", found["future"].problem)
        self.assertIn("not valid JSON", found["typo"].problem)
        self.assertIn("missing", found["empty"].problem)

    def test_missing_files_and_byte_order_mark(self):
        path = self.write_theme("a/demo", "\ufeff" + manifest())
        self.assertEqual(load_theme(path).id, "demo")
        (path / "theme.json").write_text(manifest(preview="../../secret.png"))
        with self.assertRaisesRegex(ThemeError, "preview"):
            load_theme(path)
        (path / "theme.json").write_text(manifest(entry="other.html"))
        with self.assertRaisesRegex(ThemeError, "entry"):
            load_theme(path)


class InstallTests(TempDirTest):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "themes"

    def page(self) -> str:
        return (self.root / "demo/index.html").read_text()

    def test_install_and_replace(self):
        install_theme_from_zip(self.write_zip(prefix="demo-1.0/", page="old"), self.root)
        self.assertEqual(self.page(), "old")
        path = self.write_zip(manifest(version="1.1.0"), page="new")
        self.assertEqual(read_theme_zip(path).version, "1.1.0")
        self.assertEqual(self.page(), "old")
        theme = install_theme_from_zip(path, self.root)
        self.assertEqual((theme.path, self.page()), (self.root / "demo", "new"))
        self.assertEqual([p.name for p in self.root.iterdir()], ["demo"])

    def test_failure_keeps_the_old_copy(self):
        install_theme_from_zip(self.write_zip(page="old"), self.root)
        rename = Path.rename

        def fail_for_new(path, target):
            if path.name == ".new-demo":
                raise PermissionError("in use")
            return rename(path, target)

        with patch.object(Path, "rename", fail_for_new), self.assertRaises(ThemeError):
            install_theme_from_zip(self.write_zip(page="new"), self.root)
        self.assertEqual(self.page(), "old")
        self.assertEqual([p.name for p in self.root.iterdir()], ["demo"])

    def test_rejects_bad_zips(self):
        not_a_zip = self.tmp / "bad.zip"
        not_a_zip.write_text("nope")
        for path in (not_a_zip, self.tmp / "absent.zip"):
            with self.assertRaises(ThemeError):
                read_theme_zip(path)
        for name in ("../evil.txt", "/evil.txt"):
            with self.subTest(name), self.assertRaisesRegex(ThemeError, "unsafe|escapes"):
                install_theme_from_zip(self.write_zip(**{name: "x"}), self.root)
        with self.assertRaisesRegex(ThemeError, "newer version"):
            install_theme_from_zip(self.write_zip(manifest(apiVersion=2)), self.root)
        self.assertFalse(self.root.exists())


class StarterThemeTests(TempDirTest):
    def setUp(self):
        super().setUp()
        self.starters, self.root = self.tmp / "starters", self.tmp / "user" / "themes"
        self.starters.mkdir()
        for id in ("demo", "other"):
            self.write_zip(manifest(id=id)).rename(self.starters / f"{id}.zip")

    def start(self) -> dict[str, str]:
        install_starter_themes(self.starters, self.root)
        return {theme.id: theme.version for theme in discover_themes([self.root])}

    def test_first_run_installs_them_like_any_other_theme(self):
        self.assertEqual(self.start(), {"demo": "1.0.0", "other": "1.0.0"})
        records = read_records(self.root)
        self.assertEqual({r.registry for r in records.values()}, {STOCK_REGISTRY})

    def test_later_runs_change_nothing(self):
        self.start()
        self.write_zip(manifest(version="2.0.0")).replace(self.starters / "demo.zip")
        for id in ("other", "demo"):
            shutil.rmtree(self.root / id)
            write_record(self.root, id, None)
            self.assertNotIn(id, self.start())
        self.assertEqual(self.start(), {})

    def test_keeps_themes_already_there_and_skips_bad_zips(self):
        self.write_theme("user/themes/demo-main", manifest(version="0.5.0"))
        (self.starters / "bad.zip").write_text("nope")
        with self.assertLogs("dashb.theme_install", "WARNING"):
            self.assertEqual(self.start(), {"demo": "0.5.0", "other": "1.0.0"})


class ServerTests(TempDirTest, unittest.IsolatedAsyncioTestCase):
    async def test_lists_and_serves(self):
        good = self.write_theme("a/demo", manifest(preview="my shot.png"))
        (good / "my shot.png").write_bytes(b"png")
        self.write_theme("a/future", manifest(apiVersion=99, id="future"))
        with (
            patch.object(server, "THEME_ROOTS", [self.tmp / "a"]),
            patch.object(server, "auth_enabled", lambda: False),
        ):
            client = server.app.test_client()
            demo, future = (await (await client.get("/api/themes")).get_json())["themes"]
            self.assertEqual((await client.get(demo["preview"])).status_code, 200)
            self.assertEqual((await client.get(demo["path"])).status_code, 200)
            response = await client.get(future["path"])
            self.assertEqual(response.status_code, 404)
            self.assertIn(future["problem"], await response.get_data(as_text=True))
            self.assertEqual((await client.get(future["path"] + "index.html")).status_code, 404)


if __name__ == "__main__":
    unittest.main()
