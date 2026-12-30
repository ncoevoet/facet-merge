import base64
import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from facet_merge import settings
from facet_merge.places import HOME_ENV, split
from facet_merge.programs import EXIFTOOL, HUGIN, find
from facet_merge.sets import BRACKET, PANORAMA

TOKEN = "test-token"
THEIRS = "\\\\Nas\\Photos"


def wait_for(condition: Callable[[], object], seconds: float = 10) -> bool:
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(0.02)
    return bool(condition())


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch) -> Path:
    """Settings, cache and work folders of a test never touch those of the user."""
    folder = tmp_path / "home folder é"
    monkeypatch.setenv(HOME_ENV, str(folder))
    monkeypatch.delenv("FACET_MERGE_TOKEN", raising=False)
    return folder


@pytest.fixture
def needs_hugin():
    missing = [name for name in (*HUGIN, EXIFTOOL) if find(name) is None]
    if missing and os.environ.get("NEED_HUGIN"):
        pytest.fail(f"not installed: {', '.join(missing)}")
    if missing:
        pytest.skip(f"not installed: {', '.join(missing)}")


def scene(width: int, height: int, seed: int = 7) -> np.ndarray:
    """A made-up picture with details everywhere, 8 bits."""
    rng = np.random.default_rng(seed)
    rough = cv2.resize(rng.integers(40, 200, (height // 60, width // 60, 3), np.uint8), (width, height),
                       interpolation=cv2.INTER_CUBIC)
    for _ in range(width * height // 4000):
        x, y = int(rng.integers(width)), int(rng.integers(height))
        size = int(rng.integers(4, 40))
        colour = tuple(int(c) for c in rng.integers(20, 235, 3))
        if rng.random() < 0.5:
            cv2.rectangle(rough, (x, y), (x + size, y + int(rng.integers(4, 40))), colour, -1)
        else:
            cv2.circle(rough, (x, y), size // 2, colour, -1, cv2.LINE_AA)
    return cv2.GaussianBlur(rough, (0, 0), 0.8)


def photo(path: Path, picture: np.ndarray, shutter: float, second: int) -> dict:
    """Save a picture as a camera would. Returns the row that Facet has for it."""
    exif = Image.Exif()
    exif[0x010F], exif[0x0110] = "Maker", "Model 1"
    taken = f"2025:01:02 03:04:{second:02d}"
    exif.get_ifd(0x8769).update({0x9003: taken, 0x9004: taken, 0x829A: shutter, 0x829D: 8.0, 0x8827: 100,
                                 0x920A: 200.0, 0xA405: 200})
    path.parent.mkdir(exist_ok=True)
    Image.fromarray(cv2.cvtColor(picture, cv2.COLOR_BGR2RGB)).save(path, quality=95, exif=exif)
    return {"path": f"{THEIRS}\\{path.name}", "date_taken": taken, "f_stop": 8.0,
            "shutter_speed": str(shutter), "iso": 100}


class FakeFacet:
    """Answers the tools the way Facet does. ``sets`` maps a lead path to its kind and rows."""

    def __init__(self) -> None:
        self.sets: dict[str, tuple[str, list[dict]]] = {}
        self.made: dict[str, set[str]] = {}  # the photos made from others, and which
        self.alone: set[str] = set()  # the photos in no set
        self.busy = False
        self.thumbnails: dict[str, bytes] = {}
        self.calls: list[tuple[str, dict]] = []
        # Returns None, or what to do instead: a number is an HTTP status, bytes are an answer that is cut short.
        self.before: Callable[[str, dict], dict | int | bytes | None] = lambda name, arguments: None
        self.elsewhere = "http://127.0.0.1:9/mcp"  # where a redirect points
        self.page = 100
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                fake.calls.append(("GET", {}))
                self.send_error(404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path != "/mcp" or self.headers["Authorization"] != f"Bearer {TOKEN}":
                    self.send_response(401)
                    self.end_headers()
                    return
                name, arguments = body["params"]["name"], body["params"]["arguments"]
                fake.calls.append((name, arguments))
                special = fake.before(name, arguments)
                if isinstance(special, int):
                    self.send_response(special)
                    self.send_header("Location", fake.elsewhere)
                    self.end_headers()
                    return
                if isinstance(special, bytes):
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(special) + 100))
                    self.end_headers()
                    self.wfile.write(special)
                    return
                content = fake.answer(name, arguments) if special is None else fake.text(special)
                data = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": {"content": content}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def text(envelope: dict) -> list[dict]:
        return [{"type": "text", "text": json.dumps(envelope)}]

    def answer(self, name: str, arguments: dict) -> list[dict]:
        if name == "list_sets":
            leads = [lead for lead in sorted(self.sets) if lead > arguments["cursor"]]
            rows = [{"kind": self.sets[lead][0], "lead_path": lead, "frame_count": len(self.sets[lead][1]),
                     "photos_made": sorted(photo for photo, sources in self.made.items() if lead in sources)}
                    for lead in leads[:self.page]]
            more = len(leads) > self.page
            return self.text({"ok": True, "data": {"rows": rows, "total": len(self.sets), "has_more": more,
                                                   "next_cursor": rows[-1]["lead_path"] if more else None}})
        asked = arguments["sources"] if name == "link_made_from" else [arguments["path"]]
        known: dict[str, list[dict]] = {path: [] for path in self.alone}
        known |= {row["path"]: rows for _, rows in self.sets.values() for row in rows}
        if not known.keys() >= set(asked):
            return self.text({"ok": False, "error": "not_found", "message": "No such set"})
        rows = known[asked[0]]
        if name == "link_made_from":
            self.made[asked[0].replace(split(asked[0])[1], arguments["name"])] = set(asked)
            return self.text({"ok": True, "data": {"scan": {"started": not self.busy, "busy": self.busy}}})
        if name == "get_set":
            at = arguments["offset"]
            return self.text({"ok": True, "data": {"rows": rows[at:at + self.page], "total": len(rows),
                                                   "has_more": len(rows) > at + self.page}})
        image = {"type": "image", "mimeType": "image/jpeg",
                 "data": base64.b64encode(self.thumbnails[arguments["path"]]).decode()}
        return [image, *self.text({"ok": True, "data": {}})]


def _running_facet() -> Iterator[FakeFacet]:
    fake = FakeFacet()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


fake_facet = pytest.fixture(_running_facet, name="fake_facet")
other_facet = pytest.fixture(_running_facet, name="other_facet")


@pytest.fixture
def library(tmp_path, fake_facet) -> Path:
    """Four overlapping frames and a bracket of three, in a folder that Facet names as Windows does."""
    folder = tmp_path / "phötos with spaces"
    wide = scene(2100, 640)
    panorama = [photo(folder / f"pano {i}.jpg", wide[:, i * 420:i * 420 + 840], 0.01, i) for i in range(4)]
    bracket = []
    for number, (ev, gain) in enumerate(((0, 0.6), (-2, 0.3), (2, 1.0))):
        picture = np.clip(scene(960, 640, seed=3) * gain, 0, 255).astype(np.uint8)
        row = photo(folder / f"hdr {number}.jpg", picture, 0.01 * 2 ** ev, 10 + number)
        bracket.append({**row, "ev_offset": ev})
    fake_facet.sets = {panorama[0]["path"]: (PANORAMA, panorama), bracket[0]["path"]: (BRACKET, bracket)}
    for path in folder.iterdir():
        fake_facet.thumbnails[f"{THEIRS}\\{path.name}"] = path.read_bytes()
    settings.write_template()
    settings.settings_file().write_text(f"facet_url = '{fake_facet.url}'\n[folders]\n'{THEIRS}' = '{folder}'\n",
                                        encoding="utf-8")
    settings.save_token(TOKEN)
    return folder
