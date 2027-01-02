"""
Orchestration for receiving photos from a phone.

Keeps the two pieces of state a session touches in step: the in-memory registry
and the listener.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Callable, List, Optional, Set, TypedDict

from app.receive.cleanup import receive_cleanup_claim, receive_cleanup_leftovers
from app.receive.library import receive_library_forget
from app.receive.registry import (
    ReceiveSession,
    ReceiveState,
    receive_registry_create,
    receive_registry_current,
    receive_registry_end,
    receive_registry_forget,
    receive_registry_touch,
)
from app.receive.server import (
    receive_server_port,
    receive_server_revive,
    receive_server_start,
    receive_server_stop,
)
from app.receive.speed import receive_speed_bits_per_second, receive_speed_reset
from app.receive.storage import receive_storage_check_folder
from app.receive.uploads import (
    FailReason,
    FileState,
    receive_uploads_are_busy,
    receive_uploads_close,
    receive_uploads_forget_others,
    receive_uploads_list,
    receive_uploads_saving_sessions,
)
from app.utils.network import network_util_list_candidates

_CHECK_SECONDS = 1.0

# How long the listener outlives its session, so the phone can still ask how it
# ended. Longer than the phone waits for a lost answer before it asks again.
_GOODBYE_SECONDS = 30.0

_QUIT_SECONDS = 5.0


class ReceiveUrlRecord(TypedDict):
    """One reachable address for a session, as the desktop UI receives it."""

    interface: str
    ip: str
    url: str


class ReceiveFileRecord(TypedDict):
    """One file's progress, as the desktop UI receives it."""

    name: str
    size: int
    received: int
    state: FileState
    reason: Optional[FailReason]


class ReceiveDescription(TypedDict):
    """Everything the desktop UI needs to present one session."""

    id: str
    state: ReceiveState
    is_paused: bool
    code: Optional[str]
    urls: List[ReceiveUrlRecord]
    device_name: Optional[str]
    file_count: Optional[int]
    total_bytes: Optional[int]
    bits_per_second: int
    files: List[ReceiveFileRecord]
    saving_sessions: List[str]


# Starting a session and closing after one must not interleave: the close could
# otherwise take down the listener a new session has just been given.
_orchestration_lock = asyncio.Lock()

# Strong references: the loop only keeps weak ones, so an unreferenced task
# could be collected before it finishes.
_supervisors: Set["asyncio.Task[None]"] = set()


async def _clean_up(session_id: str) -> None:
    # A file that was already being saved is allowed to finish.
    while receive_uploads_are_busy(session_id):
        await asyncio.sleep(_CHECK_SECONDS)
    await asyncio.to_thread(receive_uploads_close, session_id)


async def _supervise(session_id: str, refresh_library: Callable[[], None]) -> None:
    """Clean up and close the listener once a session is over, however it ended."""
    # Also finds photos that were saved right before PictoPy last stopped.
    await asyncio.to_thread(refresh_library)
    while (
        (session := receive_registry_current()) is not None
        and session.id == session_id
        and session.is_live
    ):
        await receive_server_revive()
        if receive_server_port() is None:
            receive_registry_end(session_id, ReceiveState.STOPPED)
        elif receive_uploads_are_busy(session_id):
            # Checking and copying a large video can take a while, and the
            # phone has nothing to send meanwhile.
            receive_registry_touch(session_id)
        await asyncio.sleep(_CHECK_SECONDS)

    await _clean_up(session_id)
    if any(f.state is FileState.SAVED for f in receive_uploads_list(session_id)):
        # In case the watcher missed some, or the folder was deleted meanwhile.
        await asyncio.to_thread(refresh_library)

    await asyncio.sleep(_GOODBYE_SECONDS)
    async with _orchestration_lock:
        current = receive_registry_current()
        if current is not None and current.id == session_id:
            await receive_server_stop()
            receive_registry_forget()
            receive_library_forget()


async def receive_util_create(
    refresh_library: Callable[[], None],
) -> Optional[ReceiveSession]:
    """
    Start a session, or None while a phone is already connected.

    Runs refresh_library when received files may be missing from the library.
    """
    async with _orchestration_lock:
        session = receive_registry_create()
        if session is None:
            return None
        try:
            # Clean first, then start. The QR code is only shown after this.
            await asyncio.to_thread(receive_cleanup_leftovers)
            await asyncio.to_thread(receive_cleanup_claim, session.id)
            await asyncio.to_thread(receive_storage_check_folder, session.id)
            # A fresh listener, so nothing stays connected from the one before.
            await receive_server_stop()
            await receive_server_start()
        except OSError:
            receive_registry_end(session.id, ReceiveState.STOPPED)
            # The one that this session replaced may still have its listener.
            await receive_server_stop()
            await _clean_up(session.id)
            raise
        receive_uploads_forget_others(session.id)
        receive_speed_reset()

        supervisor = asyncio.create_task(_supervise(session.id, refresh_library))
        _supervisors.add(supervisor)
        supervisor.add_done_callback(_supervisors.discard)
        return session


async def receive_util_close() -> None:
    """Hang up before PictoPy quits, and leave nothing unfinished behind."""
    # Quitting would have to wait for the indexing they start.
    for supervisor in _supervisors:
        supervisor.cancel()
    session = receive_registry_current()
    if session is not None:
        receive_registry_end(session.id, ReceiveState.STOPPED)
    await receive_server_stop()
    if session is None:
        return
    # A large video may still be on its way to another drive. Quitting does not
    # wait for that: the next start deletes whatever remains.
    with contextlib.suppress(asyncio.TimeoutError):
        await asyncio.wait_for(_clean_up(session.id), _QUIT_SECONDS)


def receive_util_describe(session: ReceiveSession) -> ReceiveDescription:
    """Describe a session for the desktop UI."""
    port = receive_server_port()
    is_waiting = session.state is ReceiveState.WAITING_FOR_PHONE
    return {
        "id": session.id,
        "state": session.state,
        "is_paused": session.is_paused,
        "code": session.code if is_waiting else None,
        "urls": (
            [
                {
                    "interface": candidate.interface,
                    "ip": candidate.ip,
                    # In the fragment, which browsers never send to a server.
                    "url": f"http://{candidate.ip}:{port}/r/#{session.token}",
                }
                for candidate in network_util_list_candidates()
            ]
            if is_waiting and port is not None
            else []
        ),
        "device_name": session.device_name,
        "file_count": session.file_count,
        "total_bytes": session.total_bytes,
        "bits_per_second": receive_speed_bits_per_second(),
        "files": [
            {
                "name": file.name,
                "size": file.size,
                "received": file.received,
                "state": file.state,
                "reason": file.reason,
            }
            for file in receive_uploads_list(session.id)
        ],
        "saving_sessions": receive_uploads_saving_sessions(),
    }
