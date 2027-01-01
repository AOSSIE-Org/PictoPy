"""
The one active receive session, held in memory only.

Not a database table, so no link, code or device ever reaches the disk, and
nothing about a session can outlive PictoPy.
"""

from __future__ import annotations

import hmac
import re
import secrets
import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import FrozenSet, Optional

from app.receive.seal import receive_seal_open

# Every step has to follow the one before it within this time.
_STEP_TIMEOUT = timedelta(minutes=10)

# Longer than a phone at work is ever silent, so a short pause does not show.
_PAUSED_AFTER = timedelta(seconds=10)

# With only 10,000 possible codes, this limit is what makes guessing hopeless.
_MAX_WRONG_CODES = 5

_TOKEN_BYTES = 32

# 32 random bytes in hex.
_DEVICE_KEY = re.compile(rb"[0-9a-f]{64}")


class ReceiveState(str, Enum):
    WAITING_FOR_PHONE = "waiting_for_phone"
    PHONE_CONNECTED = "phone_connected"
    AWAITING_ACCEPT = "awaiting_accept"
    RECEIVING = "receiving"
    COMPLETED = "completed"
    DECLINED = "declined"
    # By the desktop, and by the phone.
    STOPPED = "stopped"
    CANCELLED = "cancelled"
    DISK_FULL = "disk_full"
    EXPIRED = "expired"
    WRONG_CODE = "wrong_code"


_LIVE = frozenset(
    {
        ReceiveState.WAITING_FOR_PHONE,
        ReceiveState.PHONE_CONNECTED,
        ReceiveState.AWAITING_ACCEPT,
        ReceiveState.RECEIVING,
    }
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _next_deadline() -> datetime:
    return _now() + _STEP_TIMEOUT


@dataclass(frozen=True)
class ReceiveCaller:
    """Who sent a request, going by its ticket."""

    # The secret in the QR code, which the ticket proves that they have.
    token: str
    # Tells the phone apart from others that have the same link.
    device_key: str


@dataclass(frozen=True)
class ReceiveSession:
    """
    One phone's visit, from the QR code to the end.

    Frozen: a change replaces the whole session, so a caller holding one never
    sees it half updated by another thread.
    """

    # Names the session in the desktop's requests. Those URLs are logged, which
    # is why the token cannot be used for it.
    id: str = field(default_factory=lambda: secrets.token_hex(8))
    # The secret in the QR code. It never travels over the network.
    token: str = field(default_factory=lambda: secrets.token_urlsafe(_TOKEN_BYTES))
    code: str = field(default_factory=lambda: f"{secrets.randbelow(10_000):04d}")
    expires_at: datetime = field(default_factory=_next_deadline)
    state: ReceiveState = ReceiveState.WAITING_FOR_PHONE
    # Not just their number, because a browser may send the same one twice on its
    # own, and that must not cost another try.
    wrong_codes: FrozenSet[str] = frozenset()
    # Known only to the phone that entered the code.
    device_key: Optional[str] = None
    device_name: Optional[str] = None
    file_count: Optional[int] = None
    total_bytes: Optional[int] = None

    @property
    def is_live(self) -> bool:
        return self.state in _LIVE

    @property
    def is_paused(self) -> bool:
        """Whether the phone went quiet in the middle of a transfer."""
        quiet = _STEP_TIMEOUT - (self.expires_at - _now())
        return self.state is ReceiveState.RECEIVING and quiet > _PAUSED_AFTER

    @property
    def tries_left(self) -> int:
        return _MAX_WRONG_CODES - len(self.wrong_codes)


_session: Optional[ReceiveSession] = None
# Uvicorn runs sync route handlers in a threadpool, so the session is reachable
# from more than one thread.
_lock = threading.Lock()


def _refresh() -> Optional[ReceiveSession]:
    """The session with its deadline applied. The caller holds the lock."""
    global _session
    if _session is not None and _session.is_live and _now() >= _session.expires_at:
        _session = replace(_session, state=ReceiveState.EXPIRED)
    return _session


def _matches(given: str, secret: str) -> bool:
    return hmac.compare_digest(given.encode("utf-8"), secret.encode("utf-8"))


def receive_registry_create() -> Optional[ReceiveSession]:
    """
    Start a session, or None while a phone is already connected.

    A session still waiting for its phone is replaced, and its QR code stops
    working at once.
    """
    global _session
    with _lock:
        current = _refresh()
        if (
            current is not None
            and current.is_live
            and current.state is not ReceiveState.WAITING_FOR_PHONE
        ):
            return None
        _session = ReceiveSession()
        return _session


def receive_registry_current() -> Optional[ReceiveSession]:
    """The latest session, kept after it ends so the desktop can say why."""
    with _lock:
        return _refresh()


def receive_registry_identify(ticket: str, request: str) -> Optional[ReceiveCaller]:
    """
    Who sent a request, or None if its ticket is not for the current session.

    The same ticket may come twice: browsers repeat a request when a connection
    breaks, and do not tell the page. So no request may do harm when repeated.
    """
    session = receive_registry_current()
    if session is None:
        return None
    try:
        device_key = receive_seal_open(session.token, bytes.fromhex(ticket), request)
    except ValueError:
        return None
    if device_key is None or not _DEVICE_KEY.fullmatch(device_key):
        return None
    return ReceiveCaller(token=session.token, device_key=device_key.decode())


def _phone_session(token: str, device_key: str) -> Optional[ReceiveSession]:
    """The session if this is the phone it belongs to. The caller holds the lock."""
    session = _refresh()
    if (
        session is None
        or session.device_key is None
        or not _matches(token, session.token)
        or not _matches(device_key, session.device_key)
    ):
        return None
    return session


def receive_registry_pair(
    token: str, code: str, device_key: str, device_name: str
) -> Optional[ReceiveSession]:
    """
    Let a phone in if it knows the code.

    The phone picks its own key, so asking again after a lost reply gets the
    same answer instead of locking it out.

    None means there is nothing to join. A wrong code returns the session
    without a device key.
    """
    global _session
    with _lock:
        joined = _phone_session(token, device_key)
        if joined is not None:
            return joined

        session = _refresh()
        if session is None or not _matches(token, session.token):
            return None
        if session.state is ReceiveState.WRONG_CODE:
            # The answer to the fifth one may have been lost.
            return session
        if session.state is not ReceiveState.WAITING_FOR_PHONE:
            return None

        if _matches(code, session.code):
            _session = replace(
                session,
                state=ReceiveState.PHONE_CONNECTED,
                device_key=device_key,
                device_name=device_name,
                expires_at=_next_deadline(),
            )
            return _session

        _session = replace(session, wrong_codes=session.wrong_codes | {code})
        if _session.tries_left == 0:
            _session = replace(_session, state=ReceiveState.WRONG_CODE)
        return _session


def receive_registry_for_phone(token: str, device_key: str) -> Optional[ReceiveSession]:
    """
    The paired phone's session, also after it ended, so the phone hears why.

    During a transfer, every sign of life restarts the ten minutes.
    """
    global _session
    with _lock:
        session = _phone_session(token, device_key)
        if session is not None and session.state is ReceiveState.RECEIVING:
            session = _session = replace(session, expires_at=_next_deadline())
        return session


def receive_registry_request(
    token: str, device_key: str, file_count: int, total_bytes: int
) -> Optional[ReceiveSession]:
    """
    Ask the desktop to accept the files the phone picked.

    Only the first request counts, so the numbers cannot change between being
    shown and being accepted.
    """
    global _session
    with _lock:
        session = _phone_session(token, device_key)
        if session is None or session.state is not ReceiveState.PHONE_CONNECTED:
            return session
        _session = replace(
            session,
            state=ReceiveState.AWAITING_ACCEPT,
            file_count=file_count,
            total_bytes=total_bytes,
            expires_at=_next_deadline(),
        )
        return _session


def receive_registry_answer(session_id: str, accept: bool) -> Optional[ReceiveSession]:
    """
    Apply the desktop's answer if the phone is waiting for one.

    None means the session is unknown. Otherwise the caller reads from the
    state whether the answer took effect.
    """
    global _session
    with _lock:
        session = _refresh()
        if session is None or session.id != session_id:
            return None
        if session.state is not ReceiveState.AWAITING_ACCEPT:
            return session
        _session = replace(
            session,
            state=ReceiveState.RECEIVING if accept else ReceiveState.DECLINED,
            expires_at=_next_deadline(),
        )
        return _session


def receive_registry_touch(session_id: str) -> bool:
    """
    Restart the ten minutes, because files are still moving.

    False means the session is not receiving, so nothing more may be written.
    """
    global _session
    with _lock:
        session = _refresh()
        if (
            session is None
            or session.id != session_id
            or session.state is not ReceiveState.RECEIVING
        ):
            return False
        _session = replace(session, expires_at=_next_deadline())
        return True


def receive_registry_end(
    session_id: str, state: ReceiveState
) -> Optional[ReceiveSession]:
    """End a session. One that already ended keeps its first reason."""
    global _session
    with _lock:
        session = _refresh()
        if session is None or session.id != session_id:
            return None
        if session.is_live:
            _session = replace(session, state=state)
        return _session
