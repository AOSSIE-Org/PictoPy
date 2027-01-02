"""
Making sure that no session leaves anything behind.

Every session has a folder of its own and keeps a lock on it. The computer drops
that lock by itself when PictoPy stops, however it stops, so a folder that
nobody has locked is a leftover and can go at once.
"""

from __future__ import annotations

import contextlib
import os
import sys
import threading
import time
from typing import BinaryIO, Dict

from app.logging.setup_logging import get_logger
from app.receive.storage import (
    receive_storage_discard,
    receive_storage_lock,
    receive_storage_sessions,
)

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

logger = get_logger(__name__)

# Another PictoPy that is cleaning may take a new folder for a leftover in the
# instant before it is locked. It is done within a moment.
_CLAIM_TRIES = 20
_CLAIM_WAIT_SECONDS = 0.05

# The lock files this process keeps open, by session.
_held: Dict[str, BinaryIO] = {}
# The computer's locks keep out other processes, but not our own threads.
_lock = threading.Lock()


def _lock_file(file: BinaryIO) -> None:
    """Raises OSError if another process has it."""
    if sys.platform == "win32":
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        # Not flock(), which a helper process that outlives us would keep.
        fcntl.lockf(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _take(session_id: str) -> BinaryIO:
    """Lock a session's folder. Raises OSError if another PictoPy uses it."""
    path = receive_storage_lock(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    file = open(path, "ab")
    try:
        _lock_file(file)
        # Deleted since it was opened? Then this locked nothing.
        if not os.path.samestat(os.fstat(file.fileno()), os.stat(path)):
            raise FileNotFoundError(f"Another lock took its place: {path}")
    except OSError:
        file.close()
        raise
    return file


def _delete(session_id: str, file: BinaryIO) -> None:
    """
    Delete a session's files, then its lock, and its folder last.

    The lock is kept until the files are gone. Another PictoPy could otherwise
    take over the folder in between, and lose what it puts there.
    """
    receive_storage_discard(session_id)
    path = receive_storage_lock(session_id)
    with contextlib.suppress(OSError):
        if sys.platform == "win32":
            # An open file cannot be deleted there. If another PictoPy opens it
            # first, deleting fails, and the folder is rightly theirs.
            file.close()
        path.unlink()
        path.parent.rmdir()
    file.close()


def receive_cleanup_claim(session_id: str) -> None:
    """Make the folder of a new session. It stays locked until released."""
    with _lock:
        for tries_left in reversed(range(_CLAIM_TRIES)):
            try:
                _held[session_id] = _take(session_id)
                break
            except OSError:
                if tries_left == 0:
                    raise
                time.sleep(_CLAIM_WAIT_SECONDS)


def receive_cleanup_release(session_id: str) -> None:
    """Delete everything a finished session left. Saved files stay."""
    with _lock:
        file = _held.pop(session_id, None)
        if file is not None:
            _delete(session_id, file)


def receive_cleanup_leftovers() -> None:
    """
    Delete what is left of sessions that PictoPy never got to finish.

    Never raises, because PictoPy has to start either way. Whatever could not be
    deleted is tried again the next time.
    """
    with _lock:
        for session_id in receive_storage_sessions() - _held.keys():
            try:
                file = _take(session_id)
            except OSError:
                # Another PictoPy is still receiving into it.
                continue
            logger.info("Deleting what an interrupted transfer left behind")
            _delete(session_id, file)
