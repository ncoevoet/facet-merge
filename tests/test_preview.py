"""Previews from Facet's thumbnails, each made in a process of its own."""

import sys
import threading
import time

import pytest
from conftest import THEIRS, TOKEN, scene
from PIL import Image

from facet_merge import pictures, preview
from facet_merge.facet import Facet
from facet_merge.preview import NoPreview, make_preview
from facet_merge.programs import ProgramError, Stopped, TookTooLong, run_to_end
from facet_merge.sets import BRACKET, PANORAMA


@pytest.fixture
def facet(library, fake_facet):
    return Facet(fake_facet.url, TOKEN)


def _set(facet, kind):
    return next(one for one in facet.sets() if one.kind == kind)


@pytest.fixture
def instead(monkeypatch, tmp_path):
    """Run other code in place of the preview."""
    def replace(code: str) -> None:
        script = tmp_path / "instead.py"
        script.write_text(code)
        monkeypatch.setattr(preview, "run_to_end", lambda name, _, stop, limit_s, **options: run_to_end(
            name, [sys.executable, str(script)], stop, limit_s, **options))
    return replace


@pytest.mark.parametrize("kind", [PANORAMA, BRACKET])
def test_a_preview_is_made_from_facets_thumbnails(facet, tmp_path, kind):
    out = tmp_path / "preview.jpg"
    make_preview(facet, _set(facet, kind), out, threading.Event())
    with Image.open(out) as picture:
        assert picture.width > (1500 if kind == PANORAMA else 900)
    assert not list(tmp_path.glob("preview-*"))


def test_frames_that_cannot_be_joined_have_no_preview(facet, fake_facet, tmp_path):
    for number in range(4):
        path = tmp_path / "frame.jpg"
        pictures.save_jpeg(path, scene(640, 480, seed=50 + number))
        fake_facet.thumbnails[f"{THEIRS}\\pano {number}.jpg"] = path.read_bytes()
    with pytest.raises(NoPreview, match="could not be joined"):
        make_preview(facet, _set(facet, PANORAMA), tmp_path / "preview.jpg", threading.Event())
    assert not (tmp_path / "preview.jpg").exists()


def test_a_preview_that_fails_for_another_reason_can_be_tried_again(facet, tmp_path, instead):
    instead("raise SystemExit(1)")
    with pytest.raises(ProgramError, match="exit code 1"):
        make_preview(facet, _set(facet, BRACKET), tmp_path / "preview.jpg", threading.Event())


def test_a_preview_that_never_ends_is_stopped(facet, tmp_path, instead):
    instead("import time; time.sleep(60)")
    out = tmp_path / "preview.jpg"
    start = time.monotonic()
    with pytest.raises(TookTooLong, match="stopped after 1 seconds"):
        make_preview(facet, _set(facet, BRACKET), out, threading.Event(), limit_s=1)
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    with pytest.raises(Stopped):
        make_preview(facet, _set(facet, BRACKET), out, stop)
    assert time.monotonic() - start < 10
    assert not out.exists()


def test_no_frame_is_fetched_after_a_stop(facet, fake_facet, tmp_path):
    chosen, stop = _set(facet, BRACKET), threading.Event()
    stop.set()
    with pytest.raises(Stopped):
        make_preview(facet, chosen, tmp_path / "preview.jpg", stop)
    assert "get_thumbnail" not in [name for name, _ in fake_facet.calls]
