"""The local page and its API. Only this computer can reach them, and only with the key made at each start."""

import errno
import hmac
import os
import pathlib
import secrets
import socket
import sys
from http import HTTPStatus
from importlib.resources import files
from typing import Annotated, Literal
from urllib.parse import urlsplit

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from facet_merge import __version__
from facet_merge.facet import FacetError
from facet_merge.settings import Format
from facet_merge.texts import COOKIE, LANGUAGES, Text, in_language, language_of, texts_in
from facet_merge.work import Work, explain

PORT = 5070
POST_HEADER = "X-Facet-Merge"  # a page of another site cannot send it
MAX_BODY = 100_000
FROM_FACET = {"path", "lang"}  # what "Open in…" adds to the address of the page
PAGE = files("facet_merge").joinpath("web")  # built from client/
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}
_POLICY = ("default-src 'none'; img-src 'self'; font-src 'self'; connect-src 'self'; script-src 'self'; "
           "style-src 'self' 'nonce-{}'; form-action 'none'; base-uri 'self'; frame-ancestors 'none'")

SetId = Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]


def _language(request: Request) -> str:
    """The language Facet opened the page in comes first: under another host name, its cookie does not get here."""
    return language_of(request.query_params.get("lang", ""), request.cookies.get(COOKIE, ""),
                       request.headers.get("accept-language", ""))


AskedLanguage = Annotated[str, Depends(_language)]


class SetRow(BaseModel):
    id: str
    kind: str
    folder: str
    name: str
    frames: int
    merged: str = Field(description="The merged photo, or nothing")


class Sets(BaseModel):
    sets: list[SetRow]
    format: Format
    save_to: str = Field(description="Where merged photos go; beside the frames when empty")


class Found(BaseModel):
    id: str = Field(description="The set that holds a photo or was merged into it, or nothing")


class JobRow(BaseModel):
    id: str
    name: str
    format: Format
    state: Literal["waiting", "running", "done", "failed", "stopped"]
    step: str
    share: float
    result: str
    error: str
    seconds: int


class State(BaseModel):
    language: str = Field(description="The language of these texts; another one when the user chose it in Facet")
    previews: dict[str, str] = Field(description="Why a preview failed, by set; nothing for a good one")
    making: list[str]
    frames: list[str] = Field(description="The sets that have one frame to show until there is a preview")
    jobs: list[JobRow]


class Language(BaseModel):
    code: str
    name: str = Field(description="In the language itself")


class Texts(BaseModel):
    language: str
    languages: list[Language]
    texts: dict[str, str]


class Chosen(BaseModel):
    ids: list[SetId]


class ChosenToMerge(Chosen):
    format: Format


def _add_api(app: FastAPI, work: Work) -> None:
    @app.get("/api/sets")
    def list_sets() -> Sets:
        settings = work.settings
        return Sets(sets=[SetRow(**row) for row in work.rows()], format=settings.format, save_to=settings.save_to)

    @app.get("/api/set")
    def find_set(path: Annotated[str, Query(min_length=1, max_length=4096)]) -> Found:
        return Found(id=work.set_with(path))

    @app.get("/api/state")
    def read_state(language: AskedLanguage) -> State:
        return State(**work.state(language))

    @app.get("/api/i18n")
    def read_texts(language: AskedLanguage) -> Texts:
        return Texts(language=language, languages=[Language(code=code, name=name) for code, name in LANGUAGES.items()],
                     texts=dict(texts_in(language)))

    @app.post("/api/refresh", status_code=HTTPStatus.NO_CONTENT)
    def refresh() -> None:
        work.refresh()

    @app.post("/api/pictures", status_code=HTTPStatus.NO_CONTENT)
    def want_pictures(chosen: Chosen) -> None:
        work.want_pictures(chosen.ids)

    @app.post("/api/merge", status_code=HTTPStatus.NO_CONTENT)
    def merge(chosen: ChosenToMerge) -> None:
        for one in chosen.ids:
            work.add_merge(one, chosen.format)

    @app.post("/api/stop", status_code=HTTPStatus.NO_CONTENT)
    def stop(chosen: Chosen) -> None:
        for one in chosen.ids:
            work.stop_merge(one)

    @app.post("/api/forget", status_code=HTTPStatus.NO_CONTENT)
    def forget(chosen: Chosen) -> None:
        for one in chosen.ids:
            work.forget_merge(one)

    @app.get("/pictures/{what}/{set_id}.jpg", response_class=FileResponse)
    def picture(what: Literal["frame", "preview", "result", "large"], set_id: Annotated[str, Path()]) -> FileResponse:
        path = work.picture_file(what, set_id)
        if path is None or not path.is_file():
            raise HTTPException(HTTPStatus.NOT_FOUND)
        return FileResponse(path, media_type="image/jpeg")


def create_app(work: Work, key: str, host: str, port: int, codes: set[str]) -> FastAPI:
    """The page and its API. Each of the ``codes`` opens the page once, and ``key`` always does.

    ``host`` is the name the user opens the page under: ``localhost`` or ``127.0.0.1``.
    """
    app = FastAPI(title="facet-merge", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    cookie = f"facet_merge_key_{port}"  # a browser sends cookies to every port

    def refuse(request: Request) -> Response | None:
        """The answer to a request that may not go on."""
        if request.headers.get("host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            # A site that points its own name to this computer asks under that name.
            return PlainTextResponse(in_language(Text("page.other_computer"), _language(request)),
                                     HTTPStatus.FORBIDDEN)
        asked = request.query_params
        if request.url.path == "/" and (_same(asked.get("key", ""), key)
                                        or _spend(asked.get("code", ""), codes, request, port)):
            answer = RedirectResponse("/", HTTPStatus.SEE_OTHER)
            # Not "strict": then a link from a Facet on another computer would come without the key.
            answer.set_cookie(cookie, key, httponly=True, samesite="lax")
            return answer
        if not _same(request.cookies.get(cookie, ""), key):
            if (request.url.path == "/" and request.headers["host"] != f"{host}:{port}"
                    and asked.keys() <= FROM_FACET):
                # Facet knows one address of this page, and the browser may have the key under the other name.
                return RedirectResponse(f"http://{host}:{port}/?{request.url.query}", HTTPStatus.SEE_OTHER)
            return PlainTextResponse(in_language(Text("page.no_key"), _language(request)), HTTPStatus.FORBIDDEN)
        if request.method not in ("GET", "HEAD"):
            if request.headers.get(POST_HEADER) != "1":
                return PlainTextResponse("This is not a request of the facet-merge page.", HTTPStatus.FORBIDDEN)
            if int(request.headers.get("content-length", MAX_BODY + 1)) > MAX_BODY:
                return PlainTextResponse("The request is too long.", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        return None

    @app.middleware("http")
    async def guard(request: Request, go_on) -> Response:
        request.state.nonce = secrets.token_urlsafe(16)
        answer = refuse(request) or await go_on(request)
        answer.headers.update(_HEADERS)
        answer.headers["Content-Security-Policy"] = _POLICY.format(request.state.nonce)
        return answer

    @app.exception_handler(FacetError)
    async def answer_problem(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": in_language(explain(error), _language(request))}, HTTPStatus.BAD_GATEWAY)

    _add_api(app, work)

    @app.get("/", include_in_schema=False)
    def page(request: Request) -> HTMLResponse:
        text = PAGE.joinpath("index.html").read_text(encoding="utf-8")
        # Angular adds the styles of its components while it runs, and gives them this word.
        return HTMLResponse(text.replace("<app-root", f'<app-root ngCspNonce="{request.state.nonce}"', 1))

    app.mount("/", StaticFiles(directory=str(PAGE), check_dir=False))
    return app


def _same(given: str, key: str) -> bool:
    return hmac.compare_digest(given.encode(), key.encode())


def _asked_by_this_account(request: Request, port: int) -> bool:
    """Whether a program of this account made the request. Only Linux can tell, and only there is it needed: every
    account can read how a browser was started, and be faster than the browser."""
    if sys.platform != "linux":
        return True
    ours, theirs = f":{port:04X}", f":{request.client.port if request.client else 0:04X}"
    rows = [row.split() for table in ("tcp", "tcp6") if (path := pathlib.Path("/proc/net", table)).is_file()
            for row in path.read_text(encoding="ascii").splitlines()]
    accounts = {row[7] for row in rows if row[1].endswith(theirs) and row[2].endswith(ours)}
    return accounts == {str(os.getuid())}


def _spend(code: str, codes: set[str], request: Request, port: int) -> bool:
    if code not in codes or not _asked_by_this_account(request, port):
        return False
    codes.remove(code)
    return True


def _listen(port: int) -> list[socket.socket]:
    """The port on both addresses of ``localhost``: a browser may try ``::1`` first, and would give the key to another
    account that listens there."""
    first = socket.create_server(("127.0.0.1", port))
    try:
        return [first, socket.create_server(("::1", first.getsockname()[1]), family=socket.AF_INET6)]
    except OSError as error:
        if error.errno in (errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT):  # no IPv6 here, so nobody listens there
            return [first]
        first.close()
        raise


class Server:
    def __init__(self, work: Work, port: int = PORT):
        self.key = secrets.token_urlsafe(32)
        self._codes: set[str] = set()
        self._sockets = _listen(port)
        self.port = self._sockets[0].getsockname()[1]
        # Under the host name of Facet, the browser also tells this page which language was chosen there.
        self._host = "localhost" if urlsplit(work.settings.facet_url).hostname == "localhost" else "127.0.0.1"
        # No access log: the first address holds the key.
        self._server = uvicorn.Server(uvicorn.Config(create_app(work, self.key, self._host, self.port, self._codes),
                                                     access_log=False, log_level="warning", ws="none", lifespan="off",
                                                     server_header=False, proxy_headers=False,
                                                     timeout_graceful_shutdown=5))

    @property
    def address(self) -> str:
        """The page's address with its key, for the terminal."""
        return f"http://{self._host}:{self.port}/?key={self.key}"

    def address_for_browser(self) -> str:
        """An address that opens the page once. Every account of a computer can read how a browser was started."""
        code = secrets.token_urlsafe(32)
        self._codes.add(code)
        return f"http://{self._host}:{self.port}/?code={code}"

    def run(self) -> None:
        """Answer until Ctrl+C or ``stop``."""
        try:
            self._server.run(sockets=self._sockets)
        finally:
            for one in self._sockets:
                one.close()

    def stop(self) -> None:
        self._server.should_exit = True
