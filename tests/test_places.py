import sys
from pathlib import Path

import pytest

from facet_merge import places
from facet_merge.places import Unreachable, below, best_files, local_path, split

NAS = {"\\\\Nas\\home\\Photos": "/mnt/photos", "\\\\nas\\home\\Photos\\old": "/mnt/old"}


def test_a_windows_folder_is_found_whatever_its_case_and_the_longest_one_wins():
    assert local_path("\\\\NAS\\Home\\photos\\2025\\a b.cr3", NAS) == Path("/mnt/photos/2025/a b.cr3")
    assert local_path("\\\\nas\\home\\Photos\\old\\a.jpg", NAS) == Path("/mnt/old/a.jpg")


def test_a_posix_folder_can_become_a_windows_one_and_keeps_its_case():
    folders = {"/photos": "Z:\\Photos"}
    assert local_path("/photos/2025/a.cr3", folders).parts[-2:] == ("2025", "a.cr3")
    assert str(local_path("/photos/a.cr3", folders)).startswith("Z:\\Photos")
    if sys.platform != "win32":
        assert local_path("/Photos/a.cr3", folders) == Path("/Photos/a.cr3")


@pytest.mark.parametrize("path", ["\\\\nas\\homes\\a.jpg", "\\\\nas\\home\\Photos2\\a.jpg", "D:\\a.jpg"])
@pytest.mark.skipif(sys.platform == "win32", reason="these are this computer's own paths there")
def test_a_folder_of_another_computer_must_be_named_in_the_settings(path):
    with pytest.raises(Unreachable, match="another computer"):
        local_path(path, NAS)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows paths of this computer")
def test_windows_needs_no_folder_for_its_own_paths():
    assert local_path("D:\\Photos\\a.jpg", {}) == Path("D:\\Photos\\a.jpg")


@pytest.mark.parametrize("path", ["\\\\nas\\home\\Photos\\..\\secret.jpg", "/photos/../secret.jpg"])
def test_a_path_never_climbs_out_of_its_folder(path):
    with pytest.raises(Unreachable, match="plain path"):
        local_path(path, {**NAS, "/photos": "/mnt/photos"})


def test_a_backslash_can_be_part_of_a_posix_name():
    assert split("/photos/a\\b.jpg") == ("/photos", "a\\b.jpg")
    assert split("\\\\nas\\photos\\a.jpg") == ("\\\\nas\\photos", "a.jpg")


def test_the_raw_of_the_same_name_is_used(tmp_path):
    for name in ("a.JPG", "A.CR3", "a_1.cr3", "b.jpg", "a.jpg.xmp"):
        (tmp_path / name).touch()
    files = best_files(tmp_path / name for name in ("a.JPG", "a_1.cr3", "b.jpg"))
    assert [file.name for file in files] == ["A.CR3", "a_1.cr3", "b.jpg"]


def test_the_folder_of_a_set_is_listed_once(tmp_path, monkeypatch):
    listed, scandir = [], places.os.scandir

    def count(folder):
        listed.append(folder)
        return scandir(folder)
    monkeypatch.setattr(places.os, "scandir", count)
    best_files(tmp_path / f"{number}.jpg" for number in range(5))
    assert listed == [tmp_path]


def test_a_folder_that_is_not_there_is_said(tmp_path):
    with pytest.raises(Unreachable, match="cannot be read"):
        best_files([tmp_path / "gone" / "a.jpg"])


def test_a_path_is_below_a_folder_by_whole_names():
    assert below("\\\\NAS\\home\\2025\\a.jpg", "\\\\nas\\Home") == ["2025", "a.jpg"]
    assert below("/photos/2025/a.jpg", "/photos/") == ["2025", "a.jpg"]
    assert below("/photos2/a.jpg", "/photos") is None
    assert below("/photos/a.jpg", "\\\\nas\\photos") is None


@pytest.mark.parametrize("name", ["a\\..\\..\\b.jpg", "C:b.jpg"])
def test_a_name_cannot_lead_to_another_folder_on_windows(name, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(Unreachable, match="Windows cannot open"):
        local_path(f"/photos/{name}", {"/photos": "Z:\\Photos"})


@pytest.mark.parametrize(("system", "variable", "expected"), [
    ("win32", "APPDATA", "roaming/facet-merge"), ("linux", "XDG_CONFIG_HOME", "roaming/facet-merge"),
    ("darwin", "APPDATA", "Library/Application Support/facet-merge"),
])
def test_settings_are_where_each_system_keeps_them(system, variable, expected, monkeypatch, tmp_path):
    monkeypatch.delenv(places.HOME_ENV)
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setenv(variable, str(tmp_path / "roaming"))
    assert places.settings_folder().as_posix().endswith(expected)
