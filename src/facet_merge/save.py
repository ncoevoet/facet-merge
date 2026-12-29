"""Saving a merged photo without ever replacing a file, and remembering which sets are merged."""

import contextlib
import json
import os
import re
import secrets
import shutil
import sys
import time
from pathlib import Path

import numpy as np

from facet_merge import __version__, pictures
from facet_merge.places import settings_folder
from facet_merge.programs import Programs
from facet_merge.sets import SetSummary, exif_date
from facet_merge.settings import Format

LEAD_TAGS = ("-Make", "-Model", "-LensMake", "-LensModel", "-Artist", "-Copyright", "-GPS:all", "-OffsetTimeOriginal")
_DATE_TAGS = ("DateTimeOriginal", "CreateDate")
_PARTIAL = re.compile(r"\.facet-merge-[0-9a-f]{16}\.partial")
DAY_S = 24 * 60 * 60


class SaveError(Exception):
    """The merged photo could not be saved."""


def finish(run: Programs, merged: np.ndarray, lead: Path, taken: str | None, file_format: Format) -> Path:
    """The merged photo as a file in the work folder, with its colour profile, date, camera, lens and place."""
    if file_format == "tiff":
        ready = run.work / "ready.tif"
        pictures.write(ready, merged, pictures.LZW)
        (run.work / "srgb.icc").write_bytes(pictures.SRGB)
        profile = ["-ICC_Profile<=srgb.icc"]
    else:
        ready = run.work / "ready.jpg"
        pictures.save_jpeg(ready, merged)
        profile = []
    copied, written = [*LEAD_TAGS], [*profile, f"-Software=facet-merge {__version__}"]
    if date := exif_date(taken):  # Facet's date first: it can be one the user corrected
        written += [f"-{tag}={date}" for tag in _DATE_TAGS]
    else:
        copied += [f"-{tag}" for tag in _DATE_TAGS]
    run.exiftool(["-TagsFromFile", lead.name, *copied, ready.name], [*written, ready.name])
    return ready


def _take_name(partial: Path, target: Path) -> None:
    """Give ``partial`` the name ``target``; FileExistsError when that name is taken."""
    try:
        os.link(partial, target)
    except FileExistsError:
        raise
    except OSError:  # no hard links here: reserve the name, then move over the reservation
        os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        try:
            partial.replace(target)
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def _remove(partial: Path) -> None:
    """Remove a file of ours. One that cannot be removed now, a virus scanner may read it, goes another day."""
    with contextlib.suppress(OSError):
        partial.unlink()


def write_whole(path: Path, text: str) -> None:
    """Write a file whole or not at all, also when the disk is full."""
    new = path.with_name(f"{secrets.token_hex(8)}.new")
    try:
        new.write_text(text, encoding="utf-8")
        new.replace(path)
    finally:
        _remove(new)


def publish(ready: Path, folder: Path, stem: str) -> Path:
    """Copy the finished photo into its folder under the first free name: ``stem.jpg``, ``stem-2.jpg``, ..."""
    partial = folder / f".facet-merge-{secrets.token_hex(8)}.partial"  # the page and the command line may both save
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob(".facet-merge-*.partial"):  # from a run that was killed while it saved
            with contextlib.suppress(OSError):  # another merge may remove it at the same time
                if _PARTIAL.fullmatch(old.name) and time.time() - old.stat().st_mtime > DAY_S:
                    old.unlink()
        try:
            with ready.open("rb") as source, partial.open("xb") as copy:
                shutil.copyfileobj(source, copy, 1024 * 1024)
                copy.flush()
                os.fsync(copy.fileno())
            for number in range(1, 1000):
                target = folder / f"{stem}{'' if number == 1 else f'-{number}'}{ready.suffix}"
                with contextlib.suppress(FileExistsError):
                    _take_name(partial, target)
                    return target
        finally:
            _remove(partial)
    except OSError as error:
        raise SaveError(f"The photo cannot be saved in {folder}: {error.strerror or error}") from error
    raise SaveError(f"There is no free name for {stem} in {folder}")


class Merges:
    """Which sets were merged, into which file. Each has its own note beside the settings, so that the page and the
    command line can write at the same time."""

    def __init__(self) -> None:
        self._unreadable: set[str] = set()  # the notes that were reported
        self._folder = settings_folder() / "merges"
        self._folder.mkdir(parents=True, exist_ok=True)

    def results(self) -> dict[str, str]:
        """The merged photo of each set. One that was deleted since, or whose note is damaged, does not count."""
        found = {}
        for note in self._folder.glob("*.json"):
            try:
                result = Path(json.loads(note.read_text(encoding="utf-8"))["result"])
            except (OSError, ValueError, KeyError, TypeError) as error:
                if note.name not in self._unreadable:
                    self._unreadable.add(note.name)
                    print(f"{note} cannot be read, so its set counts as not merged: {error}", file=sys.stderr)
                continue
            try:
                deleted = not result.is_file() and result.parent.is_dir()
            except OSError:  # a drive that does not answer
                deleted = False
            if not deleted:
                found[note.stem] = str(result)
        return found

    def add(self, chosen: SetSummary, sources: list[str], result: Path) -> None:
        note = {"kind": chosen.kind, "lead": chosen.lead, "sources": sources, "result": str(result),
                "made": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        try:
            write_whole(self._folder / f"{chosen.id}.json", json.dumps(note, indent=1, ensure_ascii=False))
        except OSError as error:
            raise SaveError(f"The photo is saved as {result}, but facet-merge could not note that: {error}") from error
