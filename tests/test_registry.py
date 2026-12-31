import hashlib
import json
import unittest
from pathlib import Path

from dashb.registry import (
    STOCK_REGISTRY,
    check_address,
    check_checksum,
    check_package,
    find_update,
    parse_registry,
    update_source,
)
from dashb.theme import Theme, ThemeError, discover_themes, themes_in, version_key
from dashb.theme_install import install_theme_from_zip
from dashb.theme_records import read_records
from tests.test_theme import TempDirTest, manifest

URL = "https://example.com/themes/registry.json"
SHA = "a" * 64


def release(version="1.0.0", **changes):
    return {"version": version, "apiVersion": 1, "url": "x.zip", "sha256": SHA, **changes}


def registry(*versions, url=URL, **entry):
    theme = {"id": "demo", "versions": list(versions), **entry}
    return parse_registry(
        json.dumps({"formatVersion": 1, "name": "Test", "themes": [theme]}).encode(), url
    )


class VersionTests(unittest.TestCase):
    def test_order(self):
        ordered = (
            "0.9.0 0.10.0 1.0.0-alpha 1.0.0-alpha.1 1.0.0-alpha.beta 1.0.0-beta.2 "
            "1.0.0-beta.11 1.0.0-rc.1 1.0.0 1.0.1"
        ).split()
        self.assertEqual(sorted(reversed(ordered), key=version_key), ordered)
        self.assertEqual(version_key("1.0.0+a"), version_key("1.0.0+b"))


class ParseTests(unittest.TestCase):
    def test_picks_the_newest_that_works(self):
        for versions, expected in (
            ([release("0.9.0"), release("0.10.0"), release("0.2.0")], "0.10.0"),
            ([release("1.0.0"), release("2.0.0", apiVersion=99)], "1.0.0"),
            ([release("1.0.0"), release("1.1.0-beta")], "1.0.0"),
            ([release("1.1.0-beta")], "1.1.0-beta"),
        ):
            with self.subTest(expected):
                self.assertEqual(registry(*versions).listings[0].best.version, expected)
        self.assertIsNone(registry(release(apiVersion=99)).listings[0].best)

    def test_relative_addresses(self):
        listing = registry(release(), preview="img/demo.webp").listings[0]
        self.assertEqual(listing.best.url, "https://example.com/themes/x.zip")
        self.assertEqual(listing.preview, "https://example.com/themes/img/demo.webp")

    def test_skips_what_it_cannot_use(self):
        for bad in (
            release("1.0"),
            release(apiVersion="1"),
            release(url="http://example.com/x.zip"),
            release(url="file:///c:/x.zip"),
            release(url=5),
            release(sha256="abc"),
            "nonsense",
        ):
            with self.subTest(bad):
                self.assertEqual(registry(bad).listings, ())
                self.assertEqual(len(registry(bad, release()).listings[0].releases), 1)
        self.assertEqual(registry(release(), id="../x").listings, ())
        self.assertEqual(registry(release(), preview="http://x/y.png").listings[0].preview, "")

    def test_refuses_other_files(self):
        for content in (b"<html>", b"[]", b"{}", b"\xff\xfe", b'{"formatVersion": "1"}'):
            with self.subTest(content), self.assertRaisesRegex(ThemeError, "not a theme registry"):
                parse_registry(content, URL)
        with self.assertRaisesRegex(ThemeError, "newer version"):
            parse_registry(b'{"formatVersion": 2}', URL)

    def test_addresses(self):
        for good in (URL, STOCK_REGISTRY, "http://localhost:8000/r.json"):
            check_address(good)
        for bad in ("", "example.com/r.json", "http://example.com/r.json", "file:///x", "https://["):
            with self.subTest(bad), self.assertRaises(ThemeError):
                check_address(bad)

    def test_download_checks(self):
        listing = registry(release(sha256=hashlib.sha256(b"ok").hexdigest())).listings[0]
        check_checksum(b"ok", listing.best)
        with self.assertRaises(ThemeError):
            check_checksum(b"other", listing.best)
        good = Theme("demo", "Demo", Path(), "1.0.0", 1)
        check_package(good, listing, listing.best)
        for wrong in (
            Theme("other", "Demo", Path(), "1.0.0", 1),
            Theme("demo", "Demo", Path(), "1.0.1", 1),
        ):
            with self.assertRaises(ThemeError):
                check_package(wrong, listing, listing.best)


class SourceTests(TempDirTest):
    def setUp(self):
        super().setUp()
        self.builtin, self.user = self.tmp / "builtin", self.tmp / "user" / "themes"

    def used(self):
        return next(t for t in discover_themes([self.builtin, self.user]) if t.id == "demo")

    def update(self, *registries):
        theme = self.used()
        source = update_source(theme, self.user, read_records(self.user))
        found = find_update(theme, source, registries)
        return found and found[1].version

    def install(self, version, url=""):
        install_theme_from_zip(self.write_zip(manifest(version=version)), self.user, url, "Test")

    def test_newer_built_in_beats_only_a_registry_copy(self):
        self.write_theme("builtin/demo", manifest(version="2.0.0"))
        self.install("1.0.0", URL)
        self.assertEqual(self.used().version, "2.0.0")
        self.install("2.1.0", URL)
        self.assertEqual(self.used().version, "2.1.0")
        self.install("1.0.0")
        self.assertEqual(self.used().version, "1.0.0")

    def test_updates_come_only_from_the_source(self):
        here, stock = registry(release("3.0.0")), registry(release("4.0.0"), url=STOCK_REGISTRY)
        self.write_theme("builtin/demo", manifest(version="1.0.0"))
        self.assertEqual(self.update(here, stock), "4.0.0")
        self.install("2.0.0", URL)
        self.assertEqual(self.update(here, stock), "3.0.0")
        self.install("3.0.0", URL)
        self.assertIsNone(self.update(here, stock))
        self.install("0.1.0")
        self.assertIsNone(self.update(here, stock))

    def test_a_copy_swapped_by_hand_loses_its_record(self):
        self.write_theme("builtin/demo", manifest(version="2.0.0"))
        self.install("1.0.0", URL)
        (self.user / "demo/theme.json").write_text(manifest(version="0.5.0"))
        self.assertEqual(self.used().version, "0.5.0")
        self.assertIsNone(self.update(registry(release("3.0.0"))))

    def test_damaged_records_are_ignored(self):
        self.install("1.0.0", URL)
        for text in ("", "[]", '{"demo": {"nope": 1}}', '{"demo": 3}'):
            (self.user.parent / "installed-themes.json").write_text(text)
            self.assertEqual(read_records(self.user), {})
            self.assertEqual(len(themes_in(self.user)), 1)


if __name__ == "__main__":
    unittest.main()
