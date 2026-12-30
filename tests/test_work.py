"""The threads behind the page, without the page."""

import os
import shutil
import threading
import time

import pytest
from conftest import TOKEN, wait_for

from facet_merge import work as work_module
from facet_merge.facet import Facet, FacetError
from facet_merge.places import cache_folder, result_pictures
from facet_merge.preview import NoPreview
from facet_merge.programs import TookTooLong
from facet_merge.sets import Frame
from facet_merge.settings import Settings
from facet_merge.texts import Text
from facet_merge.work import Work, merge_and_note, tell_again


@pytest.fixture
def new_work(fake_facet):
    """Starts the program again: the same cache, nothing in memory."""
    fake_facet.sets = {"/p/a.jpg": ("bracket", [{"path": "/p/a.jpg"}, {"path": "/p/b.jpg"}])}
    fake_facet.thumbnails["/p/a.jpg"] = b"one frame"
    started = []

    def start(settings: Settings = Settings()) -> Work:
        work = Work(Facet(fake_facet.url, TOKEN), settings)
        work.refresh()
        work.start()
        started.append(work)
        return work
    yield start
    for work in started:
        work.close()


def test_a_reason_that_did_not_fit_on_the_disk_is_no_preview(new_work, monkeypatch):
    def fail(*_):
        raise NoPreview(Text("preview.not_joined"))

    def write_nothing(path, *_, **__):
        path.touch()
        raise OSError("disk full")
    tries = []
    for full in (True, False):
        with monkeypatch.context() as patch:
            patch.setattr(work_module, "make_preview", lambda *_: (tries.append(1), fail()))
            if full:
                patch.setattr(work_module.Path, "write_text", write_nothing)
            work = new_work()
            set_id = next(iter(work.sets))
            assert work.state()["previews"] == {}
            work.want_pictures([set_id])
            assert wait_for(lambda shown=work.state: shown()["previews"].get(set_id))
            assert wait_for(lambda making=work.state: not making()["making"])
    assert len(tries) == 2


@pytest.mark.parametrize(("error", "is_final"), [
    (NoPreview(Text("preview.not_joined")), True), (TookTooLong("The preview was stopped"), False),
    (FacetError("Facet cannot be reached"), False), (RuntimeError("a mistake of ours"), False),
])
def test_only_a_set_that_cannot_be_joined_is_never_tried_again(new_work, monkeypatch, error, is_final):
    tries = []

    def fail(*_):
        tries.append(1)
        raise error
    monkeypatch.setattr(work_module, "make_preview", fail)
    for count in (1, 1 if is_final else 2):
        work = new_work()
        set_id = next(iter(work.sets))
        work.want_pictures([set_id])
        assert wait_for(lambda shown=work.state: str(error) in shown()["previews"].get(set_id, ""))
        assert len(tries) == count


def test_a_note_in_the_words_of_an_older_version_is_not_shown(new_work, monkeypatch):
    monkeypatch.setattr(work_module, "make_preview", lambda facet, chosen, out, stop: out.write_bytes(b"the preview"))
    work = new_work()
    chosen = next(iter(work.sets.values()))
    note = work._preview_path(chosen).with_suffix(".txt")
    note.write_text("The small pictures could not be joined", encoding="utf-8")
    assert new_work().state()["previews"] == {}
    note.write_text("preview.not_joined", encoding="utf-8")
    assert new_work().state("fr")["previews"] == {chosen.id: "Les petites images n'ont pas pu être assemblées"}


def test_a_damaged_note_is_no_note(new_work, monkeypatch):
    monkeypatch.setattr(work_module, "make_preview", lambda facet, chosen, out, stop: out.write_bytes(b"the preview"))
    work = new_work()
    note = work._preview_path(next(iter(work.sets.values()))).with_suffix(".txt")
    for damaged in (b"\xff\xfe", b"", b"facet.http"):  # the last one is a text with a gap
        note.write_bytes(damaged)
        assert new_work().state()["previews"] == {}
    note.unlink()
    note.mkdir()
    assert new_work().state()["previews"] == {}


def test_the_page_goes_on_after_a_merge_that_went_wrong(new_work, fake_facet, monkeypatch):
    fake_facet.sets["/p/c.jpg"] = ("bracket", [{"path": "/p/c.jpg"}])

    def fail(*_):
        raise RuntimeError("a mistake of ours")
    monkeypatch.setattr(work_module, "merge", fail)
    work = new_work()
    for set_id in work.sets:
        work.add_merge(set_id, "jpeg")
    assert wait_for(lambda: [job["state"] for job in work.state()["jobs"]] == ["failed", "failed"])
    assert "a mistake of ours" in work.state()["jobs"][0]["error"]


def test_a_photo_that_was_saved_is_never_called_failed(new_work, monkeypatch, tmp_path):
    work = new_work()
    monkeypatch.setattr(work_module, "merge", lambda *_: tmp_path / "a_hdr.jpg")
    shutil.rmtree(cache_folder().parent / "merges")  # so that the merge cannot be noted
    result, problem = merge_and_note(work._facet, work._merges, next(iter(work.sets.values())),
                                     Settings(folders={"/p": str(tmp_path)}), lambda *_: None, work._closing, {})
    assert result == tmp_path / "a_hdr.jpg"
    assert "could not note that" in problem


@pytest.fixture
def merged(monkeypatch, tmp_path):
    """Merges at once, beside the frames that Facet has under /p."""
    monkeypatch.setattr(work_module, "TELL_AGAIN_S", 0.05)
    result = tmp_path / "photos" / "b_hdr.jpg"
    result.parent.mkdir()

    def merge(*_):
        result.touch()
        return result
    monkeypatch.setattr(work_module, "merge", merge)
    return result


def _merge_first(work: Work) -> dict:
    work.add_merge(next(iter(work.sets)), "jpeg")
    assert wait_for(lambda: work.state()["jobs"][0]["state"] in ("done", "failed"))
    return work.state()["jobs"][0]


@pytest.fixture
def frames(fake_facet, new_work):
    """The frame that stands for the set is not the first one."""
    fake_facet.sets = {"/p/b.jpg": ("bracket", [{"path": "/p/a.jpg"}, {"path": "/p/b.jpg"}, {"path": "/p/c.jpg"}])}


def _links(fake_facet) -> list[dict]:
    return [arguments for name, arguments in fake_facet.calls if name == "link_made_from"]


def test_facet_is_told_once_what_a_photo_was_made_from(new_work, fake_facet, merged, frames):
    work = new_work(Settings(folders={"/p": str(merged.parent)}))
    job = _merge_first(work)
    assert (job["result"], job["error"]) == (str(merged), "")
    assert _links(fake_facet) == [{"sources": ["/p/a.jpg", "/p/b.jpg", "/p/c.jpg"], "name": "b_hdr.jpg"}]
    assert work._merges.untold() == []


def test_a_photo_saved_elsewhere_is_none_of_facets(new_work, fake_facet, merged, frames, tmp_path):
    work = new_work(Settings(folders={"/p": str(tmp_path / "other")}))
    assert _merge_first(work)["error"] == ""
    assert _links(fake_facet) == work._merges.untold() == []


def test_a_busy_facet_is_told_again(new_work, fake_facet, merged, frames):
    fake_facet.busy = True
    work = new_work(Settings(folders={"/p": str(merged.parent)}))
    assert _merge_first(work)["error"] == ""
    assert wait_for(lambda: len(_links(fake_facet)) > 2)
    fake_facet.busy = False
    assert wait_for(lambda: work._merges.untold() == [])


def test_a_photo_stays_when_facet_does_not_want_to_hear_of_it(new_work, fake_facet, merged, frames):
    refused = {"ok": False, "error": "forbidden_level", "message": "link_made_from needs edition"}
    fake_facet.before = lambda name, _: refused if name == "link_made_from" else None
    work = new_work(Settings(folders={"/p": str(merged.parent)}))
    job = _merge_first(work)
    assert (job["state"], job["result"]) == ("done", str(merged))
    assert "is saved" in job["error"] and "needs edition" in job["error"]
    fake_facet.before = lambda *_: None
    time.sleep(0.3)
    assert len(_links(fake_facet)) == 1, "it is not asked again before a refresh"
    work.refresh()
    assert wait_for(lambda: work._merges.untold() == [])
    assert work.state()["jobs"][0]["error"] == "", "it was told"


@pytest.mark.parametrize("away", [502, {"ok": False, "error": "library_busy", "message": "retry in a moment"}])
def test_a_facet_that_is_away_for_a_moment_is_told_later(new_work, fake_facet, merged, frames, away):
    fake_facet.before = lambda name, _: away if name == "link_made_from" else None
    work = new_work(Settings(folders={"/p": str(merged.parent)}))
    assert _merge_first(work)["error"] == ""
    assert wait_for(lambda: len(_links(fake_facet)) > 2)
    fake_facet.before = lambda *_: None
    assert wait_for(lambda: work._merges.untold() == [])
    assert list(fake_facet.made) == ["/p/b_hdr.jpg"]


def _merge_untold(work: Work, fake_facet) -> None:
    """Merge the first set while Facet is busy, without the thread that tells it later."""
    fake_facet.busy = True
    assert _merge_first(work)["error"] == ""
    fake_facet.busy = False
    fake_facet.calls.clear()
    fake_facet.made.clear()


def _tell(work: Work) -> dict:
    refused: dict = {}
    assert tell_again(work._facet, work._merges, work._closing, refused)
    return refused


@pytest.fixture
def quiet_work(new_work, merged, frames, monkeypatch) -> Work:
    """Its thread does not tell Facet anything during the test."""
    monkeypatch.setattr(work_module, "TELL_AGAIN_S", 60)
    return new_work(Settings(folders={"/p": str(merged.parent)}))


@pytest.mark.parametrize(("gone", "left"), [("/p/a.jpg", ["/p/b.jpg", "/p/c.jpg"]), ("/p/b.jpg", ["/p/a.jpg", "/p/c.jpg"])])
def test_a_frame_that_left_facet_does_not_keep_the_others_from_being_linked(quiet_work, fake_facet, gone, left):
    _merge_untold(quiet_work, fake_facet)
    fake_facet.sets = {left[0]: ("bracket", [{"path": path} for path in left])}
    assert _tell(quiet_work) == {}
    assert _links(fake_facet)[-1] == {"sources": left, "name": "b_hdr.jpg"}
    assert quiet_work._merges.untold() == []


def test_the_frames_of_a_set_that_was_taken_apart_are_all_linked(quiet_work, fake_facet):
    """Facet has two of the three frames, each on its own."""
    _merge_untold(quiet_work, fake_facet)
    fake_facet.sets = {path: ("bracket", [{"path": path}]) for path in ("/p/a.jpg", "/p/c.jpg")}
    assert _tell(quiet_work) == {}
    assert _links(fake_facet)[-1] == {"sources": ["/p/a.jpg", "/p/c.jpg"], "name": "b_hdr.jpg"}


def test_a_photo_that_has_to_wait_does_not_hold_up_the_others(quiet_work, fake_facet, merged):
    _merge_untold(quiet_work, fake_facet)
    other = merged.with_name("c_hdr.jpg")
    other.touch()
    quiet_work._merges.add(next(iter(quiet_work.sets.values())), ["/p/a.jpg", "/p/b.jpg"], other, True)
    for late in (merged, other):
        busy = {"ok": False, "error": "outcome_unknown", "message": "retry in a moment"}
        fake_facet.before = lambda name, arguments, late=late: busy if arguments.get("name") == late.name else None
        fake_facet.made.clear()
        assert not tell_again(quiet_work._facet, quiet_work._merges, quiet_work._closing, {})
        assert late.name not in str(fake_facet.made)
        if late is merged:
            assert list(fake_facet.made) == ["/p/c_hdr.jpg"]
            quiet_work._merges.add(next(iter(quiet_work.sets.values())), ["/p/a.jpg", "/p/b.jpg"], other, True)
    assert list(fake_facet.made) == ["/p/b_hdr.jpg"]


def test_a_facet_that_is_away_while_it_is_asked_for_the_frames_is_told_later(quiet_work, fake_facet):
    _merge_untold(quiet_work, fake_facet)
    fake_facet.sets = {"/p/b.jpg": ("bracket", [{"path": "/p/b.jpg"}, {"path": "/p/c.jpg"}])}
    fake_facet.before = lambda name, _: 502 if name == "get_set" else None
    refused: dict = {}
    assert not tell_again(quiet_work._facet, quiet_work._merges, quiet_work._closing, refused)
    assert (len(quiet_work._merges.untold()), refused) == (1, {})


def test_a_photo_whose_frames_all_left_facet_is_refused(quiet_work, fake_facet, merged):
    _merge_untold(quiet_work, fake_facet)
    fake_facet.sets = {}
    assert _tell(quiet_work) == {merged: "No such set"}


def test_facet_hears_of_a_photo_that_is_gone_only_when_it_is_back(quiet_work, fake_facet, merged):
    """It can be deleted, or lie on a drive that is not there: that folder is empty then."""
    _merge_untold(quiet_work, fake_facet)
    merged.unlink()
    assert _tell(quiet_work) == {}
    assert fake_facet.calls == []
    merged.touch()
    assert _tell(quiet_work) == {}
    assert (list(fake_facet.made), quiet_work._merges.untold()) == (["/p/b_hdr.jpg"], [])


def test_facet_is_told_of_a_photo_that_could_not_be_noted(quiet_work, fake_facet):
    shutil.rmtree(cache_folder().parent / "merges")
    assert "could not note that" in _merge_first(quiet_work)["error"]
    assert list(fake_facet.made) == ["/p/b_hdr.jpg"]


def test_a_photo_that_could_be_neither_noted_nor_told_says_both(quiet_work, fake_facet):
    fake_facet.busy = True
    shutil.rmtree(cache_folder().parent / "merges")
    error = _merge_first(quiet_work)["error"]
    assert "could not note that" in error and "Facet does not know yet" in error


def test_the_page_says_when_facet_refuses_a_photo_later(new_work, fake_facet, merged, frames, capsys):
    fake_facet.busy = True
    work = new_work(Settings(folders={"/p": str(merged.parent)}))
    assert _merge_first(work)["error"] == ""
    fake_facet.before = lambda name, _: {"ok": False, "error": "forbidden_level", "message": "needs edition"} \
        if name == "link_made_from" else None
    assert wait_for(lambda: "needs edition" in work.state()["jobs"][0]["error"])
    assert work.state()["jobs"][0]["state"] == "done"
    assert "b_hdr.jpg" in capsys.readouterr().err


def test_closing_does_not_wait_for_a_facet_that_does_not_answer(new_work, fake_facet, monkeypatch):
    monkeypatch.setattr(work_module, "CLOSE_S", 0.5)
    answer = threading.Event()
    fake_facet.before = lambda name, _: (answer.wait(10), None)[1] if name in ("get_set", "get_thumbnail") else None
    work = new_work()
    work.want_pictures(list(work.sets))
    work.add_merge(next(iter(work.sets)), "jpeg")
    assert wait_for(lambda: len(fake_facet.calls) >= 4)
    started = time.monotonic()
    work.close()
    took = time.monotonic() - started
    answer.set()
    assert took < 1.5


def test_closing_does_not_wait_until_facet_heard_of_every_photo(quiet_work, fake_facet):
    _merge_untold(quiet_work, fake_facet)
    quiet_work._closing.set()
    assert not tell_again(quiet_work._facet, quiet_work._merges, quiet_work._closing, {})
    assert fake_facet.calls == []


def test_frames_that_were_left_out_are_no_sources(quiet_work, fake_facet, monkeypatch):
    monkeypatch.setattr(work_module, "stacks_of", lambda kind, frames: [frames[1:2], frames[2:]])
    _merge_first(quiet_work)
    assert _links(fake_facet) == [{"sources": ["/p/b.jpg", "/p/c.jpg"], "name": "b_hdr.jpg"}]


@pytest.mark.parametrize(("used", "sources"), [
    (["/p/raw/a.jpg", "/p/b.jpg", "/p/c.jpg"], ["/p/b.jpg", "/p/c.jpg", "/p/raw/a.jpg"]),
    (["/p/raw/a.jpg"], None),
])
def test_facet_looks_for_the_photo_in_the_folder_of_the_first_source(quiet_work, fake_facet, monkeypatch, used, sources):
    """And it is not told when no frame that was used lies there."""
    fake_facet.sets = {"/p/b.jpg": ("bracket", [{"path": path} for path in ("/p/raw/a.jpg", "/p/b.jpg", "/p/c.jpg")])}
    monkeypatch.setattr(work_module, "stacks_of", lambda *_: [[Frame(path)] for path in used])
    assert _merge_first(quiet_work)["error"] == ""
    assert _links(fake_facet) == ([{"sources": sources, "name": "b_hdr.jpg"}] if sources else [])
    assert quiet_work._merges.untold() == []


def test_a_set_merged_on_another_computer_counts_until_its_photo_is_deleted(new_work, fake_facet, merged, frames):
    work = new_work(Settings(folders={"/p": str(merged.parent)}))
    assert work.rows()[0]["merged"] == ""
    fake_facet.made["/p/b_hdr.jpg"] = {"/p/b.jpg"}
    merged.touch()
    work.refresh()
    assert work.rows()[0]["merged"] == str(merged)
    fake_facet.made["/p/b_hdr-2.jpg"] = {"/p/b.jpg"}
    work.refresh()
    assert work.rows()[0]["merged"] == str(merged), "the second one was deleted, the first one is there"
    merged.unlink()
    assert work.rows()[0]["merged"] == ""


def test_sets_come_folder_by_folder_newest_first(new_work, fake_facet):
    rows = [{"path": "x"}, {"path": "y"}]
    fake_facet.sets = {path: ("bracket", rows) for path in ("/2024/a.jpg", "/2025/a.jpg", "/2025/b/c.jpg",
                                                            "/2025/z.jpg", "/2025/b.jpg")}
    assert [(row["folder"], row["name"]) for row in new_work().rows()] == [
        ("/2025/b", "c.jpg"), ("/2025", "z.jpg"), ("/2025", "b.jpg"), ("/2025", "a.jpg"), ("/2024", "a.jpg")]


def test_the_cache_forgets_sets_that_facet_no_longer_has(new_work):
    known, gone, recent = next(iter(new_work().sets)), "0" * 16, "1" * 16
    paths = [path for set_id in (known, gone, recent) for path in (
        cache_folder() / "previews" / f"{set_id}-2.jpg", *result_pictures(set_id),
        cache_folder() / "logs" / f"{set_id}.txt")]
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        if recent not in path.name:
            os.utime(path, (time.time() - work_module.KEEP_S - 60,) * 2)
    new_work()
    assert [path for path in paths if not path.exists()] == [path for path in paths if gone in path.name]
    # The time runs from the day the set was last there, not from the day its pictures were made.
    assert all(path.stat().st_mtime > time.time() - 60 for path in paths if known in path.name)
