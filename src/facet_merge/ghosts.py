"""Taking out ghosts: what moved between the exposures of a bracket would show once per exposure.

One frame, the base, is the truth. For every other frame a curve per colour says how bright a level of the base comes
out at that frame's exposure. Where a frame does not follow its curve, something moved, and the area is filled from
the base, brought to the frame's exposure.
"""

from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np

from facet_merge import pictures

SCALE = 4  # movement is looked for in a picture this much smaller
CLEAR = 0.09  # a difference (0 to 1) that marks a moved area
WEAK = CLEAR * 0.4  # counts only close to a clear one: a person in front of something as bright as they are
MIN_AREA = 60  # pixels of the small picture
LEVELS = 256
MIN_SAMPLES = 30


def _ellipse(size: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _curve(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """The median of y for each level of x, never falling; None when there is too little to go by."""
    level = np.clip((x * (LEVELS - 1)).astype(int), 0, LEVELS - 1)
    order = np.argsort(level, kind="stable")
    y = y[order]
    start = np.searchsorted(level[order], np.arange(LEVELS + 1))
    used = [i for i in range(LEVELS) if start[i + 1] - start[i] >= MIN_SAMPLES]
    if len(used) < 2:
        return None
    medians = [np.median(y[start[i]:start[i + 1]]) for i in used]
    return np.array(used) / (LEVELS - 1), np.maximum.accumulate(np.array(medians))


def _large_areas(mask: np.ndarray) -> np.ndarray:
    mask = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    keep: np.ndarray = np.zeros(count, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= MIN_AREA
    return keep[labels.astype(np.intp)]


def _small(picture: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """A small, slightly soft copy, and where it holds a picture at all: alignment leaves empty edges."""
    size = (picture.shape[1] // SCALE, picture.shape[0] // SCALE)
    small = cv2.resize(picture[:, :, :3], size, interpolation=cv2.INTER_AREA).astype(np.float32) / 65535
    filled = np.ones(size[::-1], bool) if picture.shape[2] == 3 \
        else cv2.resize(picture[:, :, 3], size, interpolation=cv2.INTER_NEAREST) > 0
    return cv2.GaussianBlur(small, (0, 0), 1.5), filled


def moved(frame: np.ndarray, base: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, list]:
    """Where a small frame differs from the small base by more than its exposure, and the curves base to frame."""
    difference = np.zeros(valid.shape, np.float32)
    curves = []
    for colour in range(3):
        ours, theirs = frame[:, :, colour], base[:, :, colour]
        to_frame, to_base = _curve(theirs[valid], ours[valid]), _curve(ours[valid], theirs[valid])
        if to_frame is None or to_base is None:
            return np.zeros(valid.shape, np.uint8), []
        curves.append(to_frame)
        # Both ways, because a level that is lost in one of them (white, black) says nothing there.
        difference = np.maximum(difference, np.minimum(np.abs(np.interp(theirs, *to_frame) - ours),
                                                       np.abs(np.interp(ours, *to_base) - theirs)))
    clear = _large_areas((difference > CLEAR) & valid)
    near = cv2.dilate(clear.astype(np.uint8), _ellipse(61)) > 0
    area = (clear | _large_areas((difference > WEAK) & valid & near)).astype(np.uint8)
    return cv2.dilate(cv2.morphologyEx(area, cv2.MORPH_CLOSE, _ellipse(25)), _ellipse(13)), curves


def remove_ghosts(frames: Sequence[Path], base: int) -> list[float]:
    """Repair the aligned 16-bit frames in place. Returns which share of each frame was replaced.

    Aligned TIFFs hold their place on the shared canvas, and ``pictures.write`` loses it. So all frames are written
    again when one is: they are of one size, and then all lie at the corner.
    """
    base_picture = pictures.read(frames[base])
    base_small, base_filled = _small(base_picture)
    height, width = base_picture.shape[:2]
    shares, untouched = [], [frames[base]]
    for number, path in enumerate(frames):
        if number == base:
            shares.append(0.0)
            continue
        picture = pictures.read(path)
        small, filled = _small(picture)
        area, curves = moved(small, base_small, filled & base_filled)
        shares.append(float(area.mean()))
        if not area.any():
            untouched.append(path)
            continue
        blend = cv2.GaussianBlur(cv2.resize(area.astype(np.float32), (width, height)), (0, 0), 6)
        if base_picture.shape[2] == 4:
            blend[base_picture[:, :, 3] == 0] = 0
        where = blend > 0.001
        weight = blend[where]
        for colour, curve in enumerate(curves):
            fill = np.interp(base_picture[:, :, colour][where] / 65535, *curve) * 65535
            ours = picture[:, :, colour]
            ours[where] = np.clip(ours[where] * (1 - weight) + fill * weight, 0, 65535).astype(np.uint16)
        pictures.write(path, picture)
    if any(shares):
        for path in untouched:
            pictures.write(path, pictures.read(path))
    return shares
