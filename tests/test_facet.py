import threading

import pytest
from conftest import TOKEN

from facet_merge.facet import Facet, FacetError
from facet_merge.places import split
from facet_merge.programs import Stopped


def _rows(name: str, count: int) -> list[dict]:
    return [{"path": f"/{name}/{i:03d}.jpg"} for i in range(count)]


class NoWait(threading.Event):
    """Notes how long it was asked to wait, and does not."""

    def __init__(self) -> None:
        super().__init__()
        self.asked: list[float | None] = []

    def wait(self, timeout: float | None = None) -> bool:
        self.asked.append(timeout)
        return self.is_set()


@pytest.fixture
def facet(fake_facet):
    return Facet(fake_facet.url + "/", TOKEN)


def test_all_pages_are_read(fake_facet, facet):
    fake_facet.page = 2
    fake_facet.sets = {f"/{n}/000.jpg": ("panorama", _rows(str(n), 5)) for n in range(5)}
    assert [one.lead for one in facet.sets()] == [f"/{n}/000.jpg" for n in range(5)]
    assert [split(frame.path)[1] for frame in facet.frames("/3/002.jpg")] == [f"{i:03d}.jpg" for i in range(5)]


def test_a_library_that_changes_between_two_pages_is_read_again(fake_facet, facet):
    fake_facet.page = 2
    fake_facet.sets = {f"/{n}/000.jpg": ("panorama", _rows(str(n), 2)) for n in range(3)}

    def add_one(name, arguments):
        if arguments.get("cursor"):
            fake_facet.sets.setdefault("/0/new.jpg", ("bracket", _rows("new", 3)))
    fake_facet.before = add_one
    assert len(facet.sets()) == 4


def test_a_library_that_never_stops_changing_is_given_up(fake_facet, facet):
    fake_facet.page = 1
    fake_facet.sets = {f"/{n}/000.jpg": ("panorama", _rows(str(n), 2)) for n in range(3)}
    fake_facet.before = lambda *_: fake_facet.sets.update({f"/z{len(fake_facet.sets)}": ("bracket", _rows("z", 2))})
    with pytest.raises(FacetError, match="keeps changing"):
        facet.sets()


def test_it_waits_when_facet_asks_to(fake_facet, facet):
    limits = [{"ok": False, "error": "rate_limited", "message": "Slow down", "retry_after_s": 7}] * 2
    fake_facet.before = lambda *_: limits.pop() if limits else None
    stop = NoWait()
    assert facet.sets(stop) == []
    assert stop.asked == [7, 7]


def test_it_does_not_wait_for_ever(fake_facet, facet):
    fake_facet.before = lambda *_: {"ok": False, "error": "rate_limited", "message": "Slow down", "retry_after_s": 1}
    with pytest.raises(FacetError, match="Slow down"):
        facet.sets(NoWait())


def test_stopping_ends_the_wait(fake_facet, facet):
    fake_facet.before = lambda *_: {"ok": False, "error": "rate_limited", "message": "Slow down", "retry_after_s": 60}
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    with pytest.raises(Stopped):
        facet.sets(stop)
    assert len(fake_facet.calls) == 1


def test_the_calls_of_the_last_minute_are_counted(facet, monkeypatch):
    now = [100.0]
    monkeypatch.setattr("facet_merge.facet.time.monotonic", lambda: now[0])
    for _ in range(3):
        facet.sets()
        now[0] += 25
    assert facet.calls_lately() == 2


def test_facets_own_message_is_passed_on(facet):
    with pytest.raises(FacetError, match="No such set"):
        facet.frames("/nothing.jpg")


def test_a_photo_is_linked_and_a_busy_facet_is_asked_again(fake_facet, facet):
    fake_facet.sets = {"/p/000.jpg": ("panorama", _rows("p", 2))}
    fake_facet.busy = True
    assert not facet.link(["/p/000.jpg", "/p/001.jpg"], "000_pano.jpg")
    fake_facet.busy = False
    assert facet.link(["/p/000.jpg", "/p/001.jpg"], "000_pano.jpg")
    assert fake_facet.made == {"/p/000_pano.jpg": {"/p/000.jpg", "/p/001.jpg"}}
    assert facet.sets()[0].made == ("/p/000_pano.jpg",)


@pytest.mark.parametrize("count", [1, 500, 501, 1200])
def test_a_photo_of_many_frames_is_linked_in_several_calls(fake_facet, facet, count):
    rows = _rows("p", count)
    fake_facet.sets = {rows[0]["path"]: ("panorama", rows)}
    paths = [row["path"] for row in rows]
    assert facet.link(paths, "pano.jpg")
    asked = [arguments["sources"] for _, arguments in fake_facet.calls]
    assert max(map(len, asked)) <= 500
    assert {sources[0] for sources in asked} == {paths[0]}
    assert set().union(*asked) == set(paths)


def test_a_token_that_may_not_link_is_found_without_a_link(fake_facet, facet):
    assert facet.why_not_link() == ""
    fake_facet.before = lambda *_: {"ok": False, "error": "forbidden_level", "message": "link_made_from needs edition"}
    assert facet.why_not_link() == "link_made_from needs edition"
    assert fake_facet.made == {}


def test_a_refused_token_is_never_shown(fake_facet):
    with pytest.raises(FacetError, match="refused the token") as error:
        Facet(fake_facet.url, "wrong-secret").sets()
    assert "wrong-secret" not in str(error.value)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_does_not_carry_the_token_away(fake_facet, other_facet, facet, status):
    fake_facet.before, fake_facet.elsewhere = lambda *_: status, f"{other_facet.url}/mcp"
    with pytest.raises(FacetError, match=f"HTTP {status}"):
        facet.sets()
    assert other_facet.calls == []


def test_the_token_does_not_go_through_a_proxy(fake_facet, other_facet, monkeypatch):
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("http_proxy", other_facet.url)
    assert Facet(fake_facet.url, TOKEN).sets() == []
    assert other_facet.calls == []


def test_an_answer_that_is_cut_short_is_an_error_of_facet(fake_facet, facet):
    fake_facet.before = lambda *_: b'{"jsonrpc": "2.0"'
    with pytest.raises(FacetError, match="cannot be reached"):
        facet.sets()


def test_a_facet_that_is_off_is_said():
    with pytest.raises(FacetError, match="cannot be reached"):
        Facet("http://127.0.0.1:9", TOKEN).sets()


def test_the_address_must_be_one():
    with pytest.raises(FacetError, match="http://"):
        Facet("file:///etc/passwd", TOKEN)
