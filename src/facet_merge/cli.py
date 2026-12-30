"""The command line: ``facet-merge check``, ``token``, ``serve`` and ``merge``."""

import argparse
import getpass
import io
import signal
import sys
import threading
import webbrowser
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import NoReturn, get_args

from facet_merge import __version__
from facet_merge import settings as settings_module
from facet_merge.facet import Facet, FacetError
from facet_merge.merge import originals
from facet_merge.places import Unreachable, below, split
from facet_merge.programs import DARKTABLE, EXIFTOOL, HUGIN, find
from facet_merge.save import Merges
from facet_merge.server import PAGE, PORT, Server
from facet_merge.sets import KIND_NAMES, SetSummary
from facet_merge.settings import Format, Settings, SettingsError
from facet_merge.work import TELL_AGAIN_S, Work, explain, merge_and_note, merged_photos, tell_again

SAMPLE = 3  # sets whose files ``check`` looks for
WAIT_FOR_FACET_S = 600


def _port(text: str) -> int:
    if not text.isdecimal() or int(text) > 65535:
        raise argparse.ArgumentTypeError("a port is a number from 0 to 65535")
    return int(text)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="facet-merge", description="Merges the brackets and panoramas Facet found.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="see whether programs, token and photo folders are in order")
    commands.add_parser("token", help="store the add-on token you minted in Facet")
    serve = commands.add_parser("serve", help="open the local page with your sets")
    serve.add_argument("--port", type=_port, default=PORT)
    serve.add_argument("--no-browser", action="store_true", help="only print the address")
    merge = commands.add_parser("merge", help="merge sets without the page; lists them unless --apply is given")
    merge.add_argument("--kind", choices=sorted(KIND_NAMES))
    merge.add_argument("--path-prefix", default="", help="only sets in this folder, written as Facet shows it")
    merge.add_argument("--limit", type=int, help="at most this many sets")
    merge.add_argument("--format", choices=get_args(Format), help="instead of the format in the settings")
    merge.add_argument("--again", action="store_true", help="also sets that were merged before")
    merge.add_argument("--apply", action="store_true", help="merge them")
    return parser


def _connect(settings: Settings) -> Facet:
    return Facet(settings.facet_url, settings_module.load_token())


def check(settings: Settings) -> int:
    """Say what is in order and what is missing. Returns how many problems there are."""
    problems = 0

    def tell(good: bool, text: str) -> None:
        nonlocal problems
        problems += not good
        print(f"{'ok ' if good else 'NO '} {text}")

    missing = [name for name in HUGIN if find(name, settings.programs) is None]
    tell(not missing, "Hugin" if not missing else f"Hugin: {', '.join(missing)} not found")
    tell(find(EXIFTOOL, settings.programs) is not None, "ExifTool")
    if settings.developer != "rawpy":
        found = find(DARKTABLE, settings.programs) is not None
        tell(found or settings.developer == "auto",
             "darktable" if found else "darktable not found: RAW files are developed with the built-in converter")
    try:
        facet = _connect(settings)
        sets = facet.sets()
    except (FacetError, SettingsError) as error:
        tell(False, f"Facet: {error}")
        return problems
    tell(True, f"Facet at {settings.facet_url}: {len(sets)} sets")
    if not settings.save_to:
        refused = facet.why_not_link()
        tell(not refused, f"Facet cannot be told about merged photos: {refused}" if refused
             else "Facet can be told about merged photos")
    folders = list({split(one.lead)[0]: one for one in sets}.values())
    for one in folders[::max(1, len(folders) // SAMPLE)][:SAMPLE]:
        try:
            files = originals(facet.frames(one.lead), settings)
            tell(True, f"{len(files)} photos found in {files[0].parent}")
        except (FacetError, Unreachable) as error:
            tell(False, f"Photos: {error}")
    return problems


def _tell_the_rest(facet: Facet, merges: Merges, refused: dict[Path, str]) -> None:
    """Give Facet time to scan the last photos: it does one at a time."""
    end, said = threading.Event(), False
    timer = threading.Timer(WAIT_FOR_FACET_S, end.set)
    timer.daemon = True
    timer.start()
    while not tell_again(facet, merges, end, refused):
        if end.is_set():
            print("Facet is still busy or away. The next merge tells it about the photos that are left.")
            break
        if not said:
            print("Waiting for Facet, which is busy or away", flush=True)
        said = True
        end.wait(TELL_AGAIN_S)
    timer.cancel()
    for reason, count in Counter(refused.values()).items():
        print(f"Facet does not link {count} of the merged photos: {reason}", file=sys.stderr)


def merge_sets(settings: Settings, args: argparse.Namespace) -> int:
    """List or merge the chosen sets. Returns how many failed."""
    facet, merges = _connect(settings), Merges()
    if args.format:
        settings = replace(settings, format=args.format)
    sets = facet.sets()
    merged = {} if args.again else merged_photos(sets, merges, settings)
    chosen: list[SetSummary] = [one for one in sorted(sets, key=lambda one: one.lead)
                                if args.kind in (None, one.kind) and one.id not in merged
                                and (not args.path_prefix or below(one.lead, args.path_prefix) is not None)]
    chosen = chosen[:args.limit]
    failed, refused = 0, dict[Path, str]()
    for number, one in enumerate(chosen, 1):
        print(f"{number}/{len(chosen)}  {KIND_NAMES[one.kind]}, {one.frame_count} frames: {one.lead}", flush=True)
        if not args.apply:
            continue
        try:
            result, problem = merge_and_note(facet, merges, one, settings, lambda *_: None, threading.Event(), refused)
        except Exception as error:  # the other sets go on
            failed += 1
            print(f"      failed: {explain(error)}", file=sys.stderr)
            continue
        print(f"      saved as {result}")
        if problem:
            print(f"      {problem}", file=sys.stderr)
    if not chosen:
        print("Nothing to merge.")
    if args.apply:
        _tell_the_rest(facet, merges, refused)
    elif chosen:
        print(f"{len(chosen)} sets. Add --apply to merge them.")
    return failed


def serve(settings: Settings, port: int, open_browser: bool) -> None:
    if not PAGE.joinpath("index.html").is_file():
        raise SettingsError("The page is not built. Run npm ci and npm run build in the folder client.")
    work = Work(_connect(settings), settings)
    work.refresh()
    try:
        server = Server(work, port)
    except OSError as error:
        raise SettingsError(f"Port {port} cannot be used ({error.strerror}). Choose another with --port.") from error
    work.start()
    print(f"{len(work.sets)} sets. Open {server.address}\nCtrl+C stops facet-merge.", flush=True)
    if open_browser:
        webbrowser.open(server.address_for_browser())
    try:
        server.run()
    finally:
        work.close()


def _end(*_: object) -> NoReturn:
    raise KeyboardInterrupt


def _end_like_ctrl_c() -> None:
    """End the programs that run also when facet-merge is told to end, or its terminal is closed."""
    for name in ("SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        if number is not None and signal.getsignal(number) is signal.SIG_DFL:  # nohup has it ignored
            signal.signal(number, _end)


def main(arguments: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(arguments)
    _end_like_ctrl_c()
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")  # a Windows console may not know every letter of a name
    try:
        if settings_module.write_template():
            print(f"Created {settings_module.settings_file()}")
        settings = settings_module.load()
        if args.command == "token":
            settings_module.save_token(getpass.getpass("Token (it is not shown): "))
            print(f"Stored in {settings_module.token_file()}")
        elif args.command == "check":
            return 1 if check(settings) else 0
        elif args.command == "merge":
            return 1 if merge_sets(settings, args) else 0
        else:
            serve(settings, args.port, not args.no_browser)
    except (FacetError, SettingsError) as error:
        print(f"facet-merge: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped", file=sys.stderr)
        return 130
    return 0
