"""Theme registries: reading them, and choosing what to offer. Does no networking."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple
from urllib.parse import urljoin, urlsplit

from dashb.server_constants import SUPPORTED_API_VERSIONS
from dashb.theme import (
    VERSION_PATTERN,
    Theme,
    ThemeError,
    is_prerelease,
    is_valid_theme_id,
    record_for,
    version_key,
)
from dashb.theme_records import Record

# Compiled into every release, so it must keep working. Also where the built-in themes
# come from, which is why they are updated from here.
STOCK_REGISTRY = "https://raw.githubusercontent.com/4piu/dashb-themes/main/registry.json"
STOCK_NAME = "Dashb stock themes"
FORMAT_VERSION = 1

_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


@dataclass(frozen=True)
class Release:
    version: str
    api_version: int
    url: str
    sha256: str


@dataclass(frozen=True)
class Listing:
    """One theme in a registry."""

    registry: str
    registry_name: str
    id: str
    name: str
    description: str
    author: str
    preview: str
    releases: Tuple[Release, ...]

    @property
    def best(self) -> Optional[Release]:
        """The newest release this Dashb can open. A pre-release only if there is no other."""
        usable = [r for r in self.releases if r.api_version in SUPPORTED_API_VERSIONS]
        return max(
            usable,
            key=lambda r: (not is_prerelease(r.version), version_key(r.version)),
            default=None,
        )


@dataclass(frozen=True)
class Registry:
    url: str
    name: str
    listings: Tuple[Listing, ...]


def check_address(url: str) -> str:
    """Return the address, or raise ThemeError if themes can't be fetched from it safely."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        host = None
    if not host:
        raise ThemeError(f"Not a web address: {url}")
    if parts.scheme != "https" and not (parts.scheme == "http" and host in _LOCAL_HOSTS):
        raise ThemeError(f"The address must start with https://: {url}")
    return url


def _text(data: Dict[str, Any], key: str) -> str:
    value = data.get(key)
    return value.strip() if isinstance(value, str) else ""


def _release(data: Any, base: str) -> Optional[Release]:
    if not isinstance(data, dict):
        return None
    version, sha256 = _text(data, "version"), _text(data, "sha256").lower()
    api_version = data.get("apiVersion")
    if (
        not VERSION_PATTERN.fullmatch(version)
        or not _SHA256_PATTERN.fullmatch(sha256)
        or type(api_version) is not int
        or not _text(data, "url")
    ):
        return None
    try:
        url = check_address(urljoin(base, _text(data, "url")))
    except (ThemeError, ValueError):
        return None
    return Release(version, api_version, url, sha256)


def parse_registry(content: bytes, url: str) -> Registry:
    """Read a registry file. Entries that make no sense are left out, so that one mistake
    doesn't take the whole registry down.
    """
    try:
        data = json.loads(content.decode("utf-8-sig"))
    except ValueError as ex:
        raise ThemeError("This is not a theme registry (not valid JSON)") from ex
    if not isinstance(data, dict) or type(data.get("formatVersion")) is not int:
        raise ThemeError("This is not a theme registry")
    if data["formatVersion"] != FORMAT_VERSION:
        raise ThemeError("This registry needs a newer version of Dashb")

    name = _text(data, "name") or urlsplit(url).hostname or url
    listings: Dict[str, Listing] = {}
    themes = data.get("themes")
    for entry in themes if isinstance(themes, list) else []:
        if not isinstance(entry, dict) or not is_valid_theme_id(entry.get("id")):
            continue
        versions = entry.get("versions")
        releases = [_release(v, url) for v in (versions if isinstance(versions, list) else [])]
        releases = tuple(release for release in releases if release)
        if not releases or entry["id"] in listings:
            continue
        try:
            preview = _text(entry, "preview")
            preview = preview and check_address(urljoin(url, preview))
        except (ThemeError, ValueError):
            preview = ""
        listings[entry["id"]] = Listing(
            registry=url,
            registry_name=name,
            id=entry["id"],
            name=_text(entry, "name") or entry["id"],
            description=_text(entry, "description"),
            author=_text(entry, "author"),
            preview=preview,
            releases=releases,
        )
    return Registry(url, name, tuple(listings.values()))


def check_checksum(content: bytes, release: Release) -> None:
    if hashlib.sha256(content).hexdigest() != release.sha256:
        raise ThemeError("The download is damaged or was changed: its checksum is wrong")


def check_package(theme: Theme, listing: Listing, release: Release) -> None:
    """A package must be what the registry said it is."""
    if (theme.id, theme.version, theme.api_version) != (
        listing.id,
        release.version,
        release.api_version,
    ):
        raise ThemeError("The downloaded theme does not match its registry entry")


def find_update(
    theme: Theme, source: Optional[str], registries: Iterable[Registry]
) -> Optional[Tuple[Listing, Release]]:
    """A newer release for a theme, only from the registry it came from."""
    if not source or theme.problem:
        return None
    for registry in registries:
        for listing in registry.listings if registry.url == source else ():
            release = listing.best if listing.id == theme.id else None
            if release and version_key(release.version) > version_key(theme.version):
                return listing, release
    return None


def update_source(theme: Theme, user_root: Path, records: Dict[str, Record]) -> Optional[str]:
    """The registry a theme gets updates from, if any."""
    if theme.path.parent != user_root:
        return STOCK_REGISTRY
    record = record_for(theme, records)
    return record.registry if record else None
