"""Theme packages: reading theme.json, discovery and static asset resolution."""

import json
import os
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import quote

from dashb.paths import app_root
from dashb.server_constants import SUPPORTED_API_VERSIONS
from dashb.theme_records import Record, read_records

# Ids are folder names, so names Windows reserves for devices are out.
THEME_ID_PATTERN = re.compile(
    r"(?!(?:con|prn|aux|nul|com[0-9]|lpt[0-9])$)[a-z0-9][a-z0-9-]{0,63}"
)
# https://semver.org, without its rule against leading zeros in pre-release numbers.
VERSION_PATTERN = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?"
)
# Device names can contain almost anything, including spaces.
METRIC_PATTERN = re.compile(r"[^*]+\*?|\*")


class ThemeError(Exception):
    """A theme can't be used. The message is written for the user."""


@dataclass(frozen=True)
class Theme:
    id: str
    name: str
    path: Path
    version: str = ""
    api_version: int = 0
    entry: str = "index.html"
    description: str = ""
    author: str = ""
    homepage: str = ""
    preview: str = ""
    required_metrics: List[str] = field(default_factory=list)
    optional_metrics: List[str] = field(default_factory=list)
    # Why the theme can't be opened, if it can't. The other fields are then a guess.
    problem: str = ""

    def to_api_dict(self) -> Dict[str, str]:
        path = f"/theme/{self.id}/"
        result = {"id": self.id, "name": self.name, "path": path}
        optional = {
            "version": self.version,
            "description": self.description,
            "author": self.author,
            "preview": self.preview and path + quote(self.preview),
            "problem": self.problem,
        }
        result.update({key: value for key, value in optional.items() if value})
        return result


def default_webroot() -> Path:
    env_path = os.getenv("DASHB_WEBROOT_PATH")
    if env_path:
        return Path(env_path).expanduser()
    return app_root() / "web-app" / "dist"


def default_builtin_theme_root(webroot: Optional[Path] = None) -> Path:
    """Themes shipped inside the app bundle. Replaced whenever the app is rebuilt/updated."""
    return (webroot or default_webroot()) / "theme"


def default_user_theme_root() -> Path:
    """Writable directory for user-installed themes, separate from the app bundle so a rebuild
    or app update never touches them.
    """
    env_path = os.getenv("DASHB_USER_THEME_PATH")
    if env_path:
        return Path(env_path).expanduser()

    if os.name == "nt":
        base = os.getenv("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "dashb" / "themes"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "dashb" / "themes"

    xdg_data_home = os.getenv("XDG_DATA_HOME")
    base_dir = Path(xdg_data_home) if xdg_data_home else Path.home() / ".local" / "share"
    return base_dir / "dashb" / "themes"


def is_valid_theme_id(theme_id: Any) -> bool:
    return isinstance(theme_id, str) and bool(THEME_ID_PATTERN.fullmatch(theme_id))


def is_prerelease(version: str) -> bool:
    return "-" in version.partition("+")[0]


def version_key(version: str) -> Any:
    """Orders versions as https://semver.org says."""
    core, _, pre = version.partition("+")[0].partition("-")
    numbers = tuple(int(part) for part in core.split("."))
    identifiers = tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part) for part in pre.split(".")
    )
    return numbers, not pre, identifiers if pre else ()


def record_for(theme: Theme, records: Dict[str, Record]) -> Optional[Record]:
    """The record of how a theme was installed, unless it was changed by hand since."""
    record = records.get(theme.id)
    if record and theme.path.name == theme.id and record.version == theme.version:
        return record
    return None


def _text(manifest: Dict[str, Any], key: str) -> str:
    value = manifest.get(key, "")
    if not isinstance(value, str):
        raise ThemeError(f'theme.json: "{key}" must be text')
    return value.strip()


def _metric_names(metrics: Dict[str, Any], key: str) -> List[str]:
    names = metrics.get(key, [])
    if not isinstance(names, list) or not all(
        isinstance(name, str) and METRIC_PATTERN.fullmatch(name) for name in names
    ):
        raise ThemeError(
            f'theme.json: "metrics.{key}" must be a list of metric names, '
            'with "*" only at the end'
        )
    return names


def parse_manifest(text: str, path: Path) -> Theme:
    """Check a theme.json against docs/themes.md. Unknown fields are ignored."""
    try:
        manifest = json.loads(text)
    except ValueError as ex:
        raise ThemeError(f"theme.json is not valid JSON: {ex}") from ex
    if not isinstance(manifest, dict):
        raise ThemeError("theme.json must contain a JSON object")

    # First, because another version may define the other fields differently.
    api_version = manifest.get("apiVersion")
    if type(api_version) is float and api_version.is_integer():
        api_version = int(api_version)  # JSON does not tell 1.0 from 1
    if type(api_version) is not int or api_version < 1:
        raise ThemeError('theme.json: "apiVersion" must be a whole number, such as 1')
    if api_version > max(SUPPORTED_API_VERSIONS):
        raise ThemeError("This theme needs a newer version of Dashb")
    if api_version not in SUPPORTED_API_VERSIONS:
        raise ThemeError("This theme is too old for this version of Dashb")

    theme_id = manifest.get("id")
    if not is_valid_theme_id(theme_id):
        raise ThemeError(
            'theme.json: "id" must be 1-64 lowercase letters, digits or "-", '
            "starting with a letter or digit"
        )
    name = _text(manifest, "name")
    if not name:
        raise ThemeError('theme.json: "name" is missing')
    version = _text(manifest, "version")
    if not VERSION_PATTERN.fullmatch(version):
        raise ThemeError('theme.json: "version" must look like 1.2.3')
    entry = _text(manifest, "entry") or "index.html"
    # The entry is served at /theme/<id>/, so in a subfolder its relative URLs would break.
    if "/" in entry or "\\" in entry or ":" in entry:
        raise ThemeError('theme.json: "entry" must be a file next to theme.json')
    homepage = _text(manifest, "homepage")
    if homepage and not homepage.startswith(("https://", "http://")):
        raise ThemeError('theme.json: "homepage" must be a web address')
    metrics = manifest.get("metrics")
    if not isinstance(metrics, dict):
        raise ThemeError('theme.json: "metrics" is missing')

    return Theme(
        id=theme_id,
        name=name,
        path=path,
        version=version,
        api_version=api_version,
        entry=entry,
        description=_text(manifest, "description"),
        author=_text(manifest, "author"),
        homepage=homepage,
        preview=_text(manifest, "preview"),
        required_metrics=_metric_names(metrics, "required"),
        optional_metrics=_metric_names(metrics, "optional"),
    )


def load_theme(theme_dir: Path) -> Theme:
    """Read and check the theme in a folder. Raises ThemeError if it can't be used."""
    try:
        # Notepad may add a byte order mark, hence utf-8-sig.
        text = (theme_dir / "theme.json").read_text(encoding="utf-8-sig")
    except FileNotFoundError as ex:
        raise ThemeError("theme.json is missing") from ex
    except (OSError, UnicodeDecodeError) as ex:
        raise ThemeError(f"theme.json can't be read: {ex}") from ex

    theme = parse_manifest(text, theme_dir)
    for key, file in (("entry", theme.entry), ("preview", theme.preview)):
        if file and not resolve_theme_asset(theme, file):
            raise ThemeError(f'theme.json: "{key}" file not found: {file}')
    return theme


def _broken_theme(theme_dir: Path, problem: str) -> Theme:
    """An entry that tells the user why a folder's theme can't be opened."""
    theme = Theme(theme_dir.name, theme_dir.name, theme_dir, problem=problem)
    try:
        manifest = json.loads((theme_dir / "theme.json").read_text(encoding="utf-8-sig"))
        if is_valid_theme_id(manifest["id"]):
            theme = replace(theme, id=manifest["id"])
        if isinstance(manifest["name"], str):
            theme = replace(theme, name=manifest["name"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return theme


def themes_in(root: Path) -> List[Theme]:
    """The theme in every folder of root, including ones that can't be opened."""
    if not root.is_dir():
        return []

    themes: List[Theme] = []
    for theme_dir in sorted(root.iterdir()):
        # Dot folders include installs in progress.
        if not theme_dir.is_dir() or theme_dir.name.startswith("."):
            continue
        try:
            themes.append(load_theme(theme_dir))
        except ThemeError as ex:
            themes.append(_broken_theme(theme_dir, str(ex)))
    return themes


def discover_themes(theme_roots: Sequence[Path]) -> List[Theme]:
    """Scan theme_roots in order and merge by id, later roots overriding earlier ones.

    This lets a user-installed theme override a built-in theme of the same id when
    theme_roots is [builtin_root, user_root]. Exceptions: a theme that can't be opened
    never overrides one that can, and one from a registry never overrides a newer one, so
    that updating Dashb also updates its themes. Zips and copied folders were chosen
    deliberately, so they do.
    """
    by_id: Dict[str, Theme] = {}
    for root in theme_roots:
        records = read_records(root)
        # If two folders have the same id, the one named after it wins: that is where
        # installing puts themes.
        for theme in sorted(themes_in(root), key=lambda theme: theme.path.name == theme.id):
            current = by_id.get(theme.id)
            if current and not current.problem:
                record = record_for(theme, records)
                if theme.problem or (
                    record
                    and record.registry
                    and version_key(theme.version) < version_key(current.version)
                ):
                    continue
            by_id[theme.id] = theme
    return sorted(by_id.values(), key=lambda theme: theme.id)


def find_theme(theme_id: str, theme_roots: Sequence[Path]) -> Optional[Theme]:
    if not is_valid_theme_id(theme_id):
        return None
    for theme in discover_themes(theme_roots):
        if theme.id == theme_id:
            return theme
    return None


def resolve_theme_asset(theme: Theme, asset_path: str) -> Optional[Path]:
    relative_path = Path(asset_path or theme.entry)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        return None

    resolved_root = theme.path.resolve()
    resolved_asset = (theme.path / relative_path).resolve()
    if resolved_root != resolved_asset and resolved_root not in resolved_asset.parents:
        return None
    if not resolved_asset.is_file():
        return None
    return resolved_asset


def resolve_webroot_asset(webroot: Path, asset_path: str) -> Optional[Path]:
    relative_path = Path(asset_path or "index.html")
    if relative_path.is_absolute() or ".." in relative_path.parts:
        return None

    resolved_root = webroot.resolve()
    resolved_asset = (webroot / relative_path).resolve()
    if resolved_root != resolved_asset and resolved_root not in resolved_asset.parents:
        return None
    if not resolved_asset.is_file():
        return None
    return resolved_asset
