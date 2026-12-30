"""Where things are: this program's own folders, and the photo a Facet path means on this computer.

Facet may run on another computer, with another system: it can say ``\\\\nas\\photos\\a.cr3`` for a file that is
``/mnt/photos/a.cr3`` here, or the other way round.
"""

import os
import re
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

from facet_merge.texts import Text

APP = "facet-merge"
HOME_ENV = "FACET_MERGE_HOME"
RAW_ENDINGS = frozenset({".cr2", ".cr3", ".nef", ".arw", ".raf", ".rw2", ".dng", ".orf", ".srw", ".pef"})
PICTURE_ENDINGS = frozenset({".jpg", ".jpeg", ".png", ".tif", ".tiff"})
_WINDOWS_PATH = re.compile(r"[A-Za-z]:[\\/]|\\\\")


class Unreachable(Exception):
    """A photo that this computer cannot open."""


def _own_folder(windows: str, windows_default: str, mac: str, xdg: str, xdg_default: str) -> Path:
    if home := os.environ.get(HOME_ENV):
        return Path(home)
    if sys.platform == "win32":
        return Path(os.environ.get(windows) or Path.home() / windows_default) / APP
    if sys.platform == "darwin":
        return Path.home() / mac / APP
    return Path(os.environ.get(xdg) or Path.home() / xdg_default) / APP


def settings_folder() -> Path:
    return _own_folder("APPDATA", "AppData/Roaming", "Library/Application Support", "XDG_CONFIG_HOME", ".config")


def cache_folder() -> Path:
    """Previews, and the copies a merge works on. Everything in it can be deleted."""
    return _own_folder("LOCALAPPDATA", "AppData/Local", "Library/Caches", "XDG_CACHE_HOME", ".cache") / "cache"


def is_windows_path(path: str) -> bool:
    return _WINDOWS_PATH.match(path) is not None


def _parts(path: str) -> list[str]:
    # A backslash is a separator in a Windows path only: elsewhere it can be part of a name.
    return [part for part in re.split(r"[\\/]+" if is_windows_path(path) else "/+", path) if part]


def split(path: str) -> tuple[str, str]:
    """The folder and the file name of a path as Facet spells it."""
    at = max(path.rfind("/"), path.rfind("\\") if is_windows_path(path) else -1)
    return path[:at], path[at + 1:]


def result_pictures(set_id: str) -> tuple[Path, Path]:
    """The small and the large view of a merged photo that the page shows."""
    folder = cache_folder() / "results"
    return folder / f"{set_id}.jpg", folder / f"{set_id}-large.jpg"


def below(path: str, folder: str) -> list[str] | None:
    """The parts of ``path`` under ``folder``, or None when it is elsewhere."""
    if is_windows_path(path) != is_windows_path(folder):
        return None
    ours, base = _parts(path), _parts(folder)
    same = (lambda a, b: a.casefold() == b.casefold()) if is_windows_path(path) else (lambda a, b: a == b)
    if len(ours) <= len(base) or not all(map(same, ours, base)):
        return None
    return ours[len(base):]


def local_path(path: str, folders: Mapping[str, str]) -> Path:
    """The file Facet calls ``path``, as this computer names it. The longest matching folder wins."""
    if ".." in _parts(path):
        raise Unreachable(Text("file.not_plain", file=path))
    for theirs in sorted(folders, key=lambda folder: len(_parts(folder)), reverse=True):
        rest = below(path, theirs)
        if rest is None:
            continue
        if sys.platform == "win32" and any("\\" in part or ":" in part for part in rest):
            # Letters of a name where Facet runs, but here they would lead to another folder or drive.
            raise Unreachable(Text("file.windows_name", file=path))
        return Path(folders[theirs], *rest)
    if is_windows_path(path) != (sys.platform == "win32"):
        raise Unreachable(Text("file.other_computer", folder=split(path)[0]))
    return Path(path)


def _raws_in(folder: Path) -> dict[str, str]:
    """The RAW files of a folder, by their name without its ending."""
    try:
        with os.scandir(folder) as entries:
            raws = sorted((Path(e.name) for e in entries if Path(e.name).suffix.lower() in RAW_ENDINGS), reverse=True)
    except OSError as error:
        raise Unreachable(Text("file.not_read_because", file=folder, reason=error.strerror)) from error
    return {raw.stem.casefold(): raw.name for raw in raws}


def best_files(photos: Iterable[Path]) -> list[Path]:
    """The file to develop for each photo: itself when it is a RAW, else a RAW of the same name beside it, else itself.

    Each folder is listed once: that is slow on a network drive.
    """
    raws: dict[Path, dict[str, str]] = {}
    files = []
    for photo in photos:
        if photo.suffix.lower() not in RAW_ENDINGS:
            if photo.parent not in raws:
                raws[photo.parent] = _raws_in(photo.parent)
            photo = photo.with_name(raws[photo.parent].get(photo.stem.casefold(), photo.name))
        files.append(photo)
    return files
