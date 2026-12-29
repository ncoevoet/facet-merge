"""Turning the frames of a set into 16-bit TIFF files that differ only in what the camera saw.

Works on copies. All RAW files of a set are developed alike: with one darktable edit, or with one white balance and
one brightness. Otherwise the joins between the frames would show.
"""

import re
import shutil
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np
import rawpy

from facet_merge import pictures
from facet_merge.places import PICTURE_ENDINGS, RAW_ENDINGS
from facet_merge.programs import DARKTABLE, Programs

# Steps of a darktable edit that belong to one photo. ``rawprepare`` holds the black level of its own photo: another
# frame, taken at another ISO, turns black with it. The others crop, straighten or repair one picture.
ONE_PHOTO_STEPS = frozenset({"rawprepare", "crop", "clipping", "ashift", "retouch", "spots", "liquify"})
EXPOSURE_TAGS = ("-Make", "-Model", "-FocalLength", "-FNumber", "-ExposureTime", "-ISO")
DARKTABLE_LIMIT_S = 600
_STEP = re.compile(r'<rdf:li\b[^>]*?darktable:operation="([^"]*)"[^>]*?/>', re.S)


class NotSupported(Exception):
    """A frame in a format that cannot be merged."""


def edit_steps(sidecar: Path) -> int:
    try:
        return len(_STEP.findall(sidecar.read_text(encoding="utf-8", errors="replace")))
    except FileNotFoundError:
        return 0


def shared_edit(xmp: str) -> str:
    """A darktable edit that fits every frame of a set: without the steps that belong to one photo."""
    end = re.search(r'darktable:history_end="(\d+)"', xmp)
    active = int(end[1]) if end else 0
    gone = gone_active = 0
    for step in list(_STEP.finditer(xmp)):
        text = step[0]
        number = re.search(r'darktable:num="(\d+)"', text)
        if step[1] in ONE_PHOTO_STEPS:
            xmp = xmp.replace(text, "", 1)
            gone += 1
            gone_active += number is not None and int(number[1]) < active
        elif gone and number:  # darktable numbers the steps without gaps
            xmp = xmp.replace(text, text.replace(number[0], f'darktable:num="{int(number[1]) - gone}"', 1), 1)
    if end:
        xmp = xmp.replace(end[0], f'darktable:history_end="{active - gone_active}"', 1)
    return xmp


def _darktable(run: Programs, frame: str, edit: str | None, out: str) -> None:
    run.run(DARKTABLE, frame, *([edit] if edit else []), out, "--icc-type", "SRGB", "--apply-custom-presets", "false",
            "--core", "--configdir", "darktable", "--cachedir", "darktable/cache", "--library", ":memory:",
            "--disable-opencl", "--conf", "write_sidecar_files=never", "--conf", "plugins/imageio/format/tiff/bpp=16",
            "--conf", "plugins/imageio/format/tiff/compress=0", limit_s=DARKTABLE_LIMIT_S)
    if not (run.work / out).is_file():
        raise NotSupported(f"darktable did not develop a frame: {run.last_words()}")


def _develop_with_darktable(run: Programs, raws: Sequence[Path], step: Callable[[], None]) -> None:
    middle = raws[len(raws) // 2]
    best = max(raws, key=lambda raw: (edit_steps(_sidecar(raw)), raw == middle))
    if edit_steps(_sidecar(best)):
        edit = _sidecar(best).read_text(encoding="utf-8", errors="replace")
    else:  # nobody edited these photos: use what darktable would do with the middle one
        _darktable(run, middle.name, None, "first.tif")
        run.exiftool(["-b", "-xmp", "-w", "%f.xmp", "first.tif"])
        edit = (run.work / "first.xmp").read_text(encoding="utf-8", errors="replace")
        (run.work / "first.tif").unlink()
    (run.work / "shared.xmp").write_text(shared_edit(edit), encoding="utf-8")
    for raw in raws:
        _sidecar(raw).unlink(missing_ok=True)
        _darktable(run, raw.name, "shared.xmp", f"{raw.stem}.tif")
        step()


def _sidecar(raw: Path) -> Path:
    return raw.with_name(raw.name + ".xmp")


@contextmanager
def _opened(path: Path) -> Iterator[rawpy.RawPy]:
    """A RAW file for the built-in converter."""
    try:
        with rawpy.imread(str(path)) as raw:
            yield raw
    except rawpy.LibRawError as error:
        reason = error.args[0].decode(errors="replace") if error.args else "it is damaged"
        raise NotSupported(f"{path.name} cannot be developed: {reason}") from error


def _develop_with_rawpy(run: Programs, raws: Sequence[Path], step: Callable[[], None]) -> None:
    with _opened(raws[len(raws) // 2]) as raw:
        white = list(raw.camera_whitebalance)
        small = raw.postprocess(user_wb=white, no_auto_bright=True, output_bps=16, half_size=True, gamma=(1, 1),
                                highlight_mode=rawpy.HighlightMode.Blend)
        bright = _brightness_of_camera(raw, small)
    for path in raws:
        run.check_stop()
        with _opened(path) as raw:
            picture = raw.postprocess(user_wb=white, no_auto_bright=True, bright=bright, output_bps=16,
                                      highlight_mode=rawpy.HighlightMode.Blend)
        pictures.write(path.with_suffix(".tif"), cv2.cvtColor(picture, cv2.COLOR_RGB2BGR))
        step()


def _brightness_of_camera(raw: rawpy.RawPy, small: np.ndarray) -> float:
    """How much brighter the camera's own preview is than ``small``, a plain conversion in linear light."""
    try:
        thumb = raw.extract_thumb()
    except rawpy.LibRawError:
        return 1.0
    preview = cv2.imdecode(np.frombuffer(thumb.data, np.uint8), cv2.IMREAD_GRAYSCALE) \
        if thumb.format == rawpy.ThumbFormat.JPEG else None
    if preview is None:
        return 1.0
    ours = float(np.median(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY))) / 65535
    camera = float(np.median(preview)) / 255
    linear = camera / 4.5 if camera < 0.081 else ((camera + 0.099) / 1.099) ** 2.222  # LibRaw's own curve, undone
    return float(np.clip(linear / max(ours, 0.0001), 0.5, 6))


def copy_frames(files: Sequence[Path], work: Path, step: Callable[[], None]) -> list[Path]:
    """Copies under plain names (``0001.cr3``), so that no program ever opens an original."""
    copies = []
    for number, file in enumerate(files, 1):
        ending = file.suffix.lower()
        if ending not in RAW_ENDINGS | PICTURE_ENDINGS:
            raise NotSupported(f"{file.name}: {ending or 'this kind of'} files cannot be merged yet, only RAW, "
                               "JPEG, PNG and TIFF. A RAW of the same name beside it would be used.")
        copy = work / f"{number:04d}{ending}"
        shutil.copyfile(file, copy)
        if ending in RAW_ENDINGS and _sidecar(file).is_file():
            shutil.copyfile(_sidecar(file), _sidecar(copy))
        copies.append(copy)
        step()
    return copies


def develop(run: Programs, copies: Sequence[Path], with_darktable: bool, step: Callable[[], None]) -> list[Path]:
    """One 16-bit TIFF per frame, with the exposure tags Hugin reads. Calls ``step`` after each."""
    raws = [copy for copy in copies if copy.suffix in RAW_ENDINGS]
    if raws:
        (_develop_with_darktable if with_darktable else _develop_with_rawpy)(run, raws, step)
    developed = []
    for number, copy in enumerate(copies, 1):
        tiff = run.work / f"f{number:04d}.tif"
        if copy.suffix in RAW_ENDINGS:
            copy.with_suffix(".tif").replace(tiff)
        else:
            read = pictures.read_tiff if copy.suffix in (".tif", ".tiff") else pictures.read_camera_picture
            pictures.write(tiff, read(copy))
            step()
        developed.append(tiff)
    run.exiftool(*(["-all=", "-TagsFromFile", copy.name, *EXPOSURE_TAGS, tiff.name]
                   for copy, tiff in zip(copies, developed, strict=True)))
    return developed
