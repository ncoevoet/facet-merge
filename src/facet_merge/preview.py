"""A quick, small merge from Facet's thumbnails, made in its own process so that a hard set can be stopped.

``python -m facet_merge.preview KIND OUT.jpg FRAME.jpg...`` makes one picture and exits with 3 when that fails.
"""

import subprocess
import sys
import tempfile
import threading
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np

from facet_merge import pictures
from facet_merge.facet import Facet
from facet_merge.programs import ProgramError, Stopped, run_to_end
from facet_merge.sets import BRACKET, SetSummary, preview_frames
from facet_merge.texts import Text

LIMIT_S = 60
SIZE = 640
MANY_FRAMES, SMALL_SIZE = 24, 384
CALLS_A_MINUTE = 80  # of the 120 that Facet allows: the rest is for what the user is waiting for
CANNOT_BE_JOINED = 3  # exit code


class NoPreview(Exception):
    """This set cannot be previewed, now or later; a full-size merge may still work."""


def _bracket(frames: Sequence[np.ndarray]) -> np.ndarray:
    """Exposure fusion, cut to the area that every frame covers."""
    align = cv2.createAlignMTB()
    grey = [cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) for frame in frames]
    shifts = [align.calculateShift(grey[len(grey) // 2], other) for other in grey]
    height, width = grey[0].shape
    if max(abs(value) for shift in shifts for value in shift) > min(height, width) // 5:
        shifts = [(0, 0)] * len(frames)  # not a shift of the camera: the matching went wrong
    moved = [align.shiftMat(frame, shift) for frame, shift in zip(frames, shifts, strict=True)]
    left, right = max(0, *(x for x, _ in shifts)), width + min(0, *(x for x, _ in shifts))
    top, bottom = max(0, *(y for _, y in shifts)), height + min(0, *(y for _, y in shifts))
    fused = cv2.createMergeMertens().process([frame[top:bottom, left:right] for frame in moved])
    return np.clip(fused * 255, 0, 255).astype(np.uint8)


def _panorama(frames: Sequence[np.ndarray]) -> np.ndarray:
    status, picture = cv2.Stitcher.create(cv2.Stitcher_PANORAMA).stitch(frames)
    if status != cv2.Stitcher_OK:
        raise NoPreview(Text("preview.not_joined"))
    return picture


def main(arguments: Sequence[str]) -> int:
    kind, out, *files = arguments
    cv2.setNumThreads(2)  # a merge that runs at the same time needs the rest
    try:
        frames = [pictures.read(Path(file)) for file in files]
        pictures.save_jpeg(Path(out), _bracket(frames) if kind == BRACKET else _panorama(frames))
    except (NoPreview, pictures.PictureError, cv2.error) as error:
        print(error, file=sys.stderr)
        return CANNOT_BE_JOINED
    return 0


def make_preview(facet: Facet, chosen: SetSummary, out: Path, stop: threading.Event, limit_s: float = LIMIT_S) -> None:
    """Make the preview of a set as ``out``. NoPreview is final; after any other error it may work another time."""
    frames = preview_frames(chosen.kind, facet.frames(chosen.lead, stop))
    if len(frames) < 2:
        raise NoPreview(Text("merge.one_frame"))
    size = SMALL_SIZE if len(frames) > MANY_FRAMES else SIZE
    with tempfile.TemporaryDirectory(prefix="preview-", dir=out.parent) as folder:
        files = []
        for number, frame in enumerate(frames):
            while not stop.is_set() and facet.calls_lately() >= CALLS_A_MINUTE:
                stop.wait(0.5)
            if stop.is_set():
                raise Stopped("Stopped")
            files.append(Path(folder, f"{number:04d}.jpg"))
            files[-1].write_bytes(facet.thumbnail(frame.path, size, stop))
        ready = Path(folder, "out.jpg")
        # -P: a file in the folder that facet-merge was started from must not take the place of a module.
        command = [sys.executable, "-P", "-m", "facet_merge.preview", chosen.kind, str(ready), *map(str, files)]
        code = run_to_end(Text("preview.name"), command, stop, limit_s, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if code == CANNOT_BE_JOINED:
            raise NoPreview(Text("preview.not_joined"))
        if code:
            raise ProgramError(Text("program.failed", name=Text("preview.name"), reason=Text("program.exit_code", code=code)))
        ready.replace(out)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
