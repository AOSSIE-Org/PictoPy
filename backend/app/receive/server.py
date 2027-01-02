"""
Starting and stopping the listener that phones upload to.

Runs on the backend's own event loop, like the album share listener, so it can
never outlive PictoPy.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import sys
from dataclasses import dataclass
from typing import Any, Iterator, List, Optional

from uvicorn import Config, Server
from uvicorn.protocols.http.h11_impl import H11Protocol

from app.config.settings import RECEIVE_SERVER_PORT
from app.logging.setup_logging import get_logger
from app.receive.app import create_receive_app

logger = get_logger(__name__)

# How many ports to try, starting at the preferred one.
_PORT_ATTEMPTS = 5

# Requests get the first limit to finish; the second is the backstop that keeps
# quitting PictoPy from hanging on a phone that stopped responding.
_GRACEFUL_SECONDS = 3
_STOP_TIMEOUT = 5.0

# Every connection is an open file, and macOS allows PictoPy only 256 of those.
# The browser of a phone opens six.
_MAX_CONNECTIONS = 50
_MAX_PER_DEVICE = 20

# How long a connection may stay open without asking for anything.
_SILENCE_SECONDS = 15.0


class _Connection(H11Protocol):
    """
    A connection that nobody can use to bring PictoPy to a halt.

    Anyone on the Wi-Fi can open one, also without the QR code, and uvicorn
    limits neither their number nor how long they stay. Its faster httptools
    would also keep a header without end in memory.
    """

    _watch: Optional[asyncio.TimerHandle] = None

    def connection_made(self, transport: asyncio.Transport) -> None:
        super().connection_made(transport)
        devices = [other.client and other.client[0] for other in self.connections]
        own = self.client and self.client[0]
        if len(devices) > _MAX_CONNECTIONS or devices.count(own) > _MAX_PER_DEVICE:
            transport.abort()
        else:
            self._watch_silence()

    def connection_lost(self, exc: Optional[Exception]) -> None:
        if self._watch is not None:
            self._watch.cancel()
        super().connection_lost(exc)

    def _watch_silence(self) -> None:
        request = self.cycle
        is_answered = request is None or request.response_started
        self._watch = self.loop.call_later(
            _SILENCE_SECONDS, self._close_if_silent, request, is_answered
        )

    def _close_if_silent(self, last_request: Any, was_answered: bool) -> None:
        """Unless something was asked or answered since the last look."""
        if was_answered and self.cycle is last_request:
            self.transport.abort()
        else:
            self._watch_silence()


class _EmbeddedServer(Server):
    """
    A uvicorn server that leaves the process's signal handling alone.

    uvicorn otherwise takes over SIGINT and SIGTERM while it serves, and those
    belong to the backend hosting us.
    """

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


@dataclass
class _Listener:
    server: _EmbeddedServer
    task: asyncio.Task[None]
    sock: socket.socket
    port: int


_listener: Optional[_Listener] = None

# Serialises start against stop, so a start cannot be handed a closing listener.
_lifecycle_lock = asyncio.Lock()


def _bind(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # On Windows this option would let us bind a port that is already taken.
    if sys.platform != "win32":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", port))
    except OSError:
        sock.close()
        raise
    return sock


def _bind_first_free() -> socket.socket:
    """Bind before uvicorn does: it exits the whole process when it cannot."""
    errors: List[str] = []
    for port in range(RECEIVE_SERVER_PORT, RECEIVE_SERVER_PORT + _PORT_ATTEMPTS):
        try:
            return _bind(port)
        except OSError as error:
            errors.append(f"{port}: {error}")
    raise OSError("Could not bind a receive port, tried " + "; ".join(errors))


def _on_serve_done(task: asyncio.Task[None]) -> None:
    """Forget a listener that ended, including one that died on its own."""
    global _listener
    if _listener is None or _listener.task is not task:
        return
    if not task.cancelled():
        error = task.exception()
        if error is not None:
            logger.error(f"Receive server stopped unexpectedly: {error}")
    # On Linux, a helper process that was started meanwhile has a copy of the
    # socket, and closing ours would leave the port open for as long as it runs.
    with contextlib.suppress(OSError):
        _listener.sock.shutdown(socket.SHUT_RDWR)
    _listener.sock.close()
    _listener = None


async def _start(sock: socket.socket) -> int:
    """Listen on a port that is already ours. The caller holds the lock."""
    global _listener

    server = _EmbeddedServer(
        Config(
            app=create_receive_app(),
            lifespan="off",
            http=_Connection,
            ws="none",
            # How many it takes in at once, before any of them is counted.
            backlog=_MAX_CONNECTIONS,
            # uvicorn's loggers are shared by the whole process, so setting a
            # level here would change the main backend's logging too.
            log_config=None,
            log_level=None,
            server_header=False,
            timeout_graceful_shutdown=_GRACEFUL_SECONDS,
        )
    )
    port: int = sock.getsockname()[1]
    # uvicorn closes the one it gets, and _on_serve_done still needs ours.
    task = asyncio.create_task(server.serve(sockets=[sock.dup()]))
    _listener = _Listener(server=server, task=task, sock=sock, port=port)
    task.add_done_callback(_on_serve_done)

    # The port goes straight into a QR code, so it must already answer.
    while not server.started:
        if task.done():
            raise OSError("The receive server stopped while starting")
        await asyncio.sleep(0.01)

    logger.info(f"Receive server listening on 0.0.0.0:{port}")
    return port


async def _stop(listener: _Listener) -> None:
    """The caller holds the lock."""
    listener.server.should_exit = True
    # wait() rather than wait_for(): a serve() that failed was already logged by
    # the done callback, and must not fail the stop as well.
    _, running = await asyncio.wait([listener.task], timeout=_STOP_TIMEOUT)
    if running:
        logger.warning("Receive server did not stop in time; cancelling it")
        listener.task.cancel()
        await asyncio.wait([listener.task])
    # Its callback may only come after this, and the next start would then be
    # handed this one.
    _on_serve_done(listener.task)
    logger.info("Receive server stopped")


async def receive_server_start() -> int:
    """Start the listener if it is not already up, and return its port."""
    async with _lifecycle_lock:
        if _listener is not None:
            return _listener.port
        return await _start(_bind_first_free())


async def receive_server_stop() -> None:
    """Stop the listener. Safe to call when it was never started."""
    async with _lifecycle_lock:
        if _listener is not None:
            await _stop(_listener)


async def receive_server_revive() -> None:
    """
    Start a listener again that runs but can no longer be reached.

    On Windows, asyncio closes the port for good when a connection breaks while
    it is being accepted, see https://github.com/python/cpython/issues/93821.
    """
    # All in one step, so a stop that comes meanwhile cannot miss the new one.
    async with _lifecycle_lock:
        listener = _listener
        if (
            listener is None
            or not listener.server.started
            or all(
                sock.fileno() != -1
                for server in listener.server.servers
                for sock in server.sockets
            )
        ):
            return
        logger.warning("The receive server lost its port; starting it again")
        await _stop(listener)
        # The phone knows no other port. If it is taken, that ends the session.
        with contextlib.suppress(OSError):
            await _start(_bind(listener.port))


def receive_server_port() -> Optional[int]:
    """The live port, or None when the server is not running."""
    return _listener.port if _listener is not None else None
