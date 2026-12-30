"""A detected set, its frames, and what their exposures say about how to merge them."""

import hashlib
import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from typing import Any

from facet_merge.texts import Text

BRACKET, PANORAMA, HDR_PANORAMA = "bracket", "panorama", "hdr_panorama"
KIND_NAMES = {BRACKET: Text("kind.bracket"), PANORAMA: Text("kind.panorama"), HDR_PANORAMA: Text("kind.hdr_panorama")}
STACK_SIZES = (3, 5, 7, 2, 4)  # the usual first
STACK_STEP_EV = 0.6  # the exposures of a stack differ at least this much
_DATE = re.compile(r"(\d{4})[:-](\d\d)[:-](\d\d)[ T](\d\d:\d\d:\d\d)")


@dataclass(frozen=True)
class SetSummary:
    kind: str
    lead: str
    frame_count: int
    made: tuple[str, ...] = ()  # the photos Facet knows were made from this set, maybe on another computer

    @property
    def id(self) -> str:
        """Stable between runs: detection numbers its sets again, so the lead frame names the set."""
        return hashlib.sha256(f"{self.kind}\0{self.lead}".encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _number(value: Any) -> float | None:
    """A positive number from what Facet stores: 0.0125, "0.0125" or "1/80"."""
    try:
        top, _, bottom = str(value).partition("/")
        number = float(top) / float(bottom or 1)
    except (ValueError, ZeroDivisionError):
        return None
    return number if math.isfinite(number) and number > 0 else None


@dataclass(frozen=True)
class Frame:
    path: str
    taken: str | None = None
    ev_offset: float | None = None
    f_stop: float | None = None
    shutter: float | None = None
    iso: float | None = None

    @classmethod
    def of(cls, row: dict) -> "Frame":
        return cls(row["path"], row.get("date_taken"), row.get("ev_offset"), _number(row.get("f_stop")),
                   _number(row.get("shutter_speed")), _number(row.get("iso")))

    @property
    def light(self) -> float | None:
        """How much light the frame took, in EV; None without its exposure. A higher number is a brighter frame."""
        if not (self.f_stop and self.shutter and self.iso):
            return None
        return math.log2(self.shutter * self.iso / 100 / self.f_stop ** 2)


def exif_date(taken: str | None) -> str | None:
    """A date as Facet stores it, in the spelling of EXIF: ``2025:08:21 14:25:17``. None when it is not one."""
    date = _DATE.match(taken or "")
    return "{}:{}:{} {}".format(*date.groups()) if date else None


def _seconds(taken: str | None) -> float | None:
    try:
        return datetime.strptime(exif_date(taken) or "", "%Y:%m:%d %H:%M:%S").timestamp()
    except ValueError:
        return None


def _complete(values: Iterable[float | None]) -> list[float] | None:
    """The values, or None when one is missing."""
    found = list(values)
    known = [value for value in found if value is not None]
    return known if len(known) == len(found) else None


def _is_pattern(stacks: Sequence[Sequence[float]]) -> bool:
    """Whether every stack goes through its exposures in the same order, and each starts near where the last one did."""
    size = len(stacks[0])
    orders = {tuple(sorted(range(size), key=stack.__getitem__)) for stack in stacks}
    if len(orders) > 1 or any(b - a < STACK_STEP_EV for stack in stacks for a, b in pairwise(sorted(stack))):
        return False
    return all(abs(one[0] - two[0]) < min(max(one) - min(one), max(two) - min(two)) for one, two in pairwise(stacks))


def _nearest_is_middle(value: float, stack: Sequence[float]) -> bool:
    order = sorted(stack)
    return min(order, key=lambda other: abs(other - value)) == order[len(order) // 2]


def positions(frames: Sequence[Frame]) -> list[list[Frame]]:
    """The frames of an HDR panorama by the position they were taken at: stacks of exposures, or one frame each.

    The camera or the photographer may change how far the exposures of a stack are apart, and Facet may cut a set in
    the middle of a stack. A cut stack without its middle exposure is left out: it holds only a much too bright or too
    dark picture of its position. Many HDR panoramas have no stacks: the camera chose another exposure for each frame.
    """
    alone = [[frame] for frame in frames]
    light = _complete(frame.light for frame in frames)
    if light is None:
        return alone
    seconds = _complete(_seconds(frame.taken) for frame in frames)

    def pause(starts: range) -> float:
        """How long a stack takes on average, when the frames are divided at these places."""
        return sum(seconds[at + starts.step - 1] - seconds[at] for at in starts) / len(starts) if seconds else 0

    fits = []
    for size in STACK_SIZES:
        found = [starts for start in range(size) if len(starts := range(start, len(frames) - size + 1, size)) > 1
                 and _is_pattern([light[at:at + size] for at in starts])]
        if found:  # one pattern can fit at several places: a camera takes the frames of a stack without a pause
            fits.append(min(found, key=pause))
    if not fits:
        return alone
    starts = max(fits, key=lambda starts: starts.step * len(starts))
    size, start, end = starts.step, starts[0], starts[-1] + starts.step
    stacks = [list(frames[at:at + size]) for at in starts]
    if any(_nearest_is_middle(value, light[start:start + size]) for value in light[:start]):
        stacks.insert(0, list(frames[:start]))
    if any(_nearest_is_middle(value, light[end - size:end]) for value in light[end:]):
        stacks.append(list(frames[end:]))
    return stacks


def by_light(frames: Sequence[Frame]) -> list[int]:
    """The places of the frames from dark to bright."""
    light = _complete(frame.ev_offset for frame in frames) or [frame.light or 0 for frame in frames]
    return sorted(range(len(frames)), key=light.__getitem__)


def middle_exposure(frames: Sequence[Frame]) -> int:
    """The place of the frame with the middle exposure: the bracket's 0 EV, or the median of a stack."""
    if offsets := _complete(frame.ev_offset for frame in frames):
        return min(range(len(frames)), key=lambda i: abs(offsets[i]))
    return by_light(frames)[len(frames) // 2]


def preview_frames(kind: str, frames: Sequence[Frame]) -> list[Frame]:
    """The frames a preview needs: one exposure for each position of an HDR panorama."""
    if kind != HDR_PANORAMA:
        return list(frames)
    return [stack[middle_exposure(stack)] for stack in positions(frames)]
