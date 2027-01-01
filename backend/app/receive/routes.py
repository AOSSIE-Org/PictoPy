"""
The only receive routes reachable from the network.

Everything except the page itself needs a ticket, which only a phone with the
secret from the QR code can make. It also says which phone that is, and
everything after pairing is only for the one that paired.
"""

from __future__ import annotations

import asyncio
import os
import secrets
from typing import Annotated, List, Optional, Type, TypeVar, Union

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, ValidationError
from starlette.requests import ClientDisconnect

from app.config.settings import RECEIVE_BLOCK_BYTES, RECEIVE_MAX_FILE_BYTES
from app.receive.registry import (
    ReceiveCaller,
    ReceiveSession,
    ReceiveState,
    receive_registry_end,
    receive_registry_for_phone,
    receive_registry_identify,
    receive_registry_leave,
    receive_registry_pair,
    receive_registry_request,
)
from app.receive.seal import RECEIVE_SEAL_BYTES, receive_seal_open
from app.receive.speed import receive_speed_count
from app.receive.uploads import (
    FailReason,
    FileState,
    ReceiveFile,
    WantedFile,
    receive_uploads_are_busy,
    receive_uploads_commit,
    receive_uploads_find,
    receive_uploads_list,
    receive_uploads_prepare,
    receive_uploads_write,
)

router = APIRouter()

_FOLDER = os.path.dirname(__file__)

templates = Jinja2Templates(directory=os.path.join(_FOLDER, "templates"))

# What the page loads. The types are given, because Windows may not know them.
_STATIC = {
    "logo.png": "image/png",
    "noble.js": "text/javascript",
    "worker.js": "text/javascript",
}

# The next session has the same address, and maybe a newer page.
_NOT_KEPT = {"Cache-Control": "no-store"}

# Limits on how much one request can make this computer hold in memory. The
# list allows about 1,000 files at a time, and the phone can send several.
_MAX_BODY_BYTES = 4096
_MAX_LIST_BYTES = 512 * 1024

# A phone that lost its connection stays silent, and would otherwise keep its
# place in the queue until the system notices, which can take hours.
_SILENCE_SECONDS = 15.0

_MAX_NAME_LENGTH = 40
_MAX_FILES = 10_000

# The largest whole number JavaScript can hold exactly.
_MAX_SAFE_INTEGER = 2**53 - 1

# The end of the year 2100, in milliseconds.
_MAX_MODIFIED_MS = 4_133_980_799_999

# Pages from other sites cannot send this header.
Ticket = Annotated[str, Header(alias="X-Receive-Ticket")]


class HelloRequest(BaseModel):
    code: str = Field(pattern=r"^[0-9]{4}$")
    device_name: str


class SendRequest(BaseModel):
    file_count: int = Field(gt=0, le=_MAX_FILES)
    total_bytes: int = Field(ge=0, le=_MAX_SAFE_INTEGER)


class FileToSend(BaseModel):
    name: str
    size: int = Field(ge=0, le=_MAX_SAFE_INTEGER)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    modified_ms: Optional[int] = None

    @property
    def modified_at(self) -> Optional[float]:
        """In seconds, or None if the phone gave a date that makes no sense."""
        if self.modified_ms is None or not 0 <= self.modified_ms <= _MAX_MODIFIED_MS:
            return None
        return self.modified_ms / 1000


class PrepareRequest(BaseModel):
    files: List[FileToSend]


class PhoneStatus(BaseModel):
    state: ReceiveState
    saved: int
    duplicates: int
    failed: int


class WrongCode(BaseModel):
    tries_left: int


class FileStatus(BaseModel):
    id: str
    state: FileState
    # How much is safely here, which is where the phone continues from.
    received: int
    reason: Optional[FailReason] = None


class PrepareResponse(BaseModel):
    files: List[FileStatus]


_Body = TypeVar("_Body", bound=BaseModel)


def _not_found() -> HTTPException:
    """
    One answer for every refusal.

    A wrong link, an old one and one that another phone is using must look the
    same, or the difference would help someone guess.
    """
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND)


def _caller(request: Request, ticket: Ticket = "") -> ReceiveCaller:
    """Who is asking, once their ticket proves that they have the QR code."""
    address = request.url.path
    if request.url.query:
        address += f"?{request.url.query}"
    caller = receive_registry_identify(ticket, f"{request.method} {address}")
    if caller is None:
        raise _not_found()
    return caller


Caller = Annotated[ReceiveCaller, Depends(_caller)]


async def _read_bytes(
    request: Request, caller: ReceiveCaller, limit: int, is_piece: bool = False
) -> bytes:
    """
    Read and open a body, once it is clear who is sending it.

    A piece of a file can take minutes on slow Wi-Fi, so every part of it is a
    sign of life.
    """
    body = bytearray()
    parts = request.stream()
    while True:
        try:
            part = await asyncio.wait_for(anext(parts), _SILENCE_SECONDS)
        except StopAsyncIteration:
            break
        except (asyncio.TimeoutError, asyncio.CancelledError, ClientDisconnect) as e:
            # Cancelled is what uvicorn does to it when the listener closes.
            raise HTTPException(status_code=status.HTTP_408_REQUEST_TIMEOUT) from e
        if is_piece:
            session = receive_registry_for_phone(caller)
            if session is None or session.state is not ReceiveState.RECEIVING:
                # It is over. The phone hears why when it tries again.
                raise HTTPException(status_code=status.HTTP_408_REQUEST_TIMEOUT)
            receive_speed_count(len(part))
        body += part
        if len(body) > limit + RECEIVE_SEAL_BYTES:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)

    ticket = request.headers["X-Receive-Ticket"]
    content = await run_in_threadpool(
        receive_seal_open, caller.token, bytes(body), ticket
    )
    if content is None:
        # Altered on the way, so the phone should send it again.
        raise HTTPException(status_code=status.HTTP_408_REQUEST_TIMEOUT)
    return content


async def _read(
    request: Request,
    caller: ReceiveCaller,
    model: Type[_Body],
    limit: int = _MAX_BODY_BYTES,
) -> _Body:
    try:
        return model.model_validate_json(await _read_bytes(request, caller, limit))
    except ValidationError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY) from e


def _clean_name(name: str) -> str:
    """Drop invisible characters, which could disguise what the desktop shows."""
    printable = "".join(c if c.isprintable() else " " for c in name)
    return " ".join(printable.split())[:_MAX_NAME_LENGTH] or "Phone"


def _phone(caller: Caller) -> ReceiveSession:
    """The session of the phone that is asking, whether or not it has ended."""
    session = receive_registry_for_phone(caller)
    if session is None:
        raise _not_found()
    return session


Phone = Annotated[ReceiveSession, Depends(_phone)]


def _receiving(session: Phone) -> ReceiveSession:
    """The session, if the desktop accepted it and it is still going on."""
    if session.state is not ReceiveState.RECEIVING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=session.state.value
        )
    return session


Receiving = Annotated[ReceiveSession, Depends(_receiving)]


def _status(session: Optional[ReceiveSession]) -> PhoneStatus:
    if session is None:
        raise _not_found()
    states = [file.state for file in receive_uploads_list(session.id)]
    # Once it is over, the cleaning is about to fail what never arrived.
    never_arrived = 0 if session.is_live else states.count(FileState.UPLOADING)
    return PhoneStatus(
        state=session.state,
        saved=states.count(FileState.SAVED),
        duplicates=states.count(FileState.DUPLICATE),
        failed=states.count(FileState.FAILED) + never_arrived,
    )


def _file_status(file: Optional[ReceiveFile]) -> FileStatus:
    if file is None:
        raise _not_found()
    return FileStatus(
        id=file.id, state=file.state, received=file.received, reason=file.reason
    )


@router.get("/r/", response_class=HTMLResponse)
def view_receive_page(request: Request) -> HTMLResponse:
    nonce = secrets.token_urlsafe(16)
    return templates.TemplateResponse(
        request,
        "upload.html",
        {
            "nonce": nonce,
            "block_bytes": RECEIVE_BLOCK_BYTES,
            "max_file_bytes": RECEIVE_MAX_FILE_BYTES,
            "max_files": _MAX_FILES,
        },
        headers={
            # Runs nothing but its own script, and talks to nothing but this
            # computer, even if something found its way into the page.
            "Content-Security-Policy": (
                f"default-src 'none'; script-src 'nonce-{nonce}'; "
                f"style-src 'nonce-{nonce}'; connect-src 'self'; "
                "img-src 'self'; worker-src 'self'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            ),
            **_NOT_KEPT,
        },
    )


@router.get("/r/static/{name}", response_class=FileResponse)
def get_static_file(name: str) -> FileResponse:
    if name not in _STATIC:
        raise _not_found()
    return FileResponse(
        os.path.join(_FOLDER, "static", name),
        media_type=_STATIC[name],
        headers={
            # The worker has rules of its own, and only ever loads noble.js.
            "Content-Security-Policy": "default-src 'none'; script-src 'self'",
            **_NOT_KEPT,
        },
    )


@router.post("/r/hello", response_model=PhoneStatus)
async def pair_phone(
    request: Request, caller: Caller
) -> Union[PhoneStatus, JSONResponse]:
    hello = await _read(request, caller, HelloRequest)
    session = receive_registry_pair(
        caller.token, hello.code, caller.device_key, _clean_name(hello.device_name)
    )
    if session is None:
        raise _not_found()
    if session.device_key is None:
        return JSONResponse(
            WrongCode(tries_left=session.tries_left).model_dump(),
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return _status(session)


@router.post("/r/request", response_model=PhoneStatus)
async def request_to_send(
    request: Request, session: Phone, caller: Caller
) -> PhoneStatus:
    wanted = await _read(request, caller, SendRequest)
    return _status(
        receive_registry_request(
            caller.token, caller.device_key, wanted.file_count, wanted.total_bytes
        )
    )


@router.get("/r/status", response_model=PhoneStatus)
def get_status(session: Phone) -> PhoneStatus:
    return _status(session)


@router.post("/r/prepare", response_model=PrepareResponse)
async def prepare_files(
    request: Request, session: Receiving, caller: Caller
) -> PrepareResponse:
    wanted = await _read(request, caller, PrepareRequest, _MAX_LIST_BYTES)
    files = await run_in_threadpool(
        receive_uploads_prepare,
        session,
        [
            WantedFile(
                name=file.name,
                size=file.size,
                fingerprint=file.fingerprint,
                modified_at=file.modified_at,
            )
            for file in wanted.files
        ],
    )
    if len(files) < len(wanted.files):
        # It is over. The phone hears why when it tries again.
        raise HTTPException(status_code=status.HTTP_408_REQUEST_TIMEOUT)
    return PrepareResponse(files=[_file_status(file) for file in files])


@router.put("/r/files/{file_id}", response_model=FileStatus)
async def add_chunk(
    request: Request,
    session: Receiving,
    caller: Caller,
    file_id: str,
    offset: Annotated[int, Query(ge=0)],
) -> FileStatus:
    """
    Add the next piece of a file.

    Taken only once it has arrived in full, so a connection that drops halfway
    leaves nothing behind that a retry could collide with.
    """
    if caller.is_repeat:
        # Reading it would take the place of a new one. From this answer, the
        # phone knows where to go on, should the first one have been lost.
        return _file_status(receive_uploads_find(session.id, file_id))
    async with request.app.state.chunk_slots:
        data = await _read_bytes(request, caller, RECEIVE_BLOCK_BYTES, is_piece=True)
        return _file_status(
            await run_in_threadpool(
                receive_uploads_write, session.id, file_id, offset, data
            )
        )


@router.post("/r/files/{file_id}/commit", response_model=FileStatus)
def commit_file(session: Receiving, file_id: str) -> FileStatus:
    """The phone may only show a file as sent once this says it is saved."""
    return _file_status(receive_uploads_commit(session.id, file_id))


@router.post("/r/done", response_model=PhoneStatus)
def finish_sending(session: Phone, caller: Caller) -> PhoneStatus:
    """
    End the session with the same summary on both screens.

    Still "receiving" while a file is being saved or another page of the phone
    is sending, so this one asks again.
    """
    if (
        caller.is_repeat
        or not receive_registry_leave(caller.page)
        or receive_uploads_are_busy(session.id)
        or session.state is not ReceiveState.RECEIVING
    ):
        return _status(session)
    return _status(receive_registry_end(session.id, ReceiveState.COMPLETED))


@router.post("/r/cancel", response_model=PhoneStatus)
def cancel_sending(session: Phone) -> PhoneStatus:
    return _status(receive_registry_end(session.id, ReceiveState.CANCELLED))
