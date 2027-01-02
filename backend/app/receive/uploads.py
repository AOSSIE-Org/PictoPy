"""
The files of a session: what was promised, what has arrived and what is safe.

Held in memory like the session itself. Whatever happens, the phone is told how
much of a file is here and carries on from that point, so a dropped connection,
a repeated request and a damaged file all recover the same way.
"""

from __future__ import annotations

import errno
import secrets
import threading
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional

from PIL.Image import DecompressionBombError

from app.config.settings import RECEIVE_MAX_FILE_BYTES
from app.logging.setup_logging import get_logger
from app.receive.cleanup import receive_cleanup_release
from app.receive.library import (
    receive_library_has,
    receive_library_removed_paths,
)
from app.receive.registry import (
    ReceiveSession,
    ReceiveState,
    receive_registry_end,
    receive_registry_is_receiving,
)
from app.receive.storage import (
    receive_storage_clean_name,
    receive_storage_free_bytes,
    receive_storage_is_media,
    receive_storage_is_supported,
    receive_storage_matches,
    receive_storage_needed_bytes,
    receive_storage_part,
    receive_storage_save,
    receive_storage_write,
)

logger = get_logger(__name__)

# The first try and two more, then the file is given up and the rest continue.
_MAX_TRIES = 3

# How long to wait each time before looking again if a file does not seem to fit.
_LOOK_AGAIN_SECONDS = (0.1, 0.2, 0.4, 0.8)

_DISK_FULL = frozenset([errno.ENOSPC, errno.EDQUOT])


class FileState(str, Enum):
    UPLOADING = "uploading"
    SAVING = "saving"
    SAVED = "saved"
    # Already on this computer, so it is never sent.
    DUPLICATE = "duplicate"
    FAILED = "failed"


class FailReason(str, Enum):
    UNSUPPORTED = "unsupported"
    EMPTY = "empty"
    TOO_LARGE = "too_large"
    NOT_ACCEPTED = "not_accepted"
    NO_SPACE = "no_space"
    NOT_MEDIA = "not_media"
    TOO_MANY_PIXELS = "too_many_pixels"
    DAMAGED = "damaged"
    CANNOT_SAVE = "cannot_save"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class WantedFile:
    """A file as the phone describes it before sending anything."""

    name: str
    size: int
    fingerprint: str
    # Seconds since 1970, or None if the phone does not know.
    modified_at: Optional[float] = None


@dataclass(frozen=True)
class ReceiveFile:
    id: str
    session_id: str
    name: str
    size: int
    fingerprint: str
    modified_at: Optional[float]
    state: FileState = FileState.UPLOADING
    received: int = 0
    failed_tries: int = 0
    reason: Optional[FailReason] = None
    # A piece is being written, so nothing else may touch the file.
    is_writing: bool = False

    @property
    def is_busy(self) -> bool:
        return self.is_writing or self.state is FileState.SAVING

    @property
    def is_done(self) -> bool:
        return self.state not in (FileState.UPLOADING, FileState.SAVING)

    @property
    def part(self) -> Path:
        return receive_storage_part(self.session_id, self.id, self.name)


_files: Dict[str, ReceiveFile] = {}
# Uvicorn runs sync route handlers in a threadpool. Taken before the registry's
# lock and never after it. Disk work happens outside, between claiming a file
# and handing it back.
_lock = threading.Lock()
# Waiting for it lets go of the lock.
_look_again = threading.Condition(_lock)


def _of(session_id: str) -> List[ReceiveFile]:
    return [file for file in _files.values() if file.session_id == session_id]


def _find(session_id: str, file_id: str) -> Optional[ReceiveFile]:
    file = _files.get(file_id)
    return file if file is not None and file.session_id == session_id else None


def _store(file: ReceiveFile) -> ReceiveFile:
    with _lock:
        _files[file.id] = file
    return file


@dataclass
class _Allowance:
    """What a session may still add to its list."""

    files: int
    bytes: int
    # None when the folders cannot be used at all.
    disk: Optional[int]


def _needed_bytes(file: ReceiveFile) -> int:
    """How much more room PictoShare needs for a file."""
    if file.state is FileState.SAVING:
        return receive_storage_needed_bytes(file.part, file.size)
    return 0 if file.is_done else file.size


def _allowance(session: ReceiveSession) -> _Allowance:
    """The caller holds the lock."""
    files = _of(session.id)
    promised = [file for file in files if file.state is not FileState.FAILED]
    disk: Optional[int] = None
    try:
        # Including a file that an earlier session is still saving.
        needed = {file.id: _needed_bytes(file) for file in _files.values()}
        disk = receive_storage_free_bytes(
            to_arrive=sum(file.size - file.received for file in promised),
            to_save=sum(needed.values()),
        )
        # A copy that failed meanwhile was deleted. Its file needs that room again.
        disk -= sum(
            max(0, _needed_bytes(file) - needed[file.id]) for file in _files.values()
        )
    except OSError as error:
        logger.error(f"Could not prepare the folders for receiving: {error}")
    # The desktop agreed to a number of files and a total size, not to more.
    # Failed files count too, so the list cannot grow without end.
    return _Allowance(
        files=(session.file_count or 0) - len(files),
        bytes=(session.total_bytes or 0) - sum(file.size for file in promised),
        disk=disk,
    )


def _may_be_too_low(allowance: _Allowance, wanted_bytes: int) -> bool:
    """
    Whether to look at the drive again. The caller holds the lock.

    A copy to another drive that starts, gets its name or fails right now can
    take up its room twice for a moment.
    """
    return (
        allowance.disk is not None
        and wanted_bytes > allowance.disk
        and any(file.state is FileState.SAVING for file in _files.values())
    )


def _refusal(name: str, size: int, allowance: _Allowance) -> Optional[FailReason]:
    """Why a file cannot be sent, or None if it can."""
    if not receive_storage_is_supported(name):
        return FailReason.UNSUPPORTED
    if size == 0:
        return FailReason.EMPTY
    if size > RECEIVE_MAX_FILE_BYTES:
        return FailReason.TOO_LARGE
    if size > allowance.bytes:
        return FailReason.NOT_ACCEPTED
    if allowance.disk is None:
        return FailReason.CANNOT_SAVE
    if size > allowance.disk:
        return FailReason.NO_SPACE
    return None


def receive_uploads_prepare(
    session: ReceiveSession, wanted_files: List[WantedFile]
) -> List[ReceiveFile]:
    """
    Decide about files before any of them is sent, in the order given.

    Asking about a file again returns where it stands, so a reloaded page can
    pick up where it left off. One that failed gets a new chance. There are no
    answers if the session ended meanwhile.
    """
    answers: List[ReceiveFile] = []
    # Before taking the lock, because reading a large video can take a while.
    duplicates = {
        (wanted.fingerprint, wanted.size)
        for wanted in wanted_files
        if receive_library_has(session.id, wanted.fingerprint, wanted.size)
    }
    wanted_bytes = sum(wanted.size for wanted in wanted_files)
    with _lock:
        for pause in (*_LOOK_AGAIN_SECONDS, None):
            if not receive_registry_is_receiving(session.id):
                return answers
            allowance = _allowance(session)
            if pause is None or not _may_be_too_low(allowance, wanted_bytes):
                break
            _look_again.wait(pause)
        known = {(file.fingerprint, file.size): file for file in _of(session.id)}
        for wanted in wanted_files:
            key = (wanted.fingerprint, wanted.size)
            file = known.get(key)
            if file is None or file.state is FileState.FAILED:
                if file is not None and _files.pop(file.id, None) is not None:
                    allowance.files += 1
                file = known[key] = _decide(
                    session.id, wanted, allowance, key in duplicates
                )
            answers.append(file)
    return answers


def _decide(
    session_id: str, wanted: WantedFile, allowance: _Allowance, is_duplicate: bool
) -> ReceiveFile:
    """Add a file to the list, or refuse it. The caller holds the lock."""
    name = receive_storage_clean_name(wanted.name)
    state = FileState.DUPLICATE if is_duplicate else FileState.UPLOADING
    reason: Optional[FailReason] = None
    if allowance.files < 1:
        reason = FailReason.NOT_ACCEPTED
    elif not is_duplicate:
        reason = _refusal(name, wanted.size, allowance)
    file = ReceiveFile(
        id=secrets.token_hex(8),
        session_id=session_id,
        name=name,
        size=wanted.size,
        fingerprint=wanted.fingerprint,
        modified_at=wanted.modified_at,
        state=state if reason is None else FileState.FAILED,
        received=wanted.size if is_duplicate else 0,
        reason=reason,
    )
    # One that nobody agreed to must not take the place of another.
    if reason is not FailReason.NOT_ACCEPTED:
        _files[file.id] = file
        allowance.files -= 1
    if reason is None:
        allowance.bytes -= file.size
        if allowance.disk is not None:
            allowance.disk -= file.size - file.received
    return file


def receive_uploads_write(
    session_id: str, file_id: str, offset: int, data: bytes
) -> Optional[ReceiveFile]:
    """
    Add one piece to a file. None means there is no such file.

    A piece that does not continue exactly where the file ends is left out. The
    answer says how much is here, and the phone goes on from that.
    """
    with _lock:
        file = _find(session_id, file_id)
        if file is None:
            return None
        if (
            file.is_busy
            or file.state is not FileState.UPLOADING
            or offset != file.received
            or offset + len(data) > file.size
            or not receive_registry_is_receiving(session_id)
        ):
            return file
        file = _files[file_id] = replace(file, is_writing=True)

    try:
        receive_storage_write(file.part, offset, data)
    except Exception as error:
        return _handle_error(file, error)
    return _store(replace(file, received=offset + len(data), is_writing=False))


def receive_uploads_commit(session_id: str, file_id: str) -> Optional[ReceiveFile]:
    """
    Check a complete file and save it. None means there is no such file.

    Safe to repeat: a file that is already saved just says so again.
    """
    with _lock:
        file = _find(session_id, file_id)
        if file is None:
            return None
        if (
            file.is_busy
            or file.state is not FileState.UPLOADING
            or file.received != file.size
            or not receive_registry_is_receiving(session_id)
        ):
            return file
        file = _files[file_id] = replace(file, state=FileState.SAVING)

    try:
        if not receive_storage_matches(file.part, file.size, file.fingerprint):
            return _retry(replace(file, received=0), FailReason.DAMAGED)
        if not receive_storage_is_media(file.part):
            return _fail(file, FailReason.NOT_MEDIA)
        name = receive_storage_save(
            file.part,
            file.name,
            file.size,
            file.fingerprint,
            file.modified_at,
            receive_library_removed_paths(),
        )
    except DecompressionBombError:
        return _fail(file, FailReason.TOO_MANY_PIXELS)
    except Exception as error:
        return _handle_error(file, error)
    return _store(replace(file, state=FileState.SAVED, name=name))


def _handle_error(file: ReceiveFile, error: Exception) -> ReceiveFile:
    """Whatever went wrong, the file must not stay claimed forever."""
    logger.error(f"Could not save a received file: {error}")
    if isinstance(error, OSError) and error.errno in _DISK_FULL:
        receive_registry_end(file.session_id, ReceiveState.DISK_FULL)
        return _fail(file, FailReason.NO_SPACE)
    if isinstance(error, FileNotFoundError):
        # Something else deleted the unfinished file, so it has to start over.
        file = replace(file, received=0)
    return _retry(file, FailReason.CANNOT_SAVE)


def _retry(file: ReceiveFile, reason: FailReason) -> ReceiveFile:
    """Let the phone try again, unless it already did that often enough."""
    file = replace(file, failed_tries=file.failed_tries + 1)
    if file.failed_tries >= _MAX_TRIES:
        return _fail(file, reason)
    return _store(replace(file, state=FileState.UPLOADING, is_writing=False))


def _fail(file: ReceiveFile, reason: FailReason) -> ReceiveFile:
    try:
        file.part.unlink(missing_ok=True)
    except OSError as error:
        logger.warning(f"Could not delete an unfinished file yet: {error}")
    return _store(
        replace(file, state=FileState.FAILED, reason=reason, is_writing=False)
    )


def receive_uploads_find(session_id: str, file_id: str) -> Optional[ReceiveFile]:
    with _lock:
        return _find(session_id, file_id)


def receive_uploads_list(session_id: str) -> List[ReceiveFile]:
    with _lock:
        return _of(session_id)


def receive_uploads_are_busy(session_id: str) -> bool:
    """Whether a file is being written or saved at this moment."""
    with _lock:
        return any(file.is_busy for file in _of(session_id))


def receive_uploads_saving_sessions() -> List[str]:
    """Every session with a file that is being saved, also earlier ones."""
    with _lock:
        return sorted(
            {f.session_id for f in _files.values() if f.state is FileState.SAVING}
        )


def receive_uploads_close(session_id: str) -> None:
    """
    Delete what a finished session left incomplete. Saved files stay.

    The caller waits until nothing is busy first. The list itself is kept, for
    the summary.
    """
    with _lock:
        for file in _of(session_id):
            if file.state is FileState.UPLOADING:
                _files[file.id] = replace(
                    file, state=FileState.FAILED, reason=FailReason.INTERRUPTED
                )
    receive_cleanup_release(session_id)


def receive_uploads_forget_others(session_id: str) -> None:
    """Drop the lists of earlier sessions, except files still being saved."""
    with _lock:
        for file in list(_files.values()):
            if file.session_id != session_id and not file.is_busy:
                del _files[file.id]
