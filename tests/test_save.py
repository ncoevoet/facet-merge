import errno
import os
import time

import numpy as np
import pytest
from conftest import photo
from PIL import Image

from facet_merge import pictures, save
from facet_merge.programs import Programs
from facet_merge.save import Merges, SaveError, Untold, finish, publish
from facet_merge.sets import BRACKET, PANORAMA, SetSummary

OTHER = SetSummary(PANORAMA, "/photos/b.jpg", 9)
SET = SetSummary(BRACKET, "\\\\nas\\photos\\é.jpg", 3)


@pytest.fixture
def ready(tmp_path):
    path = tmp_path / "ready.jpg"
    path.write_bytes(b"merged")
    return path


@pytest.fixture(params=["with hard links", "without hard links"])
def links(request, monkeypatch):
    if request.param == "without hard links":
        def refuse(*_):
            raise PermissionError("not on this drive")
        monkeypatch.setattr(save.os, "link", refuse)


def test_no_file_is_ever_replaced(tmp_path, ready, links):
    folder = tmp_path / "phötos"
    folder.mkdir()
    (folder / "a_hdr.jpg").write_bytes(b"mine")
    assert publish(ready, folder, "a_hdr").name == "a_hdr-2.jpg"
    assert publish(ready, folder, "a_hdr").name == "a_hdr-3.jpg"
    assert (folder / "a_hdr.jpg").read_bytes() == b"mine"
    assert (folder / "a_hdr-2.jpg").read_bytes() == b"merged"
    assert len(list(folder.iterdir())) == 3


def test_a_photo_that_cannot_be_finished_leaves_nothing(tmp_path, ready, links, monkeypatch):
    def fail(*_):
        raise OSError("disk full")
    monkeypatch.setattr(save.os, "fsync", fail)
    folder = tmp_path / "photos"
    with pytest.raises(SaveError, match="disk full"):
        publish(ready, folder, "a_hdr")
    assert list(folder.iterdir()) == []


def test_a_name_that_was_reserved_in_vain_is_given_back(tmp_path, ready, monkeypatch):
    def fail(*_):
        raise PermissionError("not on this drive")
    monkeypatch.setattr(save.os, "link", fail)
    monkeypatch.setattr(save.Path, "replace", fail)
    folder = tmp_path / "photos"
    with pytest.raises(SaveError, match="not on this drive"):
        publish(ready, folder, "a_hdr")
    assert list(folder.iterdir()) == []


def test_a_leftover_that_another_program_removes_first_does_no_harm(tmp_path, ready, monkeypatch):
    folder, glob = tmp_path / "photos", save.Path.glob
    monkeypatch.setattr(save.Path, "glob", lambda path, pattern: [
        *glob(path, pattern), folder / f".facet-merge-{'a' * 16}.partial"])
    assert publish(ready, folder, "a") == folder / "a.jpg"


def test_old_leftovers_are_removed_and_nothing_else(tmp_path, ready):
    folder = tmp_path / "photos"
    folder.mkdir()
    old, new = (folder / f".facet-merge-{letter * 16}.partial" for letter in "ab")
    other = folder / ".facet-merge-holiday.partial"
    for path in (old, new, other):
        path.touch()
    for path in (old, other):
        os.utime(path, (time.time() - 2 * save.DAY_S,) * 2)
    publish(ready, folder, "a")
    assert sorted(folder.iterdir()) == sorted([new, other, folder / "a.jpg"])


def test_merges_are_remembered_until_their_photo_is_deleted(tmp_path, ready):
    folder = tmp_path / "photos"
    result = publish(ready, folder, "a")
    Merges().add(SET, [SET.lead], result, False)
    assert Merges().results() == {SET.id: str(result)}
    result.unlink()
    assert Merges().results() == {}
    folder.rmdir()  # a drive that is not connected says nothing about the photo
    assert Merges().results() == {SET.id: str(result)}


def test_a_drive_that_does_not_answer_says_nothing_about_the_photo(tmp_path, ready, monkeypatch):
    result = publish(ready, tmp_path / "photos", "a")
    Merges().add(SET, [SET.lead], result, False)
    stat = save.Path.stat

    def silent(path, **options):
        if path in (result, result.parent):
            raise OSError(errno.EHOSTDOWN, "Host is down")
        return stat(path, **options)
    monkeypatch.setattr(save.Path, "stat", silent)
    assert Merges().results() == {SET.id: str(result)}


def test_two_programs_can_note_a_merge_at_the_same_time(tmp_path, ready):
    result = publish(ready, tmp_path / "photos", "a")
    page, command_line = Merges(), Merges()
    page.add(SET, [SET.lead], result, False)
    command_line.add(OTHER, [OTHER.lead], result, False)
    assert page.results() == command_line.results() == {SET.id: str(result), OTHER.id: str(result)}


@pytest.mark.parametrize("step", ["write_text", "replace"])
def test_a_merge_that_cannot_be_noted_says_where_its_photo_is(home, ready, monkeypatch, step):
    merges, write_text = Merges(), save.Path.write_text

    def fail(path, *_, **__):
        write_text(path, "half", encoding="utf-8")
        raise OSError("disk full")
    monkeypatch.setattr(save.Path, step, fail)
    with pytest.raises(SaveError, match=r"saved as .*ready\.jpg.*disk full"):
        merges.add(SET, [SET.lead], ready, False)
    assert list((home / "merges").iterdir()) == [home / "merges" / "untold"]


@pytest.mark.parametrize("damaged", [b"", b"[]", b"{}", b'{"result": 5}', b"\xff"])
def test_a_note_that_cannot_be_read_hides_no_other(home, ready, capsys, damaged):
    merges = Merges()
    merges.add(SET, [SET.lead], ready, False)
    (home / "merges" / f"{OTHER.id}.json").write_bytes(damaged)
    for _ in range(2):  # the page asks again and again
        assert merges.results() == {SET.id: str(ready)}
    assert capsys.readouterr().err.count(f"{OTHER.id}.json cannot be read") == 1


@pytest.mark.parametrize("file_format", ["jpeg", "tiff"])
@pytest.mark.parametrize(("taken", "date"), [("2024:05:06 07:08:09", "2024:05:06 07:08:09"), (None, "2025:01:02 03:04:05")])
def test_the_date_that_facet_shows_goes_before_the_cameras(needs_hugin, tmp_path, file_format, taken, date):
    photo(tmp_path / "0001.jpg", np.full((40, 60, 3), 128, np.uint8), 0.01, 5)
    merged = np.full((40, 60, 3), 30_000, np.uint16)
    ready = finish(Programs(tmp_path), merged, tmp_path / "0001.jpg", taken, file_format)
    with Image.open(ready) as image:
        details = image.getexif().get_ifd(0x8769)
        assert (details[0x9003], details[0x9004]) == (date, date)
        assert image.getexif()[0x0110] == "Model 1"
        assert image.info["icc_profile"] == pictures.SRGB
    if file_format == "tiff":
        assert np.array_equal(pictures.read(ready), merged)


def test_facet_hears_of_each_photo_of_a_set_that_was_merged_twice(home, tmp_path, ready):
    first, second = publish(ready, tmp_path, "a"), publish(ready, tmp_path, "a")
    page, command_line = Merges(), Merges()
    page.add(SET, [SET.lead], first, True)
    command_line.add(SET, [SET.lead], second, True)
    assert {one.photo for one in page.untold()} == {first, second}
    page.told(first)
    page.told(first)
    assert command_line.untold() == [Untold(second, [SET.lead])]
    assert command_line.results() == {SET.id: str(second)}
