import signal
import socket
import subprocess
import sys
import time

import pytest
from conftest import THEIRS, wait_for

from facet_merge import cli, settings
from facet_merge.sets import BRACKET, PANORAMA


@pytest.fixture
def merged(monkeypatch, tmp_path):
    """Notes the sets that would be merged. The second one fails, the third one cannot be noted."""
    asked = []

    def merge_and_note(facet, merges, chosen, chosen_settings, report, stop, refused):
        asked.append((chosen.kind, chosen_settings.format))
        if len(asked) == 2:
            raise RuntimeError("a mistake of ours")
        return tmp_path / f"{len(asked)}.jpg", "but it was not noted" if len(asked) == 3 else ""
    monkeypatch.setattr(cli, "merge_and_note", merge_and_note)
    return asked


def test_check_names_a_folder_it_cannot_reach(library, capsys):
    settings.settings_file().write_text(settings.settings_file().read_text(encoding="utf-8").replace(
        "phötos", "gone"), encoding="utf-8")
    assert cli.main(["check"]) == 1
    assert "NO  Photos:" in capsys.readouterr().out


def test_nothing_is_merged_unless_asked(library, merged, capsys):
    assert cli.main(["merge"]) == 0
    assert "2 sets. Add --apply" in capsys.readouterr().out
    assert merged == []


@pytest.mark.parametrize(("options", "kinds"), [
    ([], [BRACKET, PANORAMA]), (["--limit", "1"], [BRACKET]), (["--kind", "panorama"], [PANORAMA]),
    (["--path-prefix", THEIRS.lower()], [BRACKET, PANORAMA]), (["--path-prefix", f"{THEIRS}\\other"], []),
    (["--path-prefix", THEIRS[:-1]], []),
])
def test_sets_are_chosen_by_their_kind_folder_and_number(library, merged, options, kinds, capsys):
    cli.main(["merge", "--apply", *options])
    assert [kind for kind, _ in merged] == kinds
    assert ("Nothing to merge." in capsys.readouterr().out) == (not kinds)


def test_it_waits_until_facet_has_time_for_the_last_photos(library, merged, monkeypatch, capsys):
    answers = [False, False, True]
    monkeypatch.setattr(cli, "tell_again", lambda *_: answers.pop(0))
    monkeypatch.setattr(cli, "TELL_AGAIN_S", 0)
    cli.main(["merge", "--apply", "--limit", "1"])
    assert capsys.readouterr().out.count("Waiting for Facet") == 1
    assert answers == []
    monkeypatch.setattr(cli, "tell_again", lambda *_: False)
    monkeypatch.setattr(cli, "WAIT_FOR_FACET_S", 0.05)
    cli.main(["merge", "--apply", "--limit", "1"])
    assert "still busy" in capsys.readouterr().out


def test_photos_that_facet_does_not_link_are_counted_with_the_reason(library, merged, monkeypatch, capsys):
    def refuse(_facet, _merges, _stop, refused):
        refused.update({cli.Path("a"): "needs edition", cli.Path("b"): "needs edition"})
        return True
    monkeypatch.setattr(cli, "tell_again", refuse)
    assert cli.main(["merge", "--apply", "--limit", "1"]) == 0
    assert "does not link 2 of the merged photos: needs edition" in capsys.readouterr().err


def test_check_says_when_facet_cannot_be_told(library, fake_facet, capsys):
    fake_facet.before = lambda name, _: {"ok": False, "error": "forbidden_level", "message": "needs edition"} \
        if name == "link_made_from" else None
    assert cli.main(["check"]) == 1
    assert "NO  Facet cannot be told about merged photos: needs edition" in capsys.readouterr().out


def test_one_set_that_fails_does_not_stop_the_others(library, fake_facet, merged, capsys):
    fake_facet.sets["/z.jpg"] = (BRACKET, [{"path": "/z.jpg"}, {"path": "/y.jpg"}])
    assert cli.main(["merge", "--apply", "--format", "tiff"]) == 1
    out, err = capsys.readouterr()
    assert [file_format for _, file_format in merged] == ["tiff"] * 3
    assert out.count("saved as") == 2
    assert "a mistake of ours" in err and "but it was not noted" in err


@pytest.mark.parametrize("port", ["99999", "-1", "http"])
def test_a_port_that_is_none_is_refused(port, capsys):
    with pytest.raises(SystemExit):
        cli.main(["serve", "--port", port])
    assert "a port is a number" in capsys.readouterr().err


def test_a_port_that_is_taken_is_said(library, monkeypatch, tmp_path, capsys):
    (tmp_path / "index.html").touch()
    monkeypatch.setattr(cli, "PAGE", tmp_path)
    with socket.create_server(("127.0.0.1", 0)) as other:
        port = other.getsockname()[1]
        assert cli.main(["serve", "--no-browser", "--port", str(port)]) == 1
    assert f"Port {port} cannot be used" in capsys.readouterr().err


def test_a_page_that_is_not_built_is_said(library, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "PAGE", tmp_path)
    assert cli.main(["serve", "--no-browser"]) == 1
    assert "The page is not built" in capsys.readouterr().err


def test_the_browser_never_gets_the_key(library, monkeypatch, tmp_path, capsys):
    """Every account of a computer can see how a program was started."""
    (tmp_path / "index.html").touch()
    opened = []
    monkeypatch.setattr(cli, "PAGE", tmp_path)
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    monkeypatch.setattr(cli.Server, "run", lambda server: opened.append(server.key))
    assert cli.main(["serve", "--port", "0"]) == 0
    address, key = opened
    assert "/?code=" in address and key not in address
    assert f"/?key={key}" in capsys.readouterr().out


def test_the_token_is_stored_and_not_shown(monkeypatch, capsys):
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: "secret-token")
    assert cli.main(["token"]) == 0
    assert settings.load_token() == "secret-token"
    assert "secret-token" not in "".join(capsys.readouterr())


def test_a_problem_with_the_token_is_said(library, capsys):
    settings.token_file().write_text("secret", encoding="utf-16")
    assert cli.main(["merge"]) == 1
    assert "cannot be read. Store the token with facet-merge token." in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a program without telling it")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP", "SIGINT"])
def test_being_told_to_end_is_like_ctrl_c(library, fake_facet, name):
    fake_facet.before = lambda *_: time.sleep(3)
    process = subprocess.Popen([sys.executable, "-m", "facet_merge", "merge"], stderr=subprocess.PIPE, text=True)
    assert wait_for(lambda: fake_facet.calls)
    process.send_signal(getattr(signal, name))
    _, err = process.communicate(timeout=20)
    assert (process.returncode, err) == (130, "Stopped\n")
