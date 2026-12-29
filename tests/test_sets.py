import pytest

from facet_merge.sets import (
    BRACKET,
    HDR_PANORAMA,
    PANORAMA,
    Frame,
    SetSummary,
    by_light,
    exif_date,
    middle_exposure,
    positions,
    preview_frames,
)


def _frames(*shutters: float, iso: float = 100) -> list[Frame]:
    return [Frame(f"/p/{i}.jpg", f_stop=8, shutter=shutter, iso=iso) for i, shutter in enumerate(shutters)]


def test_numbers_are_read_in_every_way_facet_stores_them():
    frame = Frame.of({"path": "/a.jpg", "f_stop": 8, "shutter_speed": "1/100", "iso": "200"})
    assert (frame.f_stop, frame.shutter, frame.iso) == (8, 0.01, 200)
    empty = Frame.of({"path": "/a.jpg", "f_stop": None, "shutter_speed": "0", "iso": "auto"})
    assert empty.light is None


def test_a_longer_exposure_took_more_light():
    dark, bright = _frames(1 / 100, 1 / 25)
    assert bright.light - dark.light == pytest.approx(2)


def _sizes(frames: list[Frame]) -> list[int]:
    return [len(stack) for stack in positions(frames)]


def _at(light: list[float], seconds: list[int]) -> list[Frame]:
    """Frames with these exposures in EV, taken at these seconds."""
    return [Frame(f"/p/{i}.jpg", f"2025:08:21 14:25:{second:02d}", f_stop=1, shutter=2.0 ** ev, iso=100)
            for i, (ev, second) in enumerate(zip(light, seconds, strict=True))]


def test_regular_stacks_are_recognised():
    assert _sizes(_frames(*[1 / 100, 1 / 400, 1 / 25] * 3)) == [3, 3, 3]
    assert _sizes(_frames(*[1 / 100, 1 / 400] * 4)) == [2, 2, 2, 2]


def test_stacks_may_change_their_width_and_be_cut_at_the_ends():
    # A real set: base, dark and bright, 1 or 2 EV apart. The first position has only its bright frame left.
    frames = _at([-2.0, -4.7, -5.7, -3.7, -4.7, -5.7, -3.7, -4.4, -5.4, -3.4, -4.0, -6.0],
                 [5, 11, 11, 12, 17, 17, 17, 22, 22, 22, 27, 27])
    assert positions(frames) == [frames[1:4], frames[4:7], frames[7:10], frames[10:]]
    assert preview_frames(HDR_PANORAMA, frames) == [frames[1], frames[4], frames[7], frames[10]]


def test_a_cut_stack_with_its_middle_exposure_is_kept():
    frames = _at([-6.7, -6.7, -7.7, -5.7, -6.6, -8.7, -4.6, -7.0, -8.0], [13, 29, 30, 30, 37, 37, 37, 43, 44])
    assert _sizes(frames) == [1, 3, 3, 2]


def test_the_size_that_leaves_the_fewest_frames_out_is_taken():
    five = [0.3, -0.7, 1.3, -1.7, 2.3]  # its frames also fit a pattern of three
    assert _sizes(_at([2.3, *five, *five], [0, 18, 19, 20, 22, 23, 38, 39, 40, 42, 43])) == [5, 5]
    assert _sizes(_at([*five, *five], [18, 19, 20, 22, 23, 38, 39, 40, 42, 43])) == [5, 5]


@pytest.mark.parametrize("shutters", [
    [1 / 100] * 9,  # one exposure: a plain panorama
    [1 / 100, 1 / 120, 1 / 150, 1 / 200, 1 / 300, 1 / 400],  # it drifts
    [1 / 100, 1 / 400, 1 / 25],  # one stack alone is no panorama
    [2 ** (0.7 * step) / 1000 for step in range(9)],  # it only ever gets brighter
])
def test_other_panoramas_have_no_stacks(shutters):
    assert _sizes(_frames(*shutters)) == [1] * len(shutters)


def test_a_missing_exposure_means_no_stacks():
    frames = _frames(*[1 / 100, 1 / 400, 1 / 25] * 2)
    frames[4] = Frame("/p/4.jpg")
    assert _sizes(frames) == [1] * 6


def test_the_preview_of_stacks_uses_their_middle_exposure():
    frames = _frames(*[1 / 400, 1 / 100, 1 / 25] * 3)
    assert [frame.path for frame in preview_frames(HDR_PANORAMA, frames)] == ["/p/1.jpg", "/p/4.jpg", "/p/7.jpg"]
    assert preview_frames(PANORAMA, frames) == frames
    assert preview_frames(BRACKET, frames) == frames


def test_the_base_of_a_bracket_is_its_frame_nearest_zero():
    frames = [Frame(f"/{ev}", ev_offset=ev) for ev in (-2, 2, 0.3)]
    assert middle_exposure(frames) == 2


def test_frames_are_ordered_from_dark_to_bright():
    assert by_light([Frame("/a", ev_offset=0), Frame("/b", ev_offset=-2), Frame("/c", ev_offset=2)]) == [1, 0, 2]
    assert by_light(_frames(1 / 100, 1 / 400, 1 / 25)) == [1, 0, 2]


@pytest.mark.parametrize(("taken", "date"), [
    ("2025:08:21 14:25:17", "2025:08:21 14:25:17"), ("2025-08-21T14:25:17.25+02:00", "2025:08:21 14:25:17"),
    ("yesterday", None), ("", None), (None, None),
])
def test_a_date_is_spelled_as_in_a_photo(taken, date):
    assert exif_date(taken) == date


def test_the_id_of_a_set_depends_on_its_kind_and_lead_only():
    one = SetSummary(BRACKET, "/a.jpg", 3)
    assert one.id == SetSummary(BRACKET, "/a.jpg", 2).id != SetSummary(PANORAMA, "/a.jpg", 3).id
    assert len(one.id) == 16
