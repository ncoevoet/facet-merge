"""The full-size merge of one set: copy, develop, align, merge, save."""

import contextlib
import json
import math
import re
import shutil
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from facet_merge import pictures
from facet_merge.develop import copy_frames, develop
from facet_merge.ghosts import remove_ghosts
from facet_merge.places import Unreachable, best_files, cache_folder, local_path, result_pictures
from facet_merge.programs import DARKTABLE, ProgramError, Programs, find
from facet_merge.save import finish, publish
from facet_merge.sets import BRACKET, HDR_PANORAMA, Frame, SetSummary, by_light, middle_exposure, positions
from facet_merge.settings import Settings
from facet_merge.texts import Text

MAX_PIXELS = 170_000_000  # what Facet opens
MAX_SIDE = 65_000  # what a JPEG can hold
DISK_PER_FRAME = 600_000_000
DAY_S = 24 * 60 * 60
CARD_VIEW = 1200
LARGE_VIEW, LARGE_VIEW_PIXELS = 12_000, 60_000_000  # what a browser can still zoom in
FEWEST_POINTS = 8  # neighbours share 10 to 25, frames that show nothing in common up to 7 by chance
LEAST_TURN = 10  # degrees to the side: 11 or more in real panoramas, up to 3 in frames that were taken above each other

Report = Callable[[str, float], None]


class MergeError(Exception):
    """A set that cannot be merged, with a reason for the user."""


def originals(frames: Sequence[Frame], settings: Settings) -> list[Path]:
    """The file to develop for each frame, on this computer."""
    files = best_files(local_path(frame.path, settings.folders) for frame in frames)
    for file in files:
        if not file.is_file():
            raise Unreachable(Text("file.missing", file=file))
    return files


def uses_darktable(settings: Settings) -> bool:
    found = settings.developer != "rawpy" and find(DARKTABLE, settings.programs) is not None
    if settings.developer == "darktable" and not found:
        raise ProgramError(Text("program.no_darktable"))
    return found


def _align(run: Programs, frames: Sequence[Frame], tiffs: Sequence[Path], *options: str) -> list[Path]:
    """The exposures of one position in line, from dark to bright: neighbours in brightness align best."""
    run.run("align_image_stack", "-m", *options, "--use-given-order", "-a", "al_",
            *(tiffs[i].name for i in by_light(frames)))
    aligned = sorted(run.work.glob("al_*.tif"))
    if len(aligned) != len(tiffs):
        raise MergeError(Text("merge.not_in_line"))
    return aligned


def _fuse(run: Programs, aligned: Sequence[Path], out: str) -> None:
    run.run("enfuse", "-o", out, *(path.name for path in aligned))
    for path in aligned:
        path.unlink()


def _merge_bracket(run: Programs, frames: Sequence[Frame], tiffs: Sequence[Path], report: Report) -> None:
    report(Text("step.align"), 0.6)
    aligned = _align(run, frames, tiffs, "-C")  # cut to what every frame shows
    run.check_stop()
    report(Text("step.ghosts"), 0.75)
    remove_ghosts(aligned, by_light(frames).index(middle_exposure(frames)))
    report(Text("step.exposures"), 0.85)
    _fuse(run, aligned, "out.tif")


def _field_of_view(run: Programs, copy: Path) -> float | None:
    """The horizontal angle of view in degrees, from the focal length and the size of the sensor."""
    run.exiftool(["-n", "-j", "-FocalLength", "-ScaleFactor35efl", "-w", "%f.json", copy.name])
    info = json.loads(copy.with_suffix(".json").read_text(encoding="utf-8"))[0]
    height, width = pictures.read(run.work / f"f{copy.stem}.tif").shape[:2]
    try:
        focal = float(info["FocalLength"]) * float(info.get("ScaleFactor35efl", 1))
    except (KeyError, ValueError):
        return None
    return 2 * math.degrees(math.atan((36 if width > height else 24) / 2 / focal)) if focal > 0 else None


def _cropped_size(project: Path) -> tuple[int, int]:
    """The width and height of a panorama whose ragged edges are cut off."""
    line = next(row for row in _lines(project) if row.startswith("p "))
    if crop := re.search(r"\bS(\d+),(\d+),(\d+),(\d+)", line):
        left, right, top, bottom = map(int, crop.groups())
        return right - left, bottom - top
    if size := re.search(r"\bw(\d+) h(\d+)", line):
        return int(size[1]), int(size[2])
    raise MergeError(Text("merge.no_size"))


def _canvas_scale(project: Path) -> int:
    """The percentage that brings the cropped panorama within the size limits: 100 when it fits."""
    width, height = _cropped_size(project)
    scale = min(1.0, math.sqrt(MAX_PIXELS / max(1, width * height)), MAX_SIDE / max(1, width, height))
    return 100 if scale == 1 else max(1, math.floor(scale * 100))


def _lines(project: Path) -> list[str]:
    return project.read_text(encoding="utf-8", errors="replace").splitlines()


def _joined_by(line: str) -> tuple[int, ...] | None:
    """The numbers of the two frames that a line of a Hugin project joins, when it is a common point."""
    point = re.match(r"c n(\d+) N(\d+)", line)
    return tuple(sorted(map(int, point.groups()))) if point else None


def drop_chance_joins(project: Path, out: Path) -> None:
    """Copy a Hugin project without the points of frames that share too few to be neighbours.

    Such points bend the whole panorama. Hugin then takes points of good joins for wrong ones and tips it over.
    """
    lines = _lines(project)
    points = Counter(map(_joined_by, lines))
    sure = [line for line in lines if (pair := _joined_by(line)) is None or points[pair] >= FEWEST_POINTS]
    out.write_text("\n".join(sure) + "\n", encoding="utf-8")


def weakest_join(project: Path) -> int:
    """The common points of the weakest join that is needed to hold all frames together: 0 when one stands alone."""
    lines = _lines(project)
    points = Counter(pair for pair in map(_joined_by, lines) if pair)
    group = list(range(sum(line.startswith("i ") for line in lines)))
    weakest = 0
    for (one, other), count in points.most_common():
        if group[one] != group[other]:
            joined, gone = group[one], group[other]
            group = [joined if number == gone else number for number in group]
            weakest = count
    return weakest if len(set(group)) == 1 else 0


def sideways_turn(project: Path) -> float:
    """How far the frames of an aligned panorama turn to the side, in degrees. Hugin levels a panorama by the directions
    to the right of its frames. They span a plane when the camera turned. When all are the same, any way up is as good."""
    to_the_right = []
    for line in _lines(project):
        if line.startswith("i "):
            angles = dict(re.findall(r" ([ypr])(-?[\d.]+(?:e-?\d+)?)", line))
            yaw, pitch, roll = (math.radians(float(angles[name])) for name in "ypr")
            to_the_right.append((math.cos(yaw) * math.cos(roll) + math.sin(yaw) * math.sin(roll) * math.sin(pitch),
                                 math.sin(roll) * math.cos(pitch),
                                 math.cos(yaw) * math.sin(roll) * math.sin(pitch) - math.sin(yaw) * math.cos(roll)))
    return math.degrees(np.linalg.svd(np.array(to_the_right), compute_uv=False)[1])


def _align_panorama(run: Programs) -> Path:
    """An aligned project from ``found.pto``, or a refusal when the common points do not hold all frames together."""
    sure, cleaned, levelled, plain = (run.work / f"{name}.pto" for name in ("sure", "cleaned", "levelled", "plain"))
    drop_chance_joins(run.work / "found.pto", sure)
    if weakest_join(sure):
        run.run("cpclean", "-o", cleaned.name, sure.name)
        if weakest_join(cleaned) < FEWEST_POINTS:  # it can throw away a good join: then look at each pair by itself
            run.run("cpclean", "-p", "-o", cleaned.name, sure.name)
    if not weakest_join(sure) or weakest_join(cleaned) < FEWEST_POINTS:
        raise MergeError(Text("merge.few_details"))
    run.run("autooptimiser", "-a", "-m", "-l", "-s", "-o", levelled.name, cleaned.name)
    if sideways_turn(levelled) >= LEAST_TURN:
        return levelled
    run.run("autooptimiser", "-a", "-m", "-s", "-o", plain.name, cleaned.name)
    return plain


def _find_joins(run: Programs, names: Sequence[str], view: float | None) -> None:
    """Make ``found.pto``, with the points that the frames have in common."""
    run.run("pto_gen", *(["-f", f"{view:.2f}"] if view else []), "-o", "frames.pto", *names)
    run.run("cpfind", "-n", "6", "--multirow", "-o", "found.pto", "frames.pto")


def _stitch(run: Programs, tiffs: Sequence[Path], view: float | None, report: Report) -> None:
    report(Text("step.details"), 0.7)
    _find_joins(run, [tiff.name for tiff in tiffs], view)
    report(Text("step.align"), 0.75)
    aligned = _align_panorama(run).name
    run.run("pano_modify", "--canvas=AUTO", "--crop=AUTO", "-o", "cropped.pto", aligned)
    if (scale := _canvas_scale(run.work / "cropped.pto")) < 100:
        run.run("pano_modify", f"--canvas={scale}%", "--crop=AUTO", "-o", "cropped.pto", aligned)
    report(Text("step.join"), 0.8)
    run.run("hugin_executor", "--stitching", "--prefix=out", "cropped.pto")


def _new_work_folder(name: str, frame_count: int) -> Path:
    base = cache_folder() / "work"
    base.mkdir(parents=True, exist_ok=True)
    for old in base.iterdir():  # what a run that was killed left behind
        with contextlib.suppress(OSError):  # another merge may remove it at the same time
            if old.is_dir() and time.time() - old.stat().st_mtime > DAY_S:
                shutil.rmtree(old, ignore_errors=True)
    free = shutil.disk_usage(base).free
    if free < (needed := frame_count * DISK_PER_FRAME):
        raise MergeError(Text("merge.disk_full", folder=base, needed=round(needed / 1e9), free=round(free / 1e9)))
    return Path(tempfile.mkdtemp(prefix=f"{name}-", dir=base))


def _merge_in(run: Programs, kind: str, stacks: Sequence[Sequence[Frame]], tiffs: Sequence[Path], report: Report,
              view: float | None) -> None:
    """Make ``out.tif`` from the developed frames, which are given by the position they were taken at."""
    if kind == BRACKET:
        _merge_bracket(run, stacks[0], tiffs, report)
        return
    joined: list[Path] = []
    left = list(tiffs)
    for number, stack in enumerate(stacks):
        files, left = left[:len(stack)], left[len(stack):]
        if len(stack) > 1:
            report(Text("step.exposures"), 0.6 + 0.1 * number / len(stacks))
            fused = run.work / f"s{number:04d}.tif"
            _fuse(run, _align(run, stack, files), fused.name)  # not cut: Hugin needs every frame of one size
            files = [fused]
        joined += files
    _stitch(run, joined, view, report)


def stacks_of(kind: str, frames: Sequence[Frame]) -> list[list[Frame]]:
    """The frames that are merged, by the position they were taken at."""
    if kind == BRACKET:
        return [list(frames)]
    return positions(frames) if kind == HDR_PANORAMA else [[frame] for frame in frames]


def merge(chosen: SetSummary, frames: Sequence[Frame], settings: Settings, report: Report,
          stop: threading.Event) -> Path:
    """Merge a set and save the new photo. Originals are only read. Returns the new file."""
    if len(frames) < 2:
        raise MergeError(Text("merge.one_frame"))
    stacks = stacks_of(chosen.kind, frames)
    frames = [frame for stack in stacks for frame in stack]
    lead = local_path(chosen.lead, settings.folders)
    files = originals(frames, settings)
    with_darktable = uses_darktable(settings)
    work = _new_work_folder(chosen.id, len(files))
    run = Programs(work, settings.programs, stop)
    done = 0

    def step() -> None:
        nonlocal done
        run.check_stop()
        done += 1  # each frame is copied, then developed
        count = len(files)
        if done < count:
            text = Text("step.copy", number=done + 1, count=count)
        elif done < 2 * count:
            text = Text("step.develop", number=done - count + 1, count=count)
        else:
            text = Text("step.merge")
        report(text, 0.3 * done / count)

    try:
        report(Text("step.copy", number=1, count=len(files)), 0)
        copies = copy_frames(files, work, step)
        tiffs = develop(run, copies, with_darktable, step)
        _merge_in(run, chosen.kind, stacks, tiffs, report,
                  None if chosen.kind == BRACKET else _field_of_view(run, copies[0]))
        report(Text("step.save"), 0.95)
        merged = pictures.without_alpha(pictures.read(work / "out.tif"))
        place = next((i for i, frame in enumerate(frames) if frame.path == chosen.lead), 0)
        ready = finish(run, merged, copies[place], frames[place].taken, settings.format)
        # Before the photo is saved: whatever goes wrong here must not hide a photo that is there.
        views = result_pictures(chosen.id)
        height, width = merged.shape[:2]
        large = min(LARGE_VIEW, int(max(height, width) * min(1, (LARGE_VIEW_PIXELS / (height * width)) ** 0.5)))
        for view, size in zip(views, (CARD_VIEW, large), strict=True):
            pictures.save_jpeg(work / view.name, merged, size)
        run.check_stop()
        folder = Path(settings.save_to) if settings.save_to else lead.parent
        saved = publish(ready, folder, lead.stem + ("_hdr" if chosen.kind == BRACKET else "_pano"))
        with contextlib.suppress(OSError):  # only now: the views of an earlier merge stay until there is a new photo
            for view in views:
                view.parent.mkdir(parents=True, exist_ok=True)
                (work / view.name).replace(view)
        return saved
    finally:
        with contextlib.suppress(OSError):  # there may be no log yet, or no room for a copy
            logs = cache_folder() / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(run.log, logs / f"{chosen.id}.txt")
        shutil.rmtree(work, ignore_errors=True)
