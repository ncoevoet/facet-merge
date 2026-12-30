"""What the page shows and starts: the sets, their previews and the merges, done by threads in the background."""

import contextlib
import os
import shutil
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from facet_merge.develop import NotSupported
from facet_merge.facet import Facet, FacetError
from facet_merge.merge import MergeError, merge, stacks_of
from facet_merge.pictures import PictureError
from facet_merge.places import Unreachable, cache_folder, local_path, result_pictures, split
from facet_merge.preview import NoPreview, make_preview
from facet_merge.programs import ProgramError, Stopped
from facet_merge.save import Merges, SaveError, Untold, is_deleted, write_whole
from facet_merge.sets import SetSummary
from facet_merge.settings import Format, Settings
from facet_merge.texts import DEFAULT, Text, in_language

# Everything that can go wrong with one set and has a message for the user.
PROBLEMS = (FacetError, MergeError, NoPreview, NotSupported, PictureError, ProgramError, SaveError, Stopped, Unreachable,
            OSError)
PREVIEW_THREADS = 2
TELL_AGAIN_S = 30  # Facet scans one new photo at a time
CLOSE_S = 5  # enough to end the programs that run; a Facet that does not answer is not waited for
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
    if not isinstance(error, PROBLEMS):
        return Text("work.unexpected", reason=repr(error))
    said = error.args[0] if error.args else ""
    return said if isinstance(said, Text) else str(error)


def _not_told(error: Exception | str) -> str:
    reason = error if isinstance(error, str) else explain(error)
    return Text("work.not_told", reason=reason)


def merge_and_note(facet: Facet, merges: Merges, chosen: SetSummary, settings: Settings,
                   report: Callable[[str, float], None], stop: threading.Event,
                   refused: dict[Path, str]) -> tuple[Path, str]:
    """Merge one set and remember it. Returns the new photo, and what went wrong after it was saved, if anything.

    A photo that Facet does not want to hear of now is added to ``refused``, as in ``tell_again``.
    The page and the command line both use this.
    """
    report(Text("step.read"), 0)
    frames = facet.frames(chosen.lead, stop)
    result = merge(chosen, frames, settings, report, stop)
    folder = split(chosen.lead)[0]
    sources = [frame.path for stack in stacks_of(chosen.kind, frames) for frame in stack]
    sources.sort(key=lambda path: split(path)[0] != folder)
    # Facet can only be told about a photo that lies beside its frames.
    beside = split(sources[0])[0] == folder and result.parent == local_path(chosen.lead, settings.folders).parent
    refused.pop(result, None)  # said of another photo that had this name
    not_noted = not_told = ""
    try:
        merges.add(chosen, sources, result, beside)
    except SaveError as error:
        not_noted = explain(error)
    if beside:
        try:
            if not tell_facet(facet, merges, Untold(result, sources), stop):
                not_told = Text("work.not_linked")
        except Exception as error:
            not_told = _not_told(error)
            if not not_noted:
                refused[result] = explain(error)
    if not_noted and not_told:  # without the note, Facet is not told again
        return result, Text("join.sentences", first=not_noted, second=not_told)
    return result, not_noted


def _still_there(facet: Facet, sources: list[str], stop: threading.Event) -> list[str]:
    """The sources that Facet still has, when a frame was deleted or moved since the merge."""
    there: set[str] = set()
    for path in sources:
        if path not in there:  # they are still one set, or were put in others
            try:
                there |= {path, *(frame.path for frame in facet.frames(path, stop))}
            except FacetError as error:
                if error.code != "not_found":
                    raise
    left = [path for path in sources if path in there]
    return left if left and split(left[0])[0] == split(sources[0])[0] else []


def tell_facet(facet: Facet, merges: Merges, one: Untold, stop: threading.Event) -> bool:
    """Tell Facet what a merged photo was made from, so that it links and scans it. False when Facet is busy or away
    and has to be told again."""
    if is_deleted(one.photo):
        return True  # there is nothing to tell, unless it lies on a drive that comes back: the note stays
    try:
        try:
            told = facet.link(one.sources, one.photo.name, stop)
        except FacetError as error:
            left = _still_there(facet, one.sources, stop) if error.code == "not_found" else []
            if left in ([], one.sources):
                raise
            told = facet.link(left, one.photo.name, stop)
        if not told:
            return False
    except Stopped:
        return False
    except FacetError as error:
        if error.passes:
            return False
        raise
    merges.told(one.photo)
    return True


def tell_again(facet: Facet, merges: Merges, stop: threading.Event, refused: dict[Path, str]) -> bool:
    """Tell Facet about the photos it had no time for or did not hear of, but not those it ``refused``: more are added
    to these, with the reason. False when it has to be told again, or at ``stop``."""
    all_told = True
    for one in merges.untold():
        if one.photo not in refused:
            if stop.is_set():
                return False
            try:
                all_told = tell_facet(facet, merges, one, stop) and all_told
            except Exception as error:  # the others go on
                refused[one.photo] = explain(error)
    return all_told


def _reason_in(note: Path) -> str:
    """Why there is no preview, from the note about it. A note that is damaged says nothing: it is tried again."""
    try:
        return Text(note.read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return ""


def merged_photos(sets: Iterable[SetSummary], merges: Merges, settings: Settings) -> dict[str, str]:
    """The merged photo of each set that has one, also when it was merged on another computer."""
    merged = merges.results()
    for one in sets:
        for made in one.made if one.id not in merged else ():
            with contextlib.suppress(Unreachable):
                photo = local_path(made, settings.folders)
                if not is_deleted(photo):
                    merged[one.id] = str(photo)
                    break
    return merged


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
        self._refused: dict[Path, str] = {}  # the merged photos Facet did not want to hear of, and why
        self._previews: dict[str, str] = {}  # why a preview failed, by set; "" for a good one
        self._wanted: list[str] = []
        self._making: set[str] = set()
        self._frames: set[str] = set()  # the sets with one frame to show until there is a preview
        self._frames_wanted: list[str] = []
        self._change = threading.Condition()
        self._closing = threading.Event()
        self._folder = cache_folder() / "previews"
        self._threads = [threading.Thread(target=one, daemon=True)
                         for one in (self._merge_all, self._frame_all, self._tell_all)]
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
        end = time.monotonic() + CLOSE_S
        for thread in self._threads:
            thread.join(timeout=max(0, end - time.monotonic()))

    def refresh(self) -> None:
        """Ask Facet for its sets again, and see which pictures are there from before."""
        found = sorted(self._facet.sets(self._closing), key=lambda one: split(one.lead), reverse=True)
        self._refused.clear()
        _remove_old({one.id for one in found})
        self._folder.mkdir(parents=True, exist_ok=True)
        there = {path.name for path in self._folder.iterdir()}
        previews: dict[str, str] = {}
        for one in found:
            picture = self._preview_path(one)
            note = picture.with_suffix(".txt")
            if note.name in there and (reason := _reason_in(note)):
                previews[one.id] = reason
            elif picture.name in there:
                previews[one.id] = ""
        with self._change:
            self.sets = OrderedDict((one.id, one) for one in found)
            self._previews = previews
            self._frames = {one.id for one in found if self._frame_path(one.id).name in there}

    def rows(self) -> list[dict]:
        with self._change:
            found = list(self.sets.values())
        merged = merged_photos(found, self._merges, self.settings)
        return [{"id": one.id, "kind": one.kind, "folder": split(one.lead)[0], "name": split(one.lead)[1],
                 "frames": one.frame_count, "merged": merged.get(one.id, "")} for one in found]

    def set_with(self, photo: str) -> str:
        """The id of the set that holds this photo or was merged into it, "" when there is none."""
        if known := self._known_set_with(photo, set()):
            return known
        try:
            frames = {frame.path for frame in self._facet.frames(photo, self._closing)}
        except FacetError as error:
            if error.code != "not_found":
                raise
            frames = set()
        if known := self._known_set_with(photo, frames):
            return known
        self.refresh()  # it was detected or merged since
        return self._known_set_with(photo, frames)

    def _known_set_with(self, photo: str, frames: set[str]) -> str:
        with self._change:
            sets = self.sets.copy()
        for one in sets.values():
            if one.lead == photo or one.lead in frames or photo in one.made:
                return one.id
        with contextlib.suppress(Unreachable):
            here = local_path(photo, self.settings.folders)
            for set_id, merged in merged_photos(sets.values(), self._merges, self.settings).items():
                if set_id in sets and Path(merged) == here:  # there are also notes of sets that Facet no longer has
                    return set_id
        return ""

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
            why = explain(error)
            if isinstance(why, Text):  # without the note it is tried again after the next start
                with contextlib.suppress(OSError):
                    write_whole(picture.with_suffix(".txt"), why.key)
            return why
        except Exception as error:
            return explain(error)
        return ""

    # Merges

    def _tell_all(self) -> None:
        while not self._closing.wait(TELL_AGAIN_S):
            before = set(self._refused)
            tell_again(self._facet, self._merges, self._closing, self._refused)
            for photo, reason in list(self._refused.items()):
                if photo not in before:  # the page has no place for one that was merged before it started
                    print(f"{photo}: {_not_told(reason)}", file=sys.stderr)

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
                FAILED, "", Text("work.set_gone"))
            with self._change:
                job.seconds = round(time.monotonic() - job.started)
                job.state, job.result, job.error = state, result, error

    def _merge(self, job: Job, chosen: SetSummary, stop: threading.Event) -> tuple[str, str, str]:
        """How the merge ended, the new file, and what went wrong."""
        def report(step: str, share: float) -> None:
            job.step, job.share = step, share

        try:
            result, problem = merge_and_note(self._facet, self._merges, chosen,
                                             replace(self.settings, format=job.format), report, stop, self._refused)
            return DONE, str(result), problem
        except Stopped:
            return STOPPED, "", ""
        except Exception as error:
            return FAILED, "", explain(error)

    def state(self, language: str = DEFAULT) -> dict:
        with self._change:
            jobs = [dict(vars(job)) for job in self._jobs.values()]
            for job in jobs:
                started = job.pop("started")
                if job["state"] == DONE and not job["error"] and (reason := self._refused.get(Path(job["result"]))):
                    job["error"] = _not_told(reason)
                if job["state"] == RUNNING:
                    job["seconds"] = round(time.monotonic() - started)
                    if self._stops[job["id"]].is_set():
                        job["step"] = Text("step.stop")
                for what in ("step", "error"):
                    job[what] = in_language(job[what], language)
            previews = {set_id: in_language(why, language) for set_id, why in self._previews.items()}
            return {"language": language, "previews": previews, "making": sorted(self._making),
                    "frames": sorted(self._frames), "jobs": jobs}
