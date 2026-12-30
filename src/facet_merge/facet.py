"""Facet's side of the conversation: one HTTP request per tool call, with the add-on's token."""

import base64
import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable
from typing import Any

from facet_merge.programs import Stopped
from facet_merge.sets import Frame, SetSummary
from facet_merge.texts import Text

TIMEOUT_S = 60
TRIES = 5
WINDOW_S = 60  # Facet counts the calls of the last minute
MOST_SOURCES = 500  # that Facet takes in one call
AWAY = "away"


class FacetError(Exception):
    """Facet refused a call, with its ``code`` for that, or cannot be reached."""

    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code

    @property
    def passes(self) -> bool:
        """Whether the same call can work a little later."""
        return self.code in (AWAY, "library_busy", "rate_limited", "outcome_unknown")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the token to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


class Facet:
    def __init__(self, url: str, token: str):
        self.url = url.rstrip("/")
        if urllib.parse.urlsplit(self.url).scheme not in ("http", "https"):
            raise FacetError(f"facet_url must start with http:// or https://, not {self.url}")
        self._headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                         "Accept": "application/json, text/event-stream"}
        # No proxy: the photo library is near, and a proxy would see the token.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
        self._times: deque[float] = deque()
        self._lock = threading.Lock()

    def calls_lately(self) -> int:
        """The calls of the last minute, which is what Facet limits."""
        with self._lock:
            while self._times and self._times[0] <= time.monotonic() - WINDOW_S:
                self._times.popleft()
            return len(self._times)

    def _post(self, tool: str, arguments: dict) -> list[dict]:
        with self._lock:
            self._times.append(time.monotonic())
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
        request = urllib.request.Request(f"{self.url}/mcp", json.dumps(body).encode(), self._headers)
        try:
            with self._opener.open(request, timeout=TIMEOUT_S) as response:
                answer = json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 401:
                raise FacetError(Text("facet.token_refused")) from None
            raise FacetError(Text("facet.http", code=error.code), AWAY if error.code >= 500 else "") from None
        except (OSError, ValueError, http.client.HTTPException) as error:  # the last: an answer that was cut short
            raise FacetError(Text("facet.away", url=self.url, reason=error), AWAY) from error
        if "result" not in answer:
            raise FacetError(answer.get("error", {}).get("message") or Text("facet.refused"))
        return answer["result"]["content"]

    def call(self, tool: str, stop: threading.Event | None = None, **arguments: Any) -> tuple[dict, bytes | None]:
        """The data a tool answers, and its image if it has one. Waits when Facet asks to slow down, until ``stop``."""
        stop = stop or threading.Event()
        for _ in range(TRIES):
            content = self._post(tool, arguments)
            try:
                answer = json.loads(content[-1]["text"])
            except (KeyError, IndexError, ValueError):
                raise FacetError(str(content)[:200]) from None
            if answer.get("ok"):
                image = next((base64.b64decode(part["data"]) for part in content if part.get("type") == "image"), None)
                return answer.get("data") or {}, image
            if answer.get("error") != "rate_limited":
                break
            if stop.wait(min(float(answer.get("retry_after_s") or 5), 60)):
                raise Stopped("Stopped")
        raise FacetError(str(answer.get("message")), str(answer.get("error")))

    def _pages(self, fetch: Callable[[Any], tuple[dict, Any]], start: Any) -> list[dict]:
        """Every row of a paged tool. Reads it again from the start when the library changed in between."""
        for _ in range(3):
            rows: list[dict] = []
            at, total = start, None
            while at is not None:
                page, at = fetch(at)
                if total not in (None, page["total"]):
                    break
                total = page["total"]
                rows += page["rows"]
            else:
                return rows
        raise FacetError(Text("facet.changing"))

    def sets(self, stop: threading.Event | None = None) -> list[SetSummary]:
        def fetch(cursor):
            page, _ = self.call("list_sets", stop, cursor=cursor, limit=200)
            return page, page["next_cursor"]
        found = {row["lead_path"]: SetSummary(row["kind"], row["lead_path"], row["frame_count"],
                                              tuple(row["photos_made"]))
                 for row in self._pages(fetch, "")}
        return list(found.values())

    def frames(self, path: str, stop: threading.Event | None = None) -> list[Frame]:
        """The frames of the set that holds ``path``, in capture order."""
        def fetch(offset):
            page, _ = self.call("get_set", stop, path=path, offset=offset, limit=200)
            after = offset + len(page["rows"])
            return page, after if page["has_more"] and page["rows"] else None
        return [Frame.of(row) for row in self._pages(fetch, 0)]

    def link(self, sources: list[str], name: str, stop: threading.Event | None = None) -> bool:
        """Say that the photo ``name``, which lies beside the first source, was made from ``sources``.

        Facet links them and scans the photo. False when it is busy: the same call later starts the scan.
        """
        first, *others = sources
        for at in range(0, max(1, len(others)), MOST_SOURCES - 1):
            answer, _ = self.call("link_made_from", stop, sources=[first, *others[at:at + MOST_SOURCES - 1]], name=name)
        return not answer["scan"]["busy"]

    def why_not_link(self) -> str:
        """Why Facet does not let this token link photos, "" when it does. It has no photo with this path."""
        try:
            self.call("link_made_from", sources=["/"], name="a.jpg", remove=True)
        except FacetError as error:
            return "" if error.code == "not_found" else str(error)
        return ""

    def thumbnail(self, path: str, size: int = 640, stop: threading.Event | None = None) -> bytes:
        _, image = self.call("get_thumbnail", stop, path=path, size=size)
        if image is None:
            raise FacetError(Text("facet.no_thumbnail"))
        return image
