import http.client
import json
import os
import re
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

import pytest
from conftest import TOKEN, wait_for

from facet_merge import server as server_module
from facet_merge import work as work_module
from facet_merge.facet import Facet
from facet_merge.merge import MergeError
from facet_merge.places import result_pictures
from facet_merge.server import MAX_BODY, POST_HEADER, Server
from facet_merge.settings import Settings
from facet_merge.texts import Text
from facet_merge.work import Work


@pytest.fixture
def server(fake_facet, tmp_path, monkeypatch):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<title>facet-merge</title><app-root></app-root>", encoding="utf-8")
    (web / "main.js").write_text("start()", encoding="utf-8")
    monkeypatch.setattr(server_module, "PAGE", web)
    fake_facet.sets = {"/p/<b>.jpg": ("bracket", [{"path": "/p/<b>.jpg"}, {"path": "/p/c.jpg"}])}
    work = Work(Facet(fake_facet.url, TOKEN), Settings(facet_url="http://127.0.0.1:5000"))
    work.refresh()
    server = Server(work, 0)
    server.work = work
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    yield server
    server.stop()
    thread.join(10)
    assert not thread.is_alive()


def cookie_of(server) -> str:
    return f"facet_merge_key_{server.port}"


def ask(server, method: str, path: str, body: object = None, **changes):
    headers = {"Host": f"127.0.0.1:{server.port}", "Cookie": f"{cookie_of(server)}={server.key}", POST_HEADER: "1",
               "Content-Type": "application/json"}
    headers |= {name.replace("_", "-"): value for name, value in changes.items()}
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    data = None if method == "GET" else json.dumps(body)
    connection.request(method, path, data, {k: v for k, v in headers.items() if v is not None})
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response, data


def test_the_printed_address_opens_the_page_and_drops_the_key(server):
    url = urlsplit(server.address)
    response, _ = ask(server, "GET", f"/?{url.query}", Cookie=None)
    assert (response.status, response.headers["Location"]) == (303, "/")
    cookie = response.headers["Set-Cookie"]
    # A Facet on another computer may link to this page: a stricter cookie would stay away from that link.
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    response, page = ask(server, "GET", "/", Cookie=cookie.partition(";")[0])
    assert response.status == 200
    nonce = re.search(rb'<app-root ngCspNonce="([\w-]{20,})">', page)[1].decode()
    assert f"style-src 'self' 'nonce-{nonce}'" in response.headers["Content-Security-Policy"]
    assert nonce.encode() not in ask(server, "GET", "/")[1]


def test_the_address_for_the_browser_opens_the_page_once(server):
    """Every account of a computer can see the command that starts a browser, but not the terminal."""
    first, second = (urlsplit(server.address_for_browser()).query for _ in range(2))
    assert server.key not in first + second and first != second
    for query, status in ((first, 303), (first, 403), (second, 303), (urlsplit(server.address).query, 303)):
        response, _ = ask(server, "GET", f"/?{query}", Cookie=None)
        assert response.status == status
        assert (status == 303) == (server.key in response.headers.get("Set-Cookie", ""))


@pytest.mark.parametrize(("facet_url", "host"), [
    ("http://localhost:5000", "localhost"), ("http://127.0.0.1:5000", "127.0.0.1"), ("https://nas.example", "127.0.0.1")])
def test_the_address_has_the_host_name_of_a_facet_on_this_computer(fake_facet, facet_url, host):
    """Only then does the browser send the language that was chosen in Facet."""
    server = Server(Work(Facet(fake_facet.url, TOKEN), Settings(facet_url=facet_url)), 0)
    for one in server._sockets:
        one.close()
    assert {urlsplit(address).hostname for address in (server.address, server.address_for_browser())} == {host}


def test_nobody_else_can_listen_where_a_browser_looks_for_localhost(server):
    hosts = ["127.0.0.1"]
    try:
        socket.create_server(("::1", 0), family=socket.AF_INET6).close()
        hosts.append("::1")
    except OSError:
        pass  # no IPv6 here
    assert [one.getsockname()[0] for one in server._sockets] == hosts
    for host in hosts:
        connection = http.client.HTTPConnection(host, server.port, timeout=10)
        connection.request("GET", "/api/state", headers={"Host": f"localhost:{server.port}"})
        assert connection.getresponse().status == 403  # facet-merge asks for its key
        connection.close()


OPENED = "path=%5C%5CNas%5CPhotos%5Ca%20%26%20b%231.jpg&lang=fr"  # what Facet's "Open in…" adds to the address


def test_a_link_to_the_other_name_of_this_computer_leads_to_the_page(server):
    """The key is a cookie of one of them, and an add-on can only tell Facet one address."""
    other = f"localhost:{server.port}"
    response, _ = ask(server, "GET", f"/?{OPENED}", Host=other, Cookie=None)
    assert (response.status, response.headers["Location"]) == (303, f"http://127.0.0.1:{server.port}/?{OPENED}")
    assert "Set-Cookie" not in response.headers
    assert ask(server, "GET", f"/?{OPENED}")[0].status == 200
    assert ask(server, "GET", f"/?{OPENED}", Host=other)[0].status == 200  # the key was given to this name
    assert ask(server, "GET", f"/?{OPENED}", Cookie=None)[0].status == 403  # and here there is no other to try


@pytest.mark.parametrize("path", ["/?key=wrong", "/?code=wrong", "/api/state", "/api/set?path=%2Fp%2Fc.jpg", "/main.js"])
def test_only_the_page_leads_to_the_other_name(server, path):
    assert ask(server, "GET", path, Host=f"localhost:{server.port}", Cookie=None)[0].status == 403


@pytest.mark.skipif(sys.platform != "linux", reason="Only Linux shows other accounts how a program was started")
def test_another_account_cannot_use_the_address_for_the_browser(server, monkeypatch):
    query = urlsplit(server.address_for_browser()).query
    with monkeypatch.context() as patch:
        patch.setattr(server_module.os, "getuid", lambda uid=os.getuid(): uid + 1)
        response, _ = ask(server, "GET", f"/?{query}", Cookie=None)
        assert response.status == 403 and "Set-Cookie" not in response.headers
        assert ask(server, "GET", f"/?{urlsplit(server.address).query}", Cookie=None)[0].status == 303
    # The code is still there for the user. What a header says about the sender counts for nothing.
    assert ask(server, "GET", f"/?{query}", Cookie=None, X_Forwarded_For="127.0.0.1:1")[0].status == 303


def test_nobody_else_can_show_or_keep_the_page(server):
    for path in ("/", "/main.js", "/api/state", "/nothing"):
        response, _ = ask(server, "GET", path)
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        policy = response.headers["Content-Security-Policy"]
        assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy and "unsafe" not in policy


@pytest.mark.parametrize("path", ["/../work.py", "/%2e%2e/work.py", "/..%2fwork.py", "/pictures/result/..%2f..%2fx.jpg",
                                  "/pictures/other/0123456789abcdef.jpg", "/docs", "/openapi.json"])
def test_nothing_else_can_be_read(server, tmp_path, path):
    (tmp_path / "work.py").write_text("secret", encoding="utf-8")
    response, data = ask(server, "GET", path)
    assert response.status in (404, 422)
    assert b"secret" not in data


@pytest.mark.parametrize("path", ["/", "/main.js", "/api/sets", "/api/state", "/?key=wrong",
                                  "/pictures/frame/0123456789abcdef.jpg"])
@pytest.mark.parametrize("changes", [{"Cookie": None}, {"Cookie": "{}=wrong"}, {"Host": "evil.example:5070"}])
def test_nothing_is_shown_without_the_key_or_under_another_name(server, path, changes):
    changes = {name: value and value.replace("{}", cookie_of(server)) for name, value in changes.items()}
    response, data = ask(server, "GET", path, **changes)
    assert response.status == 403
    assert b".jpg" not in data


def test_the_sets_are_listed(server):
    response, data = ask(server, "GET", "/api/sets")
    assert response.status == 200
    row, = json.loads(data)["sets"]
    assert (row["name"], row["folder"], row["frames"], row["merged"]) == ("<b>.jpg", "/p", 2, "")


def found(server, photo: str) -> str:
    response, data = ask(server, "GET", f"/api/set?path={quote(photo, safe='')}")
    assert response.status == 200, data
    return json.loads(data)["id"]


def test_the_set_of_a_photo_is_found_by_any_frame(server, fake_facet):
    """Facet opens the page with the photo that is on its screen, which need not be the one that names the set."""
    set_id = next(iter(server.work.sets))
    assert [found(server, one) for one in ("/p/<b>.jpg", "/p/c.jpg")] == [set_id] * 2
    fake_facet.alone = {"/p/alone.jpg"}
    assert [found(server, one) for one in ("/p/alone.jpg", "/p/unknown.jpg")] == ["", ""]
    assert ask(server, "GET", "/api/set")[0].status == 422


def test_the_set_of_a_photo_is_found_when_facet_detected_it_meanwhile(server, fake_facet):
    path = "\\\\Nas\\Photos\\n & 1+2#é.cr3"
    fake_facet.sets[path] = ("panorama", [{"path": "/p/n0.cr3"}, {"path": path}])
    new = found(server, "/p/n0.cr3")
    assert server.work.sets[new].lead == path
    assert found(server, path) == new


def test_a_merged_photo_leads_to_its_set(server, fake_facet, tmp_path):
    fake_facet.alone = {"/p/b_hdr.jpg", str(tmp_path / "c_hdr.jpg")}
    fake_facet.made = {"/p/b_hdr.jpg": {"/p/<b>.jpg", "/p/c.jpg"}}  # merged on another computer
    server.work.refresh()
    set_id = next(iter(server.work.sets))
    assert found(server, "/p/b_hdr.jpg") == set_id
    fake_facet.made = {}
    server.work.refresh()
    assert found(server, "/p/b_hdr.jpg") == ""
    merged = tmp_path / "c_hdr.jpg"
    merged.write_bytes(b"merged here a moment ago")
    chosen = server.work.sets[set_id]
    server.work._merges.add(chosen, ["/p/<b>.jpg", "/p/c.jpg"], merged, False)
    assert found(server, str(merged)) == set_id
    fake_facet.sets.clear()
    server.work.refresh()
    assert found(server, str(merged)) == ""  # the note is still there, the set is not


def test_a_photo_merged_since_the_sets_were_read_leads_to_its_set(server, fake_facet):
    """By another computer, or here before the last merge of the same set."""
    fake_facet.alone = {"/p/b_hdr.jpg"}
    fake_facet.made = {"/p/b_hdr.jpg": {"/p/<b>.jpg", "/p/c.jpg"}}
    assert found(server, "/p/b_hdr.jpg") == next(iter(server.work.sets))


def test_a_facet_that_does_not_answer_is_not_a_photo_without_a_set(server, fake_facet):
    fake_facet.before = lambda *_: 500
    response, data = ask(server, "GET", "/api/set?path=%2Fp%2Fc.jpg")
    assert (response.status, json.loads(data)["detail"]) == (502, "Facet answered with HTTP 500")


@pytest.mark.parametrize("changes", [{POST_HEADER: None}, {"Cookie": None}, {"Host": "evil.example"}])
def test_another_site_cannot_start_a_merge(server, changes):
    changes = {name.replace("-", "_"): value for name, value in changes.items()}
    set_id = next(iter(server.work.sets))
    assert ask(server, "POST", "/api/merge", {"ids": [set_id], "format": "jpeg"}, **changes)[0].status == 403
    assert server.work.state()["jobs"] == []


def test_a_merge_is_queued_once_and_can_be_stopped(server):
    set_id = next(iter(server.work.sets))
    for _ in range(2):
        assert ask(server, "POST", "/api/merge", {"ids": [set_id, "0" * 16], "format": "tiff"})[0].status == 204
    job, = json.loads(ask(server, "GET", "/api/state")[1])["jobs"]
    assert (job["state"], job["format"], job["name"]) == ("waiting", "tiff", "<b>.jpg")
    ask(server, "POST", "/api/stop", {"ids": [set_id]})
    assert server.work.state()["jobs"][0]["state"] == "stopped"


def test_only_a_merge_that_ended_can_leave_the_list(server):
    set_id = next(iter(server.work.sets))
    ask(server, "POST", "/api/merge", {"ids": [set_id], "format": "jpeg"})
    ask(server, "POST", "/api/forget", {"ids": [set_id]})
    assert [job["state"] for job in server.work.state()["jobs"]] == ["waiting"]
    ask(server, "POST", "/api/stop", {"ids": [set_id]})
    ask(server, "POST", "/api/forget", {"ids": [set_id, "0" * 16]})
    assert server.work.state()["jobs"] == []


@pytest.mark.parametrize("body", [[], {"ids": 5}, {"ids": [5]}, {"ids": ["../x"], "format": "jpeg"}, {"ids": []},
                                  {"ids": [], "format": "png"}])
def test_a_wrong_request_is_refused(server, body):
    assert ask(server, "POST", "/api/merge", body)[0].status == 422


def test_a_long_request_is_refused(server):
    assert ask(server, "POST", "/api/pictures", {"ids": ["0" * 16] * (MAX_BODY // 20)})[0].status == 413


def test_a_frame_is_shown_until_there_is_a_preview(server, fake_facet, monkeypatch):
    held, set_id = threading.Event(), next(iter(server.work.sets))
    fake_facet.thumbnails["/p/<b>.jpg"] = b"one frame"

    def slow_preview(facet, chosen, out, stop):
        held.wait(10)
        out.write_bytes(b"the preview")
    monkeypatch.setattr(work_module, "make_preview", slow_preview)
    server.work.start()
    assert ask(server, "GET", f"/pictures/frame/{set_id}.jpg")[0].status == 404
    ask(server, "POST", "/api/pictures", {"ids": [set_id]})
    assert wait_for(lambda: server.work.state()["frames"] == [set_id])
    assert ask(server, "GET", f"/pictures/frame/{set_id}.jpg")[1] == b"one frame"
    assert (server.work.state()["previews"], server.work.state()["making"]) == ({}, [set_id])
    held.set()
    assert wait_for(lambda: server.work.state()["previews"] == {set_id: ""})
    assert ask(server, "GET", f"/pictures/preview/{set_id}.jpg")[1] == b"the preview"
    calls = len(fake_facet.calls)
    server.work.refresh()  # both are still known after a new start
    state = server.work.state()
    assert (state["frames"], state["previews"]) == ([set_id], {set_id: ""})
    ask(server, "POST", "/api/pictures", {"ids": [set_id]})
    time.sleep(0.1)
    assert [name for name, _ in fake_facet.calls[calls:]] == ["list_sets"]
    server.work.close()


def test_the_page_sees_each_step_and_the_time_that_passes(server, monkeypatch):
    go_on, set_id = threading.Event(), next(iter(server.work.sets))

    def slow_merge(facet, merges, chosen, settings, report, stop, refused):
        report("Joining the frames", 0.8)
        go_on.wait(10)
        raise MergeError("The frames do not line up")
    monkeypatch.setattr(work_module, "merge_and_note", slow_merge)
    server.work.start()
    ask(server, "POST", "/api/merge", {"ids": [set_id], "format": "jpeg"})

    def job() -> dict:
        return json.loads(ask(server, "GET", "/api/state")[1])["jobs"][0]
    assert wait_for(lambda: job()["step"] == "Joining the frames")
    assert wait_for(lambda: job()["seconds"] >= 1)  # though the step stays the same
    assert (job()["state"], job()["share"]) == ("running", 0.8)
    ask(server, "POST", "/api/stop", {"ids": [set_id]})
    assert job()["step"] == "Stopping"
    go_on.set()
    assert wait_for(lambda: job()["state"] == "failed")
    assert job()["error"] == "The frames do not line up"
    server.work.close()


@pytest.mark.parametrize("problem", ["", "The photo is saved, but facet-merge could not note that"])
def test_a_merge_that_is_done_shows_its_photo(server, monkeypatch, tmp_path, problem):
    set_id = next(iter(server.work.sets))

    def quick_merge(facet, merges, chosen, settings, report, stop, refused):
        for path, content in zip(result_pictures(chosen.id), (b"small", b"large"), strict=True):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        return tmp_path / f"a_hdr.{settings.format}", problem
    monkeypatch.setattr(work_module, "merge_and_note", quick_merge)
    assert ask(server, "GET", f"/pictures/result/{set_id}.jpg")[0].status == 404
    server.work.start()
    ask(server, "POST", "/api/merge", {"ids": [set_id], "format": "tiff"})
    assert wait_for(lambda: server.work.state()["jobs"][0]["state"] == "done")
    job, = json.loads(ask(server, "GET", "/api/state")[1])["jobs"]
    assert (Path(job["result"]), job["error"]) == (tmp_path / "a_hdr.tiff", problem)
    assert ask(server, "GET", f"/pictures/result/{set_id}.jpg")[1] == b"small"
    assert ask(server, "GET", f"/pictures/large/{set_id}.jpg")[1] == b"large"
    server.work.close()


def test_the_name_of_a_picture_cannot_leave_the_cache(server):
    for path in ("/pictures/preview/../../settings.toml", "/pictures/result/..%2f..%2ftoken.txt", "/token.txt",
                 "/pictures/preview/xyz.jpg"):
        assert ask(server, "GET", path)[0].status == 404


def test_facets_message_reaches_the_page(server, fake_facet):
    fake_facet.before = lambda *_: {"ok": False, "error": "busy", "message": "Facet is busy"}
    response, data = ask(server, "POST", "/api/refresh", {})
    assert response.status == 502
    assert json.loads(data)["detail"] == "Facet is busy"


def in_the_language(server, language: str) -> dict[str, str]:
    """The headers of a browser in which this language was chosen in Facet."""
    return {"Cookie": f"{cookie_of(server)}={server.key}; facet_lang={language}", "Accept-Language": "de"}


def test_the_page_gets_its_texts_in_the_language_chosen_in_facet(server):
    given = json.loads(ask(server, "GET", "/api/i18n", **in_the_language(server, "fr"))[1])
    assert (given["language"], given["texts"]["card.merge"]) == ("fr", "Fusionner")
    assert [one["code"] for one in given["languages"]] == ["en", "fr", "de", "it", "es", "pt", "zh", "ja", "ko"]
    given = json.loads(ask(server, "GET", "/api/i18n", Accept_Language="de-DE,de;q=0.9")[1])
    assert (given["language"], given["texts"]["card.merge"]) == ("de", "Zusammenfügen")


def test_the_language_facet_opened_the_page_in_comes_first(server):
    """Facet may run under another host name, where the browser does not send the cookie it wrote."""
    german = in_the_language(server, "de")
    for query, language in (("?lang=fr", "fr"), ("?lang=xx", "de"), ("?lang=", "de"), ("", "de")):
        assert json.loads(ask(server, "GET", f"/api/i18n{query}", **german)[1])["language"] == language
        assert json.loads(ask(server, "GET", f"/api/state{query}", **german)[1])["language"] == language
    refused = ask(server, "GET", f"/?{OPENED}", Cookie=None)[1].decode()
    assert refused == "Ouvrez l'adresse que facet-merge a affichée à son démarrage."


def test_messages_follow_the_language_of_each_request(server, fake_facet, monkeypatch, tmp_path):
    held, set_id = threading.Event(), next(iter(server.work.sets))

    def merge(facet, merges, chosen, settings, report, stop, refused):
        report(Text("step.develop", number=2, count=3), 0.5)
        held.wait(10)
        return tmp_path / "a_hdr.jpg", Text("work.not_told", reason=Text("facet.http", code=500))
    monkeypatch.setattr(work_module, "merge_and_note", merge)
    server.work.start()
    ask(server, "POST", "/api/merge", {"ids": [set_id], "format": "jpeg"})

    def job(language: str) -> dict:
        state = json.loads(ask(server, "GET", "/api/state", **in_the_language(server, language))[1])
        assert state["language"] == language
        return state["jobs"][0]
    assert wait_for(lambda: job("fr")["step"] == "Développement de 2 sur 3")
    assert job("en")["step"] == "Developing 2 of 3"
    held.set()
    assert wait_for(lambda: job("en")["state"] == "done")
    assert job("en")["error"] == "The photo is saved, but Facet could not be told about it: Facet answered with HTTP 500"
    assert job("de")["error"] == ("Das Foto ist gespeichert, aber Facet konnte nicht darüber informiert werden: "
                                  "Facet hat mit HTTP 500 geantwortet")
    server.work.close()
    fake_facet.before = lambda name, arguments: 500
    response, data = ask(server, "POST", "/api/refresh", {}, **in_the_language(server, "fr"))
    assert (response.status, json.loads(data)["detail"]) == (502, "Facet a répondu avec le code HTTP 500")
    refused = ask(server, "GET", "/", Cookie="facet_lang=fr")[1].decode()
    assert refused == "Ouvrez l'adresse que facet-merge a affichée à son démarrage."
