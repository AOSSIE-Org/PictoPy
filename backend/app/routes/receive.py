from functools import partial
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel
from starlette.datastructures import State

from app.config.settings import RECEIVE_FOLDER_PATH
from app.database.folders import db_get_folder_id_from_path
from app.logging.setup_logging import get_logger
from app.receive.registry import (
    ReceiveSession,
    ReceiveState,
    receive_registry_answer,
    receive_registry_current,
    receive_registry_end,
)
from app.receive.uploads import FailReason, FileState
from app.routes.dependencies import get_state
from app.routes.folders import add_folder, sync_folder
from app.schemas.folders import AddFolderRequest, SyncFolderRequest
from app.schemas.receive import ErrorResponse, ReceiveErrorResponseEnvelope
from app.utils.receive import receive_util_create, receive_util_describe

logger = get_logger(__name__)


class ReceiveUrl(BaseModel):
    """One address for the QR code. The link's secret is in its fragment."""

    interface: str
    ip: str
    url: str


class ReceiveFileData(BaseModel):
    name: str
    size: int
    received: int
    state: FileState
    # Only for a file that failed.
    reason: Optional[FailReason] = None


class ReceiveSessionData(BaseModel):
    id: str
    state: ReceiveState
    # The phone went quiet during a transfer. It can still come back.
    is_paused: bool
    # Only while waiting for a phone; afterwards neither lets anyone in.
    code: Optional[str] = None
    # One entry per candidate interface: which of them a phone can actually
    # reach depends on the network, so the caller picks.
    urls: List[ReceiveUrl]
    device_name: Optional[str] = None
    file_count: Optional[int] = None
    total_bytes: Optional[int] = None
    # The average of the last few seconds, 0 when nothing arrives.
    bits_per_second: int
    files: List[ReceiveFileData]
    # Every session with a file that is still being saved, also an earlier one.
    saving_sessions: List[str]


class ReceiveSessionResponse(BaseModel):
    success: bool
    message: str
    data: ReceiveSessionData


# Where PictoPy's window comes from: on macOS and Linux, on Windows, and during
# development. The last one is this API's own documentation.
_OWN_ORIGINS = frozenset(
    {
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
        "http://localhost:1420",
        "http://localhost:52123",
    }
)
_OWN_HOSTS = frozenset({"localhost", "127.0.0.1"})

_SERVER_ERROR = {500: {"model": ReceiveErrorResponseEnvelope}}
_FORBIDDEN = {403: {"model": ReceiveErrorResponseEnvelope}}
_NOT_FOUND = {404: {"model": ReceiveErrorResponseEnvelope}}
_CONFLICT = {409: {"model": ReceiveErrorResponseEnvelope}}


def _error(status_code: int, error: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=ErrorResponse(success=False, error=error, message=message).model_dump(),
    )


def _only_for_pictopy(request: Request) -> None:
    """
    Keep out websites, which the browser on this computer lets ask localhost.

    They could otherwise read the secret in the QR code, or accept files. The
    name matters too, because a website can point its own one at this computer.
    """
    origin = request.headers.get("Origin")
    if (
        origin is not None and origin not in _OWN_ORIGINS
    ) or request.url.hostname not in _OWN_HOSTS:
        raise _error(
            status.HTTP_403_FORBIDDEN, "Forbidden", "Only PictoPy can do this."
        )


router = APIRouter(dependencies=[Depends(_only_for_pictopy)], responses=_FORBIDDEN)


def _respond(session: Optional[ReceiveSession], message: str) -> ReceiveSessionResponse:
    if session is None:
        raise _error(
            status.HTTP_404_NOT_FOUND,
            "Session Not Found",
            "No receive session exists with the provided ID.",
        )
    return ReceiveSessionResponse(
        success=True,
        message=message,
        data=ReceiveSessionData(**receive_util_describe(session)),
    )


def _refresh_library(app_state: State) -> None:
    """
    Index the PictoShare folder, exactly like adding or syncing any other one.

    Never raises. The files are safe on the disk either way, and the next
    session tries again.
    """
    path = RECEIVE_FOLDER_PATH
    try:
        folder_id = db_get_folder_id_from_path(path)
        if folder_id is None:
            add_folder(AddFolderRequest(folder_path=path), app_state)
        else:
            sync_folder(
                SyncFolderRequest(folder_path=path, folder_id=folder_id), app_state
            )
    except Exception as e:
        logger.error(f"Could not add received files to the library yet: {e}")


# POST /receive/sessions - Open the door to one phone
@router.post(
    "/sessions",
    response_model=ReceiveSessionResponse,
    responses={**_CONFLICT, **_SERVER_ERROR},
)
async def create_session(
    app_state: State = Depends(get_state),
) -> ReceiveSessionResponse:
    """
    Start a session with a new link and code.

    Refused while a phone is connected, so opening the dialog twice cannot cut
    off a transfer.
    """
    try:
        session = await receive_util_create(partial(_refresh_library, app_state))
    except OSError as e:
        logger.error(f"Could not start receiving: {e}")
        raise _error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Internal Server Error",
            f"Could not start receiving: {e}",
        ) from e
    if session is None:
        raise _error(
            status.HTTP_409_CONFLICT,
            "Phone Already Connected",
            "Stop the current session before starting another.",
        )
    return _respond(session, "Ready for a phone to connect")


# GET /receive/sessions/current - The latest session, including how it ended
@router.get(
    "/sessions/current",
    response_model=ReceiveSessionResponse,
    responses={**_NOT_FOUND, **_SERVER_ERROR},
)
def get_current_session() -> ReceiveSessionResponse:
    return _respond(receive_registry_current(), "Current receive session")


def _answer(session_id: str, accept: bool) -> Optional[ReceiveSession]:
    session = receive_registry_answer(session_id, accept)
    wanted = ReceiveState.RECEIVING if accept else ReceiveState.DECLINED
    if session is not None and session.state is not wanted:
        raise _error(
            status.HTTP_409_CONFLICT,
            "Nothing To Answer",
            "The phone is not waiting for an answer.",
        )
    return session


# POST /receive/sessions/{session_id}/accept - Let the phone send its files
@router.post(
    "/sessions/{session_id}/accept",
    response_model=ReceiveSessionResponse,
    responses={**_NOT_FOUND, **_CONFLICT, **_SERVER_ERROR},
)
def accept_session(session_id: str = Path(...)) -> ReceiveSessionResponse:
    return _respond(_answer(session_id, accept=True), "Accepted")


# POST /receive/sessions/{session_id}/decline - Turn the phone away
@router.post(
    "/sessions/{session_id}/decline",
    response_model=ReceiveSessionResponse,
    responses={**_NOT_FOUND, **_CONFLICT, **_SERVER_ERROR},
)
def decline_session(session_id: str = Path(...)) -> ReceiveSessionResponse:
    return _respond(_answer(session_id, accept=False), "Declined")


# DELETE /receive/sessions/{session_id} - Stop receiving
@router.delete(
    "/sessions/{session_id}",
    response_model=ReceiveSessionResponse,
    responses={**_NOT_FOUND, **_SERVER_ERROR},
)
def stop_session(session_id: str = Path(...)) -> ReceiveSessionResponse:
    return _respond(receive_registry_end(session_id, ReceiveState.STOPPED), "Stopped")
