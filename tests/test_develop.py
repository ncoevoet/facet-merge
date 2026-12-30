import threading
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import rawpy
from conftest import scene

from facet_merge import develop, pictures
from facet_merge.develop import NotSupported, copy_frames, edit_steps, shared_edit
from facet_merge.ghosts import remove_ghosts
from facet_merge.programs import Programs, Stopped


def _xmp(*steps: str, active: int) -> str:
    rows = "\n".join(f'<rdf:li\n darktable:num="{i}"\n darktable:operation="{step}"\n darktable:params="gz1"/>'
                     for i, step in enumerate(steps))
    return f'<x darktable:history_end="{active}">\n<rdf:Seq>\n{rows}\n</rdf:Seq></x>'


def test_steps_of_one_photo_are_taken_out_and_the_rest_is_numbered_again():
    assert shared_edit(_xmp("rawprepare", "exposure", "crop", "sigmoid", active=4)).split() \
        == _xmp("exposure", "sigmoid", active=2).split()


def test_steps_after_the_end_of_the_history_do_not_count():
    """darktable keeps steps the user went back from; they are not active."""
    assert shared_edit(_xmp("exposure", "crop", "sigmoid", "retouch", active=2)).split() \
        == _xmp("exposure", "sigmoid", active=1).split()


def test_an_edit_without_such_steps_stays_as_it_is():
    edit = _xmp("exposure", "sigmoid", active=2)
    assert shared_edit(edit) == edit


def test_a_photo_without_a_sidecar_has_no_steps(tmp_path):
    assert edit_steps(tmp_path / "a.cr3.xmp") == 0


def test_only_copies_under_plain_names_are_used(tmp_path):
    photos, work = tmp_path / "phötos $(x)", tmp_path / "work"
    photos.mkdir()
    work.mkdir()
    for name in ("-stay_open.CR3", "-stay_open.CR3.xmp", "ü b.jpg", "ü b.jpg.xmp"):
        (photos / name).write_text(name)
    copies = copy_frames([photos / "-stay_open.CR3", photos / "ü b.jpg"], work, lambda: None)
    assert [copy.name for copy in copies] == ["0001.cr3", "0002.jpg"]
    assert sorted(path.name for path in work.iterdir()) == ["0001.cr3", "0001.cr3.xmp", "0002.jpg"]


def test_a_format_that_cannot_be_merged_is_named(tmp_path):
    with pytest.raises(NotSupported, match=r"a\.heic cannot be merged yet"):
        copy_frames([Path("a.heic")], tmp_path, lambda: None)


def _bracket(folder: Path, picture: np.ndarray, moved_in: int | None) -> tuple[list[Path], list[np.ndarray]]:
    frames = []
    for number, gain in enumerate((0.35, 0.6, 1.0)):
        frame = np.round((picture / 255) * gain * 65535).astype(np.uint16)
        if number == moved_in:
            frame[300:420, 500:560] = frame[100:220, 900:960]  # something that was elsewhere before
        frames.append(frame)
        pictures.write(folder / f"al_{number}.tif", frame)
    return sorted(folder.glob("al_*.tif")), frames


def test_what_moved_is_taken_from_the_base(tmp_path):
    paths, frames = _bracket(tmp_path, scene(1200, 800), moved_in=2)
    shares = remove_ghosts(paths, base=1)
    assert shares[0] == shares[1] == 0
    assert 0.007 < shares[2] < 0.05
    repaired = pictures.read(paths[2])
    clean = frames[1][300:420, 500:560] / 0.6
    assert np.abs(repaired[300:420, 500:560] - clean).mean() < 2500
    assert np.array_equal(repaired[:200], frames[2][:200])


def test_a_bracket_without_movement_is_left_alone(tmp_path):
    paths, frames = _bracket(tmp_path, scene(1200, 800), moved_in=None)
    assert remove_ghosts(paths, base=1) == [0, 0, 0]
    assert all(np.array_equal(pictures.read(path), frame) for path, frame in zip(paths, frames, strict=True))


class FakeRaw:
    """A RAW file whose every pixel has one value, with the camera's own preview in it."""

    def __init__(self, level: int, preview: int | Exception | None, asked: list[dict]):
        self.camera_whitebalance = [level, 1.0, 1.5, 0.0]  # another one in each photo
        self._level, self._preview, self._asked = level, preview, asked

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def postprocess(self, **options):
        self._asked.append(options)
        return np.full((40, 60, 3), self._level, np.uint16)

    def extract_thumb(self):
        if isinstance(self._preview, Exception):
            raise self._preview
        if self._preview is None:
            return SimpleNamespace(format=rawpy.ThumbFormat.BITMAP, data=np.zeros((4, 6, 3), np.uint8))
        data = cv2.imencode(".jpg", np.full((40, 60), self._preview, np.uint8))[1].tobytes()
        return SimpleNamespace(format=rawpy.ThumbFormat.JPEG, data=data)


@pytest.fixture
def raws(tmp_path, monkeypatch):
    """Three RAW files of growing brightness. Returns them, and what the converter was asked for."""
    asked: list[dict] = []
    files = [tmp_path / f"000{number}.cr3" for number in (1, 2, 3)]
    levels = dict(zip(map(str, files), (5_000, 10_000, 20_000), strict=True))
    monkeypatch.setattr(develop.rawpy, "imread", lambda path: FakeRaw(levels[path], 128, asked))
    return files, asked


def test_all_raw_files_of_a_set_are_developed_alike(tmp_path, raws):
    files, asked = raws
    develop._develop_with_rawpy(Programs(tmp_path), files, lambda: None)
    small, *full = asked
    assert small["half_size"] and len(full) == 3
    assert all(options == full[0] for options in full)
    assert full[0]["user_wb"] == [10_000, 1.0, 1.5, 0.0]  # of the middle photo
    assert full[0]["bright"] == pytest.approx(0.2615 / (10_000 / 65_535), rel=0.03)  # as bright as the camera made it
    assert [int(pictures.read(file.with_suffix(".tif"))[0, 0, 0]) for file in files] == [5_000, 10_000, 20_000]


@pytest.mark.parametrize(("level", "preview", "bright"), [
    (10, 128, 6), (60_000, 20, 0.5),  # never further than this
    (10_000, None, 1), (10_000, rawpy.LibRawNoThumbnailError(), 1),  # no preview to compare with
])
def test_the_brightness_of_the_camera_is_followed_within_limits(level, preview, bright):
    raw = FakeRaw(level, preview, [])
    assert develop._brightness_of_camera(raw, raw.postprocess()) == bright


def test_developing_stops_between_two_photos(tmp_path, raws):
    files, _ = raws
    stop = threading.Event()
    with pytest.raises(Stopped):
        develop._develop_with_rawpy(Programs(tmp_path, stop=stop), files, stop.set)
    assert [path.name for path in tmp_path.glob("*.tif")] == ["0001.tif"]


def test_a_damaged_raw_file_is_named(tmp_path):
    (tmp_path / "0001.cr3").write_bytes(b"no photo")
    with pytest.raises(NotSupported, match=r"0001\.cr3 cannot be developed: "):
        develop._develop_with_rawpy(Programs(tmp_path), [tmp_path / "0001.cr3"], lambda: None)


class FakeDarktable(Programs):
    """Writes empty pictures and notes which edit each was developed with."""

    def __init__(self, work: Path):
        super().__init__(work)
        self.edits: list[tuple[str, str]] = []

    def run(self, name: str, *arguments: str, limit_s: float = 0) -> None:
        before = arguments[:arguments.index("--icc-type")]
        self.edits.append((before[0], before[1] if len(before) == 3 else ""))
        (self.work / before[-1]).touch()

    def exiftool(self, *_: list[str]) -> None:
        (self.work / "first.xmp").write_text(_xmp("exposure", "crop", active=2))


def test_the_photo_with_the_most_edits_decides(tmp_path):
    raws = [tmp_path / f"000{number}.cr3" for number in (1, 2, 3)]
    for raw, steps in zip(raws, (["exposure"], [], ["exposure", "crop", "sigmoid"]), strict=True):
        (tmp_path / f"{raw.name}.xmp").write_text(_xmp(*steps, active=len(steps)))
    run = FakeDarktable(tmp_path)
    develop._develop_with_darktable(run, raws, lambda: None)
    assert run.edits == [(raw.name, "shared.xmp") for raw in raws]
    assert (tmp_path / "shared.xmp").read_text().split() == _xmp("exposure", "sigmoid", active=2).split()
    assert not list(tmp_path.glob("*.cr3.xmp"))  # darktable would read them too


def test_photos_nobody_edited_get_what_darktable_does_with_the_middle_one(tmp_path):
    raws = [tmp_path / f"000{number}.cr3" for number in (1, 2, 3)]
    run = FakeDarktable(tmp_path)
    develop._develop_with_darktable(run, raws, lambda: None)
    assert run.edits == [("0002.cr3", "")] + [(raw.name, "shared.xmp") for raw in raws]
    assert edit_steps(tmp_path / "shared.xmp") == 1


@pytest.mark.parametrize("with_darktable", [True, False])
def test_each_frame_becomes_one_picture_in_the_order_of_the_set(tmp_path, raws, with_darktable):
    files, asked = raws
    pictures.save_jpeg(tmp_path / "0004.jpg", np.full((40, 60, 3), 200, np.uint8))
    run, steps = FakeDarktable(tmp_path), []
    copies = [files[0], tmp_path / "0004.jpg", files[2]]
    developed = develop.develop(run, copies, with_darktable, lambda: steps.append(1))
    assert [path.name for path in developed] == ["f0001.tif", "f0002.tif", "f0003.tif"]
    assert (len(steps), sorted(tmp_path.glob("0*.tif"))) == (3, [])
    assert (bool(run.edits), bool(asked)) == (with_darktable, not with_darktable)
    assert pictures.read(developed[1])[0, 0, 0] == pytest.approx(200 * 257, rel=0.02)
    if not with_darktable:
        assert [int(pictures.read(developed[number])[0, 0, 0]) for number in (0, 2)] == [5_000, 20_000]
