"""Finding and starting Hugin, darktable and ExifTool, on Linux, Windows and macOS.

A program only ever gets options and names made here (``0001.tif``), relative to a work folder. The name of a photo
never reaches a command line: some of these programs read options, or commands, from a name.
"""

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from facet_merge.texts import Text

HUGIN = ("align_image_stack", "enfuse", "enblend", "pto_gen", "cpfind", "cpclean", "autooptimiser", "checkpto",
         "pano_modify", "nona", "hugin_executor")
EXIFTOOL = "exiftool"
DARKTABLE = "darktable-cli"
LIMIT_S = 60 * 60

# Where the installers put them, for the systems whose installers do not add them to PATH.
_FOLDERS = {
    "win32": (r"%ProgramFiles%\Hugin\bin", r"%ProgramFiles%\darktable\bin", r"%ProgramFiles%\ExifTool",
              r"%LOCALAPPDATA%\Programs\ExifTool", r"%ProgramFiles(x86)%\Hugin\bin"),
    "darwin": ("/Applications/Hugin/Hugin.app/Contents/MacOS", "/Applications/Hugin.app/Contents/MacOS",
               "/Applications/Hugin/tools_mac", "/Applications/darktable.app/Contents/MacOS",
               "/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin"),
}


class ProgramError(Exception):
    """A program is missing, failed, or took too long."""


class TookTooLong(ProgramError):
    """A program was ended at its time limit."""


class Stopped(Exception):
    """The user stopped the merge."""


def find(name: str, chosen: Mapping[str, str] | None = None) -> str | None:
    """The full path of a program: as named in the settings, else from PATH, else where installers put it."""
    if chosen and name in chosen:
        return chosen[name] if Path(chosen[name]).is_file() else None
    if sys.platform == "win32":
        # Without this, Windows would first look in the current folder, which can hold anything.
        os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    folders = [os.path.expandvars(folder) for folder in _FOLDERS.get(sys.platform, ())]
    return shutil.which(name) or shutil.which(name, path=os.pathsep.join(folders))


def _family(pid: int) -> list[int]:
    """A process and all that it started, directly or not (Linux and macOS)."""
    ps = ["ps", "-A", "-o", "pid=", "-o", "ppid="]
    listed = subprocess.run(ps, capture_output=True, text=True, check=False)
    children: dict[int, list[int]] = {}
    for line in listed.stdout.splitlines():
        child, parent = map(int, line.split())
        children.setdefault(parent, []).append(child)
    family = [pid]
    for one in family:  # it grows while it is read
        family += children.get(one, [])
    return family


def _kill(process: subprocess.Popen) -> None:
    """End a program and everything it started."""
    if sys.platform == "win32":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        subprocess.run([taskkill, "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        # hugin_executor starts nona and enblend in groups of their own: ending its own group does not reach them.
        with contextlib.suppress(OSError):
            os.kill(process.pid, signal.SIGSTOP)  # it starts no other program while they are looked for
            for pid in _family(process.pid)[1:]:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
    process.kill()
    process.wait()


def run_to_end(name: str, command: Sequence[str], stop: threading.Event, limit_s: float, **options: Any) -> int:
    """Run a program with low priority and return its exit code. Nothing it started is left when it is stopped."""
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    else:
        options["start_new_session"] = True
        if nice := shutil.which("nice"):
            command = [nice, "-n", "10", *command]
    try:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, **options)
    except OSError as error:
        raise ProgramError(Text("program.not_started", name=name, reason=error.strerror)) from error
    end = time.monotonic() + limit_s
    try:
        while process.poll() is None:
            if stop.wait(0.05):
                raise Stopped("Stopped")
            if time.monotonic() > end:
                raise TookTooLong(Text("program.too_long", name=name, seconds=round(limit_s)))
    finally:
        if process.poll() is None:
            _kill(process)
    return process.returncode


class Programs:
    """Starts programs in one work folder, writes what they say to ``log.txt``, and ends them when asked to stop."""

    def __init__(self, work: Path, chosen: Mapping[str, str] | None = None, stop: threading.Event | None = None):
        self.work = work
        self.log = work / "log.txt"
        self._chosen = chosen or {}
        self._stop = stop or threading.Event()
        # Their temporary files are large, and the system's folder for those can be in memory.
        self._environment = {**os.environ, "LC_ALL": "C.UTF-8", **dict.fromkeys(("TMPDIR", "TMP", "TEMP"), str(work))}

    def check_stop(self) -> None:
        if self._stop.is_set():
            raise Stopped("Stopped")

    def run(self, name: str, *arguments: str, limit_s: float = LIMIT_S) -> None:
        self.check_stop()
        path = find(name, self._chosen)
        if path is None:
            raise ProgramError(Text("program.missing", name=name))
        with self.log.open("ab") as log:
            log.write(f"\n$ {name} {' '.join(arguments)}\n".encode())
            log.flush()
            code = run_to_end(name, [path, *arguments], self._stop, limit_s, cwd=self.work, stdout=log,
                              stderr=subprocess.STDOUT, env=self._environment)
        if code:
            raise ProgramError(Text("program.failed", name=name,
                                    reason=self.last_words() or Text("program.exit_code", code=code)))

    def last_words(self) -> str:
        """The last line in the log, for an error message."""
        lines = self.log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        return lines[-1].strip()[:300] if lines and not lines[-1].startswith("$ ") else ""

    def exiftool(self, *commands: list[str]) -> None:
        """Run ExifTool commands, each a list of arguments, through an argument file."""
        lines = [line for command in commands for line in ("-execute", *command)][1:]
        if any("\n" in line or "\r" in line for line in lines):
            raise ProgramError(Text("program.line_break"))
        (self.work / "exiftool.args").write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.run(EXIFTOOL, "-@", "exiftool.args", "-common_args", "-q", "-overwrite_original")
