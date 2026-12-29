"""Whole merges, with a made-up scene and a made-up Facet. The full-size ones need Hugin and ExifTool."""

import hashlib
import math
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from conftest import TOKEN, photo, scene, wait_for
from PIL import Image

from facet_merge import cli, merge, pictures, settings
from facet_merge.facet import Facet
from facet_merge.merge import MergeError
from facet_merge.places import cache_folder, result_pictures
from facet_merge.programs import Programs, Stopped
from facet_merge.save import SaveError
from facet_merge.sets import HDR_PANORAMA, PANORAMA, Frame, SetSummary
from facet_merge.work import Work


def _seen(folder: Path) -> dict[str, tuple]:
    return {path.name: (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in folder.iterdir()}


def test_both_kinds_are_merged_and_the_originals_stay_as_they_were(needs_hugin, library, capsys):
    before = _seen(library)
    assert cli.main(["merge"]) == 0
    assert "2 sets. Add --apply" in capsys.readouterr().out
    assert _seen(library) == before

    assert cli.main(["merge", "--apply"]) == 0, capsys.readouterr().err
    after = _seen(library)
    assert after.keys() - before.keys() == {"pano 0_pano.jpg", "hdr 0_hdr.jpg"}
    assert {name: after[name] for name in before} == before
    with Image.open(library / "pano 0_pano.jpg") as panorama:
        assert panorama.width > 1.7 * panorama.height
        assert panorama.getexif()[0x0110] == "Model 1"
        assert panorama.getexif().get_ifd(0x8769)[0x9003] == "2025:01:02 03:04:00"
        assert panorama.info["icc_profile"]
    with Image.open(library / "hdr 0_hdr.jpg") as merged:
        assert abs(merged.width - 960) < 60
    assert list((cache_folder() / "work").iterdir()) == []

    capsys.readouterr()
    assert cli.main(["merge", "--apply"]) == 0
    assert _seen(library) == after
    assert cli.main(["merge", "--apply", "--again", "--kind", "bracket", "--format", "tiff"]) == 0
    assert (library / "hdr 0_hdr.tif").is_file()
    assert cv2.imdecode(np.fromfile(library / "hdr 0_hdr.tif", np.uint8), cv2.IMREAD_UNCHANGED).dtype == np.uint16


def test_a_repaired_frame_stays_in_line_with_the_others(needs_hugin, tmp_path):
    """The camera moved between the frames, and so did something in the picture."""
    wide = scene(1000, 700, seed=3)
    frames, tiffs = [], []
    for number, (ev, gain, x, y) in enumerate(((-2, 0.3, 0, 0), (0, 0.6, 24, 10), (2, 1.0, 12, 30))):
        picture = np.clip(wide[y:y + 640, x:x + 960] * gain, 0, 255)
        picture[200:320, 100 + 260 * number:200 + 260 * number] = 250 * gain
        frames.append(Frame(f"{number}", "", ev, None))
        tiffs.append(tmp_path / f"f{number}.tif")
        pictures.write(tiffs[-1], (picture * 257).astype(np.uint16))
    merge._merge_bracket(Programs(tmp_path), frames, tiffs, lambda text, share: None)
    merged = pictures.without_alpha(pictures.read(tmp_path / "out.tif"))
    assert abs(merged.shape[1] - 936) < 6 and abs(merged.shape[0] - 610) < 6
    quiet = [cv2.cvtColor((part / 257).astype(np.uint8), cv2.COLOR_BGR2GRAY)
             for part in (merged[340:600, 20:900], pictures.read(tiffs[1]))]
    assert cv2.matchTemplate(quiet[1], quiet[0], cv2.TM_CCOEFF_NORMED).max() > 0.95


def test_an_hdr_panorama_with_a_cut_stack_is_merged(needs_hugin, library, fake_facet, capsys):
    """Three positions with three exposures each, after one position that has only its middle exposure left."""
    wide, rows = scene(2100, 640), []
    for number in range(4):
        for ev, gain in ((0, 0.6), (-2, 0.3), (2, 1.0))[:1 if number == 0 else 3]:
            picture = np.clip(wide[:, number * 420:number * 420 + 840] * gain, 0, 255).astype(np.uint8)
            rows.append(photo(library / f"stack {len(rows)}.jpg", picture, 0.01 * 2 ** ev, 5 * number))
    fake_facet.sets = {rows[0]["path"]: (HDR_PANORAMA, rows)}
    before = _seen(library)
    assert cli.main(["merge", "--apply"]) == 0, capsys.readouterr().err
    assert {name: seen for name, seen in _seen(library).items() if name in before} == before
    with Image.open(library / "stack 0_pano.jpg") as panorama:
        assert panorama.width > 1.7 * panorama.height
    set_id = next(iter(cache_folder().joinpath("logs").iterdir())).stem
    small, large = result_pictures(set_id)
    with Image.open(small) as card, Image.open(large) as view:
        assert card.width == merge.CARD_VIEW < view.width


def test_frames_with_nothing_in_common_are_refused(needs_hugin, library, capsys):
    for number in (2, 3):
        path = library / f"pano {number}.jpg"
        photo(path, scene(840, 640, seed=100 + number), 0.01, number)
    before = _seen(library)
    assert cli.main(["merge", "--apply", "--kind", "panorama"]) == 1
    assert "too few common details" in capsys.readouterr().err
    assert _seen(library) == before
    assert any("cpfind" in log.read_text(errors="replace") for log in (cache_folder() / "logs").iterdir())


def test_a_merge_that_is_stopped_leaves_no_file(needs_hugin, library):
    before = _seen(library)
    chosen = settings.load()
    work = Work(Facet(chosen.facet_url, TOKEN), chosen)
    work.refresh()
    set_id = next(one.id for one in work.sets.values() if one.kind == PANORAMA)
    work.start()
    work.add_merge(set_id, "jpeg")

    def job() -> dict:
        return work.state()["jobs"][0]
    assert wait_for(lambda: job()["step"] == "Joining the frames", 60)
    work.stop_merge(set_id)
    assert wait_for(lambda: job()["state"] != "running", 20)
    work.close()
    assert job()["state"] == "stopped"
    assert _seen(library) == before
    assert list((cache_folder() / "work").iterdir()) == []


def test_a_panorama_is_made_smaller_when_it_is_too_large(tmp_path):
    project = tmp_path / "e.pto"
    project.write_text('p f2 w9876 h9230 v153  k0 E5.8 R0 S1946,8054,197,4805 n"TIFF_m c:LZW r:CROP"\n')
    assert merge._canvas_scale(project) == 100
    project.write_text('p f2 w40000 h20000 v153  k0 E5.8 R0 S0,40000,0,20000 n"TIFF_m"\n')
    scale = merge._canvas_scale(project) / 100
    assert 0.9 * 170e6 < 40000 * scale * 20000 * scale <= 170e6
    project.write_text('p f2 w130000 h1000 v153 n"TIFF_m"\n')
    assert merge._canvas_scale(project) == 50


def _project(path: Path, frames: int, *pairs: tuple[int, int, int]) -> Path:
    rows = ["p f2 w3000 h1500 v360", *["i w840 h640 f0 v40 r0 p0 y0"] * frames, "v p0 y0"]
    rows += [f"c n{one} N{other} x1 y1 X1 Y1 t0" for one, other, count in pairs for _ in range(count)]
    path.write_text("\n".join(rows))
    return path


def test_the_weakest_join_that_is_needed_counts(tmp_path):
    def joins(*pairs: tuple[int, int, int]) -> int:
        return merge.weakest_join(_project(tmp_path / "a.pto", 3, *pairs))
    assert joins((0, 1, 40), (1, 2, 20), (0, 2, 5)) == 20  # the third pair is not needed
    assert joins((0, 1, 40), (2, 1, 5)) == 5
    assert joins((0, 1, 40)) == 0


def test_points_that_are_there_by_chance_are_dropped(tmp_path):
    found, sure = _project(tmp_path / "a.pto", 3, (0, 1, 8), (2, 1, 20), (0, 2, 4), (2, 0, 3)), tmp_path / "b.pto"
    merge.drop_chance_joins(found, sure)
    kept = sure.read_text().splitlines()
    assert [sum(line.startswith(f"c n{one} N{other} ") for line in kept) for one, other in ((0, 1), (2, 1))] == [8, 20]
    assert not [line for line in kept if line.startswith(("c n0 N2", "c n2 N0"))]
    assert kept[:5] == found.read_text().splitlines()[:5]


class FakeHugin(Programs):
    """Cleans and aligns as told: how many points of the last join stay, and how far each frame turns to the side."""

    def __init__(self, work: Path, cleaned: dict[bool, int], *yaws: float):
        super().__init__(work)
        self.asked: list[tuple[str, bool]] = []
        self._cleaned, self._yaws = cleaned, yaws

    def run(self, name: str, *arguments: str, **_) -> None:
        option = "-p" in arguments or "-l" in arguments
        out = self.work / arguments[arguments.index("-o") + 1]
        if name == "cpclean":
            _project(out, 3, (0, 1, 20), (1, 2, self._cleaned[option]))
        else:
            _aligned(out, *((yaw, 50, 0) for yaw in self._yaws))
        self.asked.append((name, option))


def _aligned(path: Path, *angles: tuple[float, float, float]) -> Path:
    path.write_text("".join(f"i w840 h640 f0 v40 Ra0 Rb0 r{roll} p{pitch} y{yaw} TrX0 n\"1.tif\"\n"
                            for yaw, pitch, roll in angles))
    return path


def test_each_pair_is_cleaned_by_itself_when_a_good_join_was_lost(tmp_path):
    _project(tmp_path / "found.pto", 3, (0, 1, 25), (1, 2, 25))
    run = FakeHugin(tmp_path, {False: 1, True: 22}, -25, 0, 25)
    merge._align_panorama(run)
    assert run.asked == [("cpclean", False), ("cpclean", True), ("autooptimiser", True)]


@pytest.mark.parametrize(("yaws", "chosen"), [((0, 16), "levelled"), ((-2, 1.5, 3), "plain")])
def test_only_frames_that_turn_to_the_side_are_levelled(tmp_path, yaws, chosen):
    _project(tmp_path / "found.pto", 3, (0, 1, 25), (1, 2, 25))
    assert merge._align_panorama(FakeHugin(tmp_path, {False: 20}, *yaws)).stem == chosen


def test_how_far_frames_turn_does_not_depend_on_which_way_is_up(tmp_path):
    """Three frames of a real panorama, as Hugin places them with and without levelling."""
    levelled = _aligned(tmp_path / "l.pto", (49.79, -13.92, 0.35), (-2.28, -13.93, -0.3), (-51.63, -10.01, 0.35))
    plain = _aligned(tmp_path / "p.pto", (50, 0.27, -1.44), (-0.1, -6.37, -12.65), (-48.68, -14.26, -13.62))
    assert merge.sideways_turn(levelled) == pytest.approx(63, abs=1)
    assert merge.sideways_turn(plain) == pytest.approx(merge.sideways_turn(levelled), abs=0.1)


def test_frames_above_each_other_do_not_turn(tmp_path):
    assert merge.sideways_turn(_aligned(tmp_path / "v.pto", (0, -30, 0), (0, 0, 9.5e-05), (180, 80, 180))) < 0.1


def _aligned_pitches(folder: Path, *places: tuple[float, float, float]) -> list[float]:
    """How far up each frame looks once it is aligned. The frames are drawn as a camera with this yaw, pitch and roll
    sees a made-up sky."""
    sky, width, height, view = scene(5400, 2700), 840, 560, 54.4
    x, y = np.meshgrid(np.arange(width) - width / 2, np.arange(height) - height / 2)
    ahead = width / 2 / math.tan(math.radians(view / 2))
    for number, (yaw, pitch, roll) in enumerate(places):
        (cos_p, sin_p), (cos_r, sin_r) = ((math.cos(angle), math.sin(angle)) for angle in map(math.radians, (pitch, roll)))
        right, down = x * cos_r - y * sin_r, x * sin_r + y * cos_r
        lower, forward = down * cos_p - ahead * sin_p, down * sin_p + ahead * cos_p
        across = (np.arctan2(right, forward) + math.radians(yaw)) % (2 * math.pi) / (2 * math.pi) * 5399
        from_top = (0.5 + np.arctan2(lower, np.hypot(right, forward)) / math.pi) * 2699
        picture = cv2.remap(sky, across.astype(np.float32), from_top.astype(np.float32), cv2.INTER_CUBIC)
        pictures.write(folder / f"{number}.tif", picture.astype(np.uint16) * 257)
    run = Programs(folder)
    merge._find_joins(run, [f"{number}.tif" for number in range(len(places))], view)
    return [float(row.split(" p")[1].split()[0]) for row in merge._lines(merge._align_panorama(run))
            if row.startswith("i ")]


def test_a_panorama_of_a_ceiling_stays_level(needs_hugin, tmp_path):
    """Taken while turning round: without levelling, the frames lie on a slant."""
    assert _aligned_pitches(tmp_path, *((25 * number, 50, 0) for number in range(5))) == pytest.approx([50] * 5, abs=3)


def test_a_tall_panorama_is_not_tipped_over(needs_hugin, tmp_path):
    """Three frames above each other, held by hand. Hugin's levelling brings them to the zenith."""
    lowest, middle, highest = _aligned_pitches(tmp_path, (-0.4, -20.8, 1.4), (0.3, 0.4, -0.5), (-0.9, 21.1, -1))
    assert abs(middle) < 30
    assert (middle - lowest, highest - middle) == pytest.approx((21.2, 20.7), abs=2)


@pytest.mark.parametrize(("found", "cleaned"), [(6, 25), (25, 7)])
def test_a_frame_without_a_sure_join_is_refused(tmp_path, found, cleaned):
    _project(tmp_path / "found.pto", 3, (0, 1, 25), (1, 2, found))
    with pytest.raises(MergeError, match="too few common details"):
        merge._align_panorama(FakeHugin(tmp_path, {False: cleaned, True: cleaned}))


@pytest.fixture
def quick(monkeypatch, tmp_path):
    """A merge without the programs. Returns the set, its frames and the settings."""
    def join(run: Programs, *_) -> None:
        pictures.write(run.work / "out.tif", np.full((400, 900, 3), 30_000, np.uint16))

    def finish(run: Programs, *_) -> Path:
        (run.work / "ready.jpg").write_bytes(b"merged")
        return run.work / "ready.jpg"
    monkeypatch.setattr(merge, "_merge_in", join)
    monkeypatch.setattr(merge, "finish", finish)
    monkeypatch.setattr(merge, "develop", lambda *_: [])
    monkeypatch.setattr(merge, "_field_of_view", lambda *_: None)
    monkeypatch.setattr(merge.shutil, "disk_usage", lambda _: SimpleNamespace(free=10 ** 12))
    frames = []
    for name in "ab":
        photo(tmp_path / "photos" / f"{name}.jpg", np.zeros((40, 60, 3), np.uint8), 0.01, 1)
        frames.append(Frame(str(tmp_path / "photos" / f"{name}.jpg"), None, None, None))
    return SetSummary(PANORAMA, frames[0].path, 2), frames, settings.Settings(developer="rawpy")


def _merge(quick, stop: threading.Event | None = None) -> Path:
    return merge.merge(*quick, lambda text, share: None, stop or threading.Event())


def test_the_page_shows_the_photo_that_was_saved_last(quick):
    views = result_pictures(quick[0].id)
    views[0].parent.mkdir(parents=True)
    for view in views:
        view.write_bytes(b"of an earlier merge")
    assert _merge(quick).name == "a_pano.jpg"
    for view in views:
        with Image.open(view) as image:
            assert image.size == (900, 400)


def test_a_merge_that_is_not_saved_leaves_the_views_of_the_last_one(quick, monkeypatch, tmp_path):
    views, before = result_pictures(quick[0].id), _seen(tmp_path / "photos")
    views[0].parent.mkdir(parents=True)
    for view in views:
        view.write_bytes(b"of an earlier merge")

    def fail(*_) -> None:
        raise SaveError("no room")
    with monkeypatch.context() as patch, pytest.raises(SaveError):
        patch.setattr(merge, "publish", fail)
        _merge(quick)
    stop, finish = threading.Event(), merge.finish

    def stop_and_finish(*arguments) -> Path:
        stop.set()
        return finish(*arguments)
    monkeypatch.setattr(merge, "finish", stop_and_finish)
    with pytest.raises(Stopped):
        _merge(quick, stop)
    assert [view.read_bytes() for view in views] == [b"of an earlier merge"] * 2
    assert _seen(tmp_path / "photos") == before


def test_a_photo_that_was_saved_is_there_though_the_page_cannot_show_it(quick):
    result_pictures(quick[0].id)[0].parent.parent.mkdir(parents=True, exist_ok=True)
    result_pictures(quick[0].id)[0].parent.write_text("not a folder")
    assert _merge(quick).is_file()


def test_only_what_a_killed_run_left_long_ago_is_removed(home):
    base = cache_folder() / "work"
    for name in ("old", "new"):
        (base / name).mkdir(parents=True)
        (base / name / "0001.tif").touch()
    os.utime(base / "old", (time.time() - 2 * merge.DAY_S,) * 2)
    made = merge._new_work_folder("set", 3)
    assert sorted(base.iterdir()) == sorted([base / "new", made])


def test_a_merge_needs_enough_disk_space(home, monkeypatch):
    monkeypatch.setattr(merge.shutil, "disk_usage", lambda _: SimpleNamespace(free=2_000_000_000))
    with pytest.raises(MergeError, match=r"needs about 5 GB, 2 GB are free"):
        merge._new_work_folder("set", 8)
    assert list((cache_folder() / "work").iterdir()) == []
