"""The threads behind the page, without the page."""

import os
import time

import pytest
from conftest import TOKEN, wait_for

from facet_merge import work as work_module
from facet_merge.facet import Facet, FacetError
from facet_merge.places import cache_folder, result_pictures
from facet_merge.preview import NoPreview
from facet_merge.programs import TookTooLong
from facet_merge.settings import Settings
from facet_merge.work import Work, merge_and_note


@pytest.fixture
def new_work(fake_facet):
    """Starts the program again: the same cache, nothing in memory."""
    fake_facet.sets = {"/p/a.jpg": ("bracket", [{"path": "/p/a.jpg"}, {"path": "/p/b.jpg"}])}
    fake_facet.thumbnails["/p/a.jpg"] = b"one frame"
    started = []

    def start() -> Work:
        work = Work(Facet(fake_facet.url, TOKEN), Settings())
        work.refresh()
        work.start()
        started.append(work)
        return work
    yield start
    for work in started:
        work.close()


def test_a_reason_that_did_not_fit_on_the_disk_is_no_preview(new_work, monkeypatch):
    def fail(*_):
        raise NoPreview("The small pictures could not be joined")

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
    (NoPreview("The small pictures could not be joined"), True), (TookTooLong("The preview was stopped"), False),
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
    (cache_folder().parent / "merges").rmdir()  # so that the merge cannot be noted
    result, problem = merge_and_note(work._facet, work._merges, next(iter(work.sets.values())), Settings(),
                                     lambda *_: None, work._closing)
    assert result == tmp_path / "a_hdr.jpg"
    assert "could not note that" in problem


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
