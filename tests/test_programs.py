import contextlib
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from conftest import wait_for

from facet_merge import programs
from facet_merge.programs import ProgramError, Programs, Stopped, find

PYTHON = {"tool": sys.executable}
# Starts a second process, notes its number, and waits: what hugin_executor does with nona and enblend.
PARENT = ("import subprocess, sys; from pathlib import Path; "
          "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session={}); "
          "Path('child').write_text(str(child.pid)); child.wait()")


def _runs(pid: int) -> bool:
    if sys.platform == "win32":
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, check=True)
        return str(pid) in listed.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    if sys.platform == "linux":  # ended, but nobody asked for its result yet
        with contextlib.suppress(OSError):  # it can end while it is read
            return ") Z " not in Path(f"/proc/{pid}/stat").read_text()
        return False
    return True


@pytest.mark.parametrize("own_session", [False, True])
def test_stopping_ends_a_program_and_what_it_started(tmp_path, own_session):
    stop, errors = threading.Event(), []

    def work():
        try:
            Programs(tmp_path, PYTHON, stop).run("tool", "-c", PARENT.format(own_session))
        except Stopped as error:
            errors.append(error)
    thread = threading.Thread(target=work)
    thread.start()
    assert wait_for(lambda: (tmp_path / "child").exists() and (tmp_path / "child").read_text())
    child = int((tmp_path / "child").read_text())
    assert _runs(child)
    stop.set()
    thread.join(timeout=20)
    assert len(errors) == 1
    assert wait_for(lambda: not _runs(child))


def test_a_program_that_takes_too_long_is_ended(tmp_path):
    with pytest.raises(ProgramError, match="stopped after"):
        Programs(tmp_path, PYTHON).run("tool", "-c", "import time; time.sleep(60)", limit_s=0.5)


def test_a_failure_says_the_programs_last_words(tmp_path):
    run = Programs(tmp_path, PYTHON)
    with pytest.raises(ProgramError, match="tool failed: no common points"):
        run.run("tool", "-c", "import sys; print('reading', flush=True); sys.exit('no common points')")
    assert "reading" in run.log.read_text()
    with pytest.raises(ProgramError, match="exit code 3"):
        run.run("tool", "-c", "raise SystemExit(3)")


def test_programs_put_their_temporary_files_in_the_work_folder(tmp_path):
    Programs(tmp_path, PYTHON).run("tool", "-c", "import tempfile; from pathlib import Path; "
                                                 "Path('where').write_text(tempfile.gettempdir())")
    assert Path((tmp_path / "where").read_text()).samefile(tmp_path)


def test_a_missing_program_is_named(tmp_path):
    with pytest.raises(ProgramError, match="no-such-tool was not found"):
        Programs(tmp_path).run("no-such-tool")
    assert find("tool", {"tool": str(tmp_path / "gone")}) is None


def test_programs_are_found_where_installers_put_them(tmp_path, monkeypatch):
    name = "tool.exe" if sys.platform == "win32" else "tool"
    (tmp_path / name).touch(mode=0o755)
    monkeypatch.setitem(programs._FOLDERS, sys.platform, ("/not/there", str(tmp_path)))
    assert Path(find("tool")).samefile(tmp_path / name)


def test_a_line_break_cannot_add_an_exiftool_option(tmp_path):
    with pytest.raises(ProgramError, match="line break"):
        Programs(tmp_path).exiftool(["-Artist=a\n-execute", "x.jpg"])
