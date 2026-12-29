"""What the page shows and starts: the sets, their previews and the merges, done by threads in the background."""

import contextlib
import os
import shutil
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from facet_merge.develop import NotSupported
from facet_merge.facet import Facet, FacetError
from facet_merge.merge import MergeError, merge
from facet_merge.pictures import PictureError
from facet_merge.places import Unreachable, cache_folder, result_pictures, split
from facet_merge.preview import NoPreview, make_preview
from facet_merge.programs import ProgramError, Stopped
from facet_merge.save import Merges, SaveError, write_whole
from facet_merge.sets import KIND_NAMES, SetSummary
from facet_merge.settings import Format, Settings

# Everything that can go wrong with one set and has a message for the user.
PROBLEMS = (FacetError, MergeError, NotSupported, PictureError, ProgramError, SaveError, Stopped, Unreachable, OSError)
PREVIEW_THREADS = 2
KEEP_S = 30 * 24 * 3600  # how long the cache keeps what belongs to a set that Facet no longer has
WAITING, RUNNING, DONE, FAILED, STOPPED = "waiting", "running", "done", "failed", "stopped"


@dataclass
class Job:
    id: str
    name: str
    format: Format
    state: str = WAITING
    step: str = ""
    share: float = 0.0
    result: str = ""
    error: str = ""
    seconds: int = 0
    started: float = 0.0


def explain(error: Exception) -> str:
    """What to tell the user about an error."""
    return str(error) if isinstance(error, PROBLEMS) else f"Something unexpected went wrong: {error!r}"


def merge_and_note(facet: Facet, merges: Merges, chosen: SetSummary, settings: Settings,
                   report: Callable[[str, float], None], stop: threading.Event) -> tuple[Path, str]:
    """Merge one set and remember it. Returns the new photo, and what went wrong after it was saved, if anything.

    The page and the command line both use this.
    """
    report("Reading the set from Facet", 0)
    frames = facet.frames(chosen.lead, stop)
    result = merge(chosen, frames, settings, report, stop)
    try:
        merges.add(chosen, [frame.path for frame in frames], result)
    except SaveError as error:
        return result, str(error)
    return result, ""


def _remove_old(known: set[str]) -> None:
    """Empty the cache of what belongs to sets that Facet no longer has. The names start with the set.

    The date of a file is the day its set was last there.
    """
    oldest = time.time() - KEEP_S
    for folder in ("previews", "results", "logs"):
        for path in (cache_folder() / folder).glob("*"):
            with contextlib.suppress(OSError):
                if path.name[:16] in known:
                    os.utime(path)
                elif path.stat().st_mtime > oldest:
                    continue
                elif path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()


class Work:
    def __init__(self, facet: Facet, settings: Settings):
        self.settings = settings
        self.sets: OrderedDict[str, SetSummary] = OrderedDict()
        self._facet = facet
        self._merges = Merges()
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._stops: dict[str, threading.Event] = {}
        self._previews: dict[str, str] = {}  # why a preview failed, by set; "" for a good one
        self._wanted: list[str] = []
        self._making: set[str] = set()
        self._frames: set[str] = set()  # the sets with one frame to show until there is a preview
        self._frames_wanted: list[str] = []
        self._change = threading.Condition()
        self._closing = threading.Event()
        self._folder = cache_folder() / "previews"
        self._threads = [threading.Thread(target=one, daemon=True) for one in (self._merge_all, self._frame_all)]
        self._threads += [threading.Thread(target=self._preview_all, daemon=True) for _ in range(PREVIEW_THREADS)]

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def close(self) -> None:
        """Stop everything. Programs that run are ended, and a photo that is not finished is not saved."""
        self._closing.set()
        with self._change:
            for stop in self._stops.values():
                stop.set()
            self._change.notify_all()
        for thread in self._threads:
            thread.join(timeout=20)

    def refresh(self) -> None:
        """Ask Facet for its sets again, and see which pictures are there from before."""
        found = sorted(self._facet.sets(self._closing), key=lambda one: split(one.lead), reverse=True)
        _remove_old({one.id for one in found})
        self._folder.mkdir(parents=True, exist_ok=True)
        there = {path.name for path in self._folder.iterdir()}
        previews = {}
        for one in found:
            picture = self._preview_path(one)
            reason = picture.with_suffix(".txt")
            if reason.name in there:
                previews[one.id] = reason.read_text(encoding="utf-8")
            elif picture.name in there:
                previews[one.id] = ""
        with self._change:
            self.sets = OrderedDict((one.id, one) for one in found)
            self._previews = previews
            self._frames = {one.id for one in found if self._frame_path(one.id).name in there}

    def rows(self) -> list[dict]:
        merged = self._merges.results()
        with self._change:
            found = list(self.sets.values())
        return [{"id": one.id, "kind": one.kind, "kind_name": KIND_NAMES.get(one.kind, one.kind),
                 "folder": split(one.lead)[0], "name": split(one.lead)[1], "frames": one.frame_count,
                 "merged": merged.get(one.id, "")} for one in found]

    # Pictures of the sets

    def _preview_path(self, chosen: SetSummary) -> Path:
        """The number of frames is in the name, so that a set that lost a frame gets a new preview."""
        return self._folder / f"{chosen.id}-{chosen.frame_count}.jpg"

    def _frame_path(self, set_id: str) -> Path:
        return self._folder / f"{set_id}-frame.jpg"

    def picture_file(self, what: str, set_id: str) -> Path | None:
        """The file of a set's ``preview``, ``frame``, ``result`` or ``large`` result, which may not exist."""
        with self._change:
            chosen = self.sets.get(set_id)
        if chosen is None:
            return None
        small, large = result_pictures(set_id)
        return {"preview": self._preview_path(chosen), "frame": self._frame_path(set_id), "result": small,
                "large": large}[what]

    def want_pictures(self, set_ids: list[str]) -> None:
        """Make these next, and forget what was asked before: the user scrolled on."""
        with self._change:
            known = [one for one in dict.fromkeys(set_ids) if one in self.sets]
            self._wanted = [one for one in known if one not in self._previews and one not in self._making]
            self._frames_wanted = [one for one in known if one not in self._frames and self._previews.get(one) != ""]
            self._change.notify_all()

    def _frame_all(self) -> None:
        """Fetch one frame of each wanted set: the one that stands for the set in Facet's gallery."""
        while not self._closing.is_set():
            with self._change:
                if not self._frames_wanted:
                    self._change.wait(1)
                    continue
                chosen = self.sets.get(self._frames_wanted.pop(0))
            if chosen is None:
                continue
            with contextlib.suppress(Exception):  # the card says why there is no preview either
                path = self._frame_path(chosen.id)
                part = path.with_suffix(".part")
                part.write_bytes(self._facet.thumbnail(chosen.lead, stop=self._closing))
                part.replace(path)
                with self._change:
                    self._frames.add(chosen.id)

    def _preview_all(self) -> None:
        while not self._closing.is_set():
            with self._change:
                if not self._wanted:
                    self._change.wait(1)
                    continue
                chosen = self.sets.get(self._wanted.pop(0))
                if chosen is None:
                    continue
                self._making.add(chosen.id)
            why = self._preview(chosen)
            with self._change:
                self._making.discard(chosen.id)
                if why is not None:
                    self._previews[chosen.id] = why

    def _preview(self, chosen: SetSummary) -> str | None:
        """Why there is no preview, "" when there is one, None when it was given up."""
        picture = self._preview_path(chosen)
        try:
            make_preview(self._facet, chosen, picture, self._closing)
        except Stopped:
            return None
        except NoPreview as error:
            with contextlib.suppress(OSError):  # without the note it is tried again after the next start
                write_whole(picture.with_suffix(".txt"), str(error))
            return str(error)
        except Exception as error:
            return explain(error)
        return ""

    # Merges

    def add_merge(self, set_id: str, file_format: Format) -> None:
        """Put a set in the queue, unless it is there already or gone."""
        with self._change:
            chosen = self.sets.get(set_id)
            job = self._jobs.get(set_id)
            if chosen is None or (job and job.state in (WAITING, RUNNING)):
                return
            self._jobs.pop(set_id, None)
            self._jobs[set_id] = Job(set_id, split(chosen.lead)[1], file_format)
            self._stops[set_id] = threading.Event()
            self._change.notify_all()

    def stop_merge(self, set_id: str) -> None:
        with self._change:
            job = self._jobs.get(set_id)
            if job and job.state == WAITING:
                job.state = STOPPED
            if job and set_id in self._stops:
                self._stops[set_id].set()

    def forget_merge(self, set_id: str) -> None:
        """Take a merge that ended off the list. Its picture stays."""
        with self._change:
            job = self._jobs.get(set_id)
            if job and job.state not in (WAITING, RUNNING):
                del self._jobs[set_id]

    def _merge_all(self) -> None:
        while not self._closing.is_set():
            with self._change:
                job = next((one for one in self._jobs.values() if one.state == WAITING), None)
                chosen = self.sets.get(job.id) if job else None
                if job is None:
                    self._change.wait(1)
                    continue
                job.started = time.monotonic()
                job.state, stop = RUNNING, self._stops[job.id]
            state, result, error = self._merge(job, chosen, stop) if chosen else (
                FAILED, "", "Facet no longer has this set")
            with self._change:
                job.seconds = round(time.monotonic() - job.started)
                job.state, job.result, job.error = state, result, error

    def _merge(self, job: Job, chosen: SetSummary, stop: threading.Event) -> tuple[str, str, str]:
        """How the merge ended, the new file, and what went wrong."""
        def report(step: str, share: float) -> None:
            job.step, job.share = step, share

        try:
            result, problem = merge_and_note(self._facet, self._merges, chosen,
                                             replace(self.settings, format=job.format), report, stop)
            return DONE, str(result), problem
        except Stopped:
            return STOPPED, "", ""
        except Exception as error:
            return FAILED, "", explain(error)

    def state(self) -> dict:
        with self._change:
            jobs = [asdict(job) for job in self._jobs.values()]
            for job in jobs:
                started = job.pop("started")
                if job["state"] == RUNNING:
                    job["seconds"] = round(time.monotonic() - started)
                    if self._stops[job["id"]].is_set():
                        job["step"] = "Stopping"
            return {"previews": dict(self._previews), "making": sorted(self._making), "frames": sorted(self._frames),
                    "jobs": jobs}
