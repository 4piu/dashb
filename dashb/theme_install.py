"""Validated install of a theme distributed as a zip archive.

A theme zip is untrusted input - it may come from a random URL a user was
given. Extraction always goes through a temp directory first so a bad or
malicious archive never touches the real themes directory: entries are
checked for path traversal / absolute paths and the archive's total size is
capped before anything is written, then the validated content is moved into
place as the last step.
"""

import hashlib
import logging
import shutil
import tempfile
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Iterator

from dashb.registry import STOCK_NAME, STOCK_REGISTRY
from dashb.theme import Theme, ThemeError, load_theme, themes_in
from dashb.theme_records import Record, has_records, write_record

logger = logging.getLogger(__name__)

# Themes are static HTML/CSS/JS/fonts/small images - generous but not
# unbounded, to keep a bad zip from filling the disk.
MAX_THEME_ZIP_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_THEME_ZIP_ENTRIES = 2000


class ThemeInstallError(ThemeError):
    """A theme zip could not be read or installed."""


def _safe_extract(archive: zipfile.ZipFile, dest: Path) -> None:
    infos = archive.infolist()
    if len(infos) > MAX_THEME_ZIP_ENTRIES:
        raise ThemeInstallError(f"Theme archive has too many entries (> {MAX_THEME_ZIP_ENTRIES})")

    total_size = sum(info.file_size for info in infos)
    if total_size > MAX_THEME_ZIP_UNCOMPRESSED_BYTES:
        limit_mb = MAX_THEME_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024)
        raise ThemeInstallError(f"Theme archive is too large (> {limit_mb} MB uncompressed)")

    dest_resolved = dest.resolve()
    for info in infos:
        member_path = Path(info.filename)
        if member_path.is_absolute() or ".." in member_path.parts:
            raise ThemeInstallError(f"Theme archive has an unsafe path: {info.filename}")
        target = (dest / member_path).resolve()
        if dest_resolved != target and dest_resolved not in target.parents:
            raise ThemeInstallError(f"Theme archive entry escapes the archive: {info.filename}")

    archive.extractall(dest)


def _content_root(extracted_dir: Path) -> Path:
    """A zip may contain theme files directly at its root, or wrapped in a single
    top-level folder (e.g. what GitHub's "Download ZIP" produces). Support both.
    """
    entries = list(extracted_dir.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return extracted_dir


@contextmanager
def _extracted_theme(zip_path: Path) -> Iterator[Theme]:
    """The checked theme from a zip, in a temporary folder."""
    with tempfile.TemporaryDirectory(prefix="dashb-theme-") as tmp:
        tmp_path = Path(tmp)
        try:
            with zipfile.ZipFile(zip_path) as archive:
                _safe_extract(archive, tmp_path)
        except (zipfile.BadZipFile, zlib.error, EOFError) as ex:
            raise ThemeInstallError(f"Not a valid zip file: {ex}") from ex
        # RuntimeError means encrypted, NotImplementedError an unusual compression.
        except (OSError, RuntimeError, NotImplementedError) as ex:
            raise ThemeInstallError(f"The zip file can't be read: {ex}") from ex
        yield load_theme(_content_root(tmp_path))


def read_theme_zip(zip_path: Path) -> Theme:
    """Check a theme zip without installing it. Raises ThemeError if it can't be used.
    The returned theme's files are gone.
    """
    with _extracted_theme(zip_path) as theme:
        return theme


def install_theme_from_zip(
    zip_path: Path, user_theme_root: Path, registry: str = "", registry_name: str = ""
) -> Theme:
    """Install a theme zip, replacing an installed theme with the same id. Raises
    ThemeError on failure, leaving any earlier copy in place. `registry` is the address it
    was downloaded from, if it was.
    """
    with _extracted_theme(zip_path) as theme:
        destination = user_theme_root / theme.id
        # Everything slow happens beside the destination, so that the swap is only renames.
        incoming = user_theme_root / f".new-{theme.id}"
        outgoing = user_theme_root / f".old-{theme.id}"
        try:
            user_theme_root.mkdir(parents=True, exist_ok=True)
            # An interrupted swap may have left the only copy in `outgoing`.
            if outgoing.exists() and not destination.exists():
                outgoing.rename(destination)
            for leftover in (incoming, outgoing):
                if leftover.exists():
                    shutil.rmtree(leftover)
            shutil.copytree(theme.path, incoming)
            if destination.exists():
                destination.rename(outgoing)
            try:
                incoming.rename(destination)
            except OSError:
                if outgoing.exists():
                    outgoing.rename(destination)
                raise
        except OSError as ex:
            shutil.rmtree(incoming, ignore_errors=True)
            raise ThemeInstallError(f"The theme's files can't be replaced: {ex}") from ex
        shutil.rmtree(outgoing, ignore_errors=True)
        sha256 = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        record = Record(theme.version, sha256, registry, registry_name)
        try:
            write_record(user_theme_root, theme.id, record)
        except OSError as ex:
            raise ThemeInstallError(
                f"The theme was installed, but its source could not be saved, so it will "
                f"not get updates: {ex}"
            ) from ex
        return replace(theme, path=destination)


def install_starter_themes(starter_root: Path, user_theme_root: Path) -> None:
    """On the first run, install the stock themes that come with Dashb. From then on they
    are like any other theme from the stock registry: a removed one stays removed, and
    updating Dashb does not change them.
    """
    if has_records(user_theme_root):
        return
    present = {theme.id for theme in themes_in(user_theme_root)}
    for path in sorted(starter_root.glob("*.zip")):
        try:
            if read_theme_zip(path).id not in present:
                install_theme_from_zip(path, user_theme_root, STOCK_REGISTRY, STOCK_NAME)
        except ThemeError as ex:
            logger.warning(f"Could not install {path.name}: {ex}")
