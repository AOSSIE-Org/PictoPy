import asyncio
import contextlib
import logging
import signal
import socket
import ssl
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterator, List, NoReturn, Optional, Tuple

import httpx
import pytest

import main
from app.receive import registry, storage
from app.receive import server as receive_server
from app.receive.server import (
    receive_server_port,
    receive_server_revive,
    receive_server_start,
    receive_server_stop,
)

# Every assertion about a live listener is made inside the coroutine, because
# asyncio.run cancels the serve task on its way out.


@pytest.fixture(autouse=True)
def clean_lifecycle(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """An asyncio lock binds to the first loop that awaits it, so renew it."""
    monkeypatch.setattr(receive_server, "_listener", None)
    monkeypatch.setattr(receive_server, "_lifecycle_lock", asyncio.Lock())
    yield


async def _get(port: int, path: str) -> httpx.Response:
    async with httpx.AsyncClient(trust_env=False) as client:
        return await client.get(f"http://127.0.0.1:{port}{path}")


class TestSurface:
    def test_the_page_opens_without_a_certificate(self) -> None:
        async def scenario() -> httpx.Response:
            response = await _get(await receive_server_start(), "/r/")
            await receive_server_stop()
            return response

        response = asyncio.run(scenario())
        assert response.status_code == 200
        assert "Send to PictoPy" in response.text
        assert "server" not in response.headers

    def test_a_browser_that_tries_https_first_is_turned_away_at_once(self) -> None:
        """Some do, and only then open the link as it is."""

        async def scenario() -> None:
            port = await receive_server_start()
            async with httpx.AsyncClient(trust_env=False, timeout=2) as client:
                with pytest.raises((httpx.ConnectError, ssl.SSLError)):
                    await client.get(f"https://127.0.0.1:{port}/r/")
            assert (await _get(port, "/r/")).status_code == 200
            await receive_server_stop()

        asyncio.run(scenario())

    @pytest.mark.parametrize("path", ["/", "/docs", "/redoc", "/openapi.json"])
    def test_nothing_else_is_served(self, path: str) -> None:
        async def scenario() -> int:
            response = await _get(await receive_server_start(), path)
            await receive_server_stop()
            return response.status_code

        assert asyncio.run(scenario()) == 404


def lose_port() -> None:
    """What asyncio does on Windows when a connection breaks too early."""
    listener = receive_server._listener
    assert listener is not None
    loop: Any = asyncio.get_running_loop()
    for server in listener.server.servers:
        for sock in server._sockets:
            loop._stop_serving(sock)


async def _connect(
    port: int, sent: bytes = b""
) -> Tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(sent)
    return reader, writer


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


async def _closes(reader: asyncio.StreamReader, within: float = 5) -> bytes:
    """What still arrives until the other side hangs up. Fails if it does not."""
    received = b""
    with contextlib.suppress(ConnectionError):
        while part := await asyncio.wait_for(reader.read(1000), within):
            received += part
    return received


class TestConnections:
    """Anyone on the Wi-Fi can connect, also without the QR code."""

    @pytest.mark.parametrize(
        "sent",
        [
            b"",
            b"GET /r/ HTTP/1.1\r\nHost: x\r\n",
            # Answered with 404 before all of it is here.
            b"POST /r/hello HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\nabc",
        ],
        ids=["nothing", "half a question", "half a body"],
    )
    def test_a_silent_one_is_closed(
        self, monkeypatch: pytest.MonkeyPatch, sent: bytes
    ) -> None:
        monkeypatch.setattr(receive_server, "_SILENCE_SECONDS", 0.1)

        async def scenario() -> None:
            reader, writer = await _connect(await receive_server_start(), sent)
            await _closes(reader)
            writer.close()
            await receive_server_stop()

        asyncio.run(scenario())

    def test_a_question_that_never_ends_is_not_waited_for(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(receive_server, "_SILENCE_SECONDS", 0.2)

        async def scenario() -> None:
            reader, writer = await _connect(await receive_server_start())

            async def trickle() -> None:
                writer.write(b"GET /r/ HTTP/1.1\r\n")
                while True:
                    writer.write(b"X-A: a\r\n")
                    await asyncio.sleep(0.02)

            trickling = asyncio.create_task(trickle())
            await _closes(reader)
            trickling.cancel()
            writer.close()
            await receive_server_stop()

        asyncio.run(scenario())

    def test_endless_headers_do_not_fill_the_memory(self) -> None:
        async def scenario() -> Tuple[bytes, int]:
            reader, writer = await _connect(
                await receive_server_start(), b"GET /r/ HTTP/1.1\r\nHost: x\r\n"
            )
            sent = 0
            with contextlib.suppress(ConnectionError):
                while sent < 50_000_000 and not reader.at_eof():
                    writer.write(b"X-A: " + b"a" * 60_000 + b"\r\n")
                    sent += 60_000
                    await writer.drain()
                    await asyncio.sleep(0)
            answer = await _closes(reader)
            writer.close()
            await receive_server_stop()
            return answer, sent

        answer, sent = asyncio.run(scenario())
        assert answer == b"" or answer.startswith(b"HTTP/1.1 400 ")
        assert sent < 50_000_000

    @pytest.mark.parametrize("limit", ["_MAX_PER_DEVICE", "_MAX_CONNECTIONS"])
    def test_too_many_are_refused_until_some_are_gone(
        self, monkeypatch: pytest.MonkeyPatch, limit: str
    ) -> None:
        monkeypatch.setattr(receive_server, limit, 3)

        async def scenario() -> None:
            port = await receive_server_start()
            listener = receive_server._listener
            assert listener is not None
            connections = listener.server.server_state.connections
            silent = [await _connect(port) for _ in range(3)]
            with pytest.raises(httpx.TransportError):
                await _get(port, "/r/")
            silent[0][1].close()
            await _until(lambda: len(connections) == 2)
            assert (await _get(port, "/r/")).status_code == 200
            for _, writer in silent[1:]:
                writer.close()
            await receive_server_stop()

        asyncio.run(scenario())

    def test_slow_work_is_waited_for(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Checking a long video takes minutes, and sends nothing meanwhile."""
        monkeypatch.setattr(receive_server, "_SILENCE_SECONDS", 0.2)

        async def slow(scope: Any, receive: Any, send: Any) -> None:
            await asyncio.sleep(0.5)
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body"})

        monkeypatch.setattr(receive_server, "create_receive_app", lambda: slow)

        async def scenario() -> float:
            reader, writer = await _connect(
                await receive_server_start(), b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"
            )
            assert (await reader.readline()).startswith(b"HTTP/1.1 204 ")
            answered = time.monotonic()
            await _closes(reader)
            silence = time.monotonic() - answered
            writer.close()
            await receive_server_stop()
            return silence

        # The silence only begins with the answer.
        assert asyncio.run(scenario()) > 0.15

    def test_websockets_are_not_spoken(self) -> None:
        async def scenario() -> bytes:
            reader, writer = await _connect(
                await receive_server_start(),
                b"GET /r/ HTTP/1.1\r\nHost: x\r\nConnection: Upgrade, close\r\n"
                b"Upgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"
                b"Sec-WebSocket-Key: MTIzNDU2Nzg5MDEyMzQ1Ng==\r\n\r\n",
            )
            answer = await _closes(reader)
            writer.close()
            await receive_server_stop()
            return answer

        assert asyncio.run(scenario()).startswith(b"HTTP/1.1 200 ")


class TestLifecycle:
    def test_starting_twice_reuses_the_listener(self) -> None:
        async def scenario() -> Tuple[int, int, Optional[int]]:
            first, second = await asyncio.gather(
                receive_server_start(), receive_server_start()
            )
            reported = receive_server_port()
            await receive_server_stop()
            return first, second, reported

        first, second, reported = asyncio.run(scenario())
        assert first == second == reported

    def test_stop_is_safe_when_never_started(self) -> None:
        asyncio.run(receive_server_stop())
        assert receive_server_port() is None

    def test_stop_releases_the_port(self) -> None:
        async def scenario() -> Optional[int]:
            port = await receive_server_start()
            await receive_server_stop()
            with pytest.raises(ConnectionRefusedError):
                await asyncio.open_connection("127.0.0.1", port)
            return receive_server_port()

        assert asyncio.run(scenario()) is None

    @pytest.mark.skipif(
        sys.platform != "linux", reason="Only Linux copies open sockets to helpers"
    )
    def test_a_helper_process_does_not_keep_the_port_open(self) -> None:
        async def scenario() -> Tuple[int, int]:
            first = await receive_server_start()
            listener = receive_server._listener
            assert listener is not None
            with listener.sock.dup():
                await receive_server_stop()
                with pytest.raises(ConnectionRefusedError):
                    await asyncio.open_connection("127.0.0.1", first)
                second = await receive_server_start()
                await receive_server_stop()
            return first, second

        first, second = asyncio.run(scenario())
        assert first == second

    def test_a_silent_phone_cannot_block_the_stop(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(receive_server, "_STOP_TIMEOUT", 0.2)

        async def scenario() -> Optional[int]:
            port = await receive_server_start()
            # Connected, but never says what it wants.
            _, writer = await asyncio.open_connection("127.0.0.1", port)
            await asyncio.wait_for(receive_server_stop(), timeout=3)
            writer.close()
            return receive_server_port()

        assert asyncio.run(scenario()) is None

    def test_it_is_gone_as_soon_as_stopping_is_over(self) -> None:
        async def scenario() -> Optional[int]:
            await receive_server_start()
            listener = receive_server._listener
            assert listener is not None
            # As if it had yet to hear that the server ended.
            listener.task.remove_done_callback(receive_server._on_serve_done)
            await receive_server_stop()
            return receive_server_port()

        assert asyncio.run(scenario()) is None

    @pytest.mark.parametrize(
        "sent",
        [
            b"GET /r/ HT",
            b"GET /r/ HTTP/1.1\r\nHost: x\r\n\r\n",
            b"GET /r/ HTTP/1.1\r\nHost: x\r\n\r\n" * 3,
            b"GET /r/ HTTP/1.1\r\nHost: x\r\n\r\nGET /r/ HT",
            b"PUT /r/files/a?offset=0 HTTP/1.1\r\nHost: x\r\nContent-Length: 9\r\n\r\nabc",
            b"nonsense\r\n\r\n",
        ],
    )
    def test_a_connection_in_any_state_lets_it_stop(
        self,
        caplog: pytest.LogCaptureFixture,
        monkeypatch: pytest.MonkeyPatch,
        sent: bytes,
    ) -> None:
        taken_in = bytearray()

        class Connection(receive_server._Connection):
            def data_received(self, data: bytes) -> None:
                super().data_received(data)
                taken_in.extend(data)

        monkeypatch.setattr(receive_server, "_Connection", Connection)

        async def scenario() -> Optional[int]:
            reader, writer = await _connect(await receive_server_start(), sent)
            await _until(lambda: taken_in == sent)
            await asyncio.wait_for(receive_server_stop(), timeout=3)
            await _closes(reader)
            writer.close()
            return receive_server_port()

        assert asyncio.run(scenario()) is None
        assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []

    def test_a_port_that_was_lost_is_opened_again(self) -> None:
        async def scenario() -> Tuple[int, Optional[int]]:
            await receive_server_revive()
            port = await receive_server_start()
            await receive_server_revive()
            healthy = receive_server._listener
            assert healthy is not None
            lose_port()
            with pytest.raises(httpx.TransportError):
                async with httpx.AsyncClient(trust_env=False, timeout=0.3) as client:
                    await client.get(f"http://127.0.0.1:{port}/r/")

            await receive_server_revive()
            assert receive_server._listener is not healthy
            assert (await _get(port, "/r/")).status_code == 200
            revived = receive_server._listener
            await receive_server_revive()
            assert receive_server._listener is revived
            port_now = receive_server_port()
            await receive_server_stop()
            return port, port_now

        before, after = asyncio.run(scenario())
        assert before == after

    def test_the_phone_finds_it_at_the_same_port_or_not_at_all(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def taken(port: int) -> NoReturn:
            raise OSError("Address already in use")

        async def scenario() -> Tuple[int, Optional[int], Optional[int]]:
            first = await receive_server_start()
            await receive_server_stop()
            with receive_server._bind(first) as other_app:
                other_app.listen()
                port = await receive_server_start()
            # The first one is free again, but the phone does not know it.
            lose_port()
            await receive_server_revive()
            revived = receive_server_port()
            lose_port()
            monkeypatch.setattr(receive_server, "_bind", taken)
            await receive_server_revive()
            return port, revived, receive_server_port()

        port, revived, without_port = asyncio.run(scenario())
        assert revived == port
        assert without_port is None

    def test_a_stop_also_ends_one_that_is_being_revived(self) -> None:
        async def scenario() -> Optional[int]:
            await receive_server_start()
            lose_port()
            await asyncio.gather(receive_server_revive(), receive_server_stop())
            return receive_server_port()

        assert asyncio.run(scenario()) is None

    def test_a_busy_port_falls_back_to_the_next(self) -> None:
        async def scenario() -> Tuple[int, int]:
            free = await receive_server_start()
            await receive_server_stop()
            with receive_server._bind(free) as other_app:
                other_app.listen()
                port = await receive_server_start()
                await receive_server_stop()
            return free, port

        free, port = asyncio.run(scenario())
        assert port > free

    @pytest.mark.parametrize(
        ("platform", "reuses"), [("win32", False), ("darwin", True), ("linux", True)]
    )
    def test_a_port_is_only_reused_where_that_is_safe(
        self, monkeypatch: pytest.MonkeyPatch, platform: str, reuses: bool
    ) -> None:
        """On Windows the option would let us bind another app's live port."""
        monkeypatch.setattr(receive_server.sys, "platform", platform)

        with receive_server._bind(0) as sock:
            option = sock.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR)
        assert bool(option) is reuses

    def test_no_free_port_is_reported(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def taken(port: int) -> socket.socket:
            raise OSError("in use")

        monkeypatch.setattr(receive_server, "_bind", taken)

        with pytest.raises(OSError, match="Could not bind a receive port"):
            asyncio.run(receive_server_start())
        assert receive_server_port() is None


class TestSupervision:
    def test_a_listener_that_dies_is_forgotten(self) -> None:
        async def scenario() -> Tuple[Optional[int], int]:
            await receive_server_start()
            listener = receive_server._listener
            assert listener is not None
            listener.task.cancel()
            await asyncio.wait([listener.task])
            reported = receive_server_port()

            restarted = await receive_server_start()
            await receive_server_stop()
            return reported, restarted

        reported, restarted = asyncio.run(scenario())
        assert reported is None
        assert restarted > 0

    def test_a_listener_that_fails_to_start_is_an_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def boom(
            self: receive_server._EmbeddedServer,
            sockets: Optional[List[socket.socket]] = None,
        ) -> None:
            raise RuntimeError("listener died")

        monkeypatch.setattr(receive_server._EmbeddedServer, "serve", boom)

        with pytest.raises(OSError, match="stopped while starting"):
            asyncio.run(receive_server_start())
        assert receive_server_port() is None


class TestMainBackendIsUntouched:
    def test_signal_handlers_are_left_alone(self) -> None:
        async def scenario() -> None:
            before = [signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)]
            await receive_server_start()
            during = [signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)]
            await receive_server_stop()
            assert during == before

        asyncio.run(scenario())

    def test_uvicorn_logging_is_left_alone(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        names = ("uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi")
        loggers = [logging.getLogger(name) for name in names]
        for log in loggers:
            # A level nothing else uses, so a change made earlier cannot hide one.
            monkeypatch.setattr(log, "level", 7)

        def state() -> List[Tuple[int, bool, int]]:
            return [(log.level, log.propagate, len(log.handlers)) for log in loggers]

        async def scenario() -> None:
            before = state()
            await receive_server_start()
            during = state()
            await receive_server_stop()
            assert during == before

        asyncio.run(scenario())


class TestMainBackend:
    @pytest.fixture(autouse=True)
    def ports_at_shutdown(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> List[Optional[int]]:
        """The port each time quitting waits for running work, None if closed."""
        ports: List[Optional[int]] = []

        class Pool:
            def __init__(self, max_workers: int) -> None:
                self.max_workers = max_workers

            def submit(self, *args: object) -> None:
                """The start-up jobs are not what is being tested."""

            def shutdown(self, wait: bool) -> None:
                ports.append(receive_server_port())

        monkeypatch.setattr(main, "ProcessPoolExecutor", Pool)
        monkeypatch.setattr(main, "generate_openapi_json", lambda: None)
        monkeypatch.setattr(main, "semantic_util_sync_vocabulary", lambda: None)
        monkeypatch.setattr(registry, "_session", None)
        monkeypatch.setattr(storage, "RECEIVE_INCOMING_PATH", str(tmp_path / "in"))
        monkeypatch.setattr(storage, "RECEIVE_FOLDER_PATH", str(tmp_path / "out"))
        return ports

    def test_quitting_closes_the_listener_before_waiting_for_work(
        self, ports_at_shutdown: List[Optional[int]]
    ) -> None:
        async def scenario() -> Optional[int]:
            async with main.lifespan(main.app):
                return await receive_server_start()

        assert asyncio.run(scenario()) is not None
        assert ports_at_shutdown == [None, None]

    def test_starting_deletes_leftovers_before_anything_else(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        part = storage.receive_storage_part("a" * 16, "f" * 16, "a.jpg")
        storage.receive_storage_write(part, 0, b"half a photo")
        left_at_first_step: List[bool] = []
        create_folders_table = main.db_create_folders_table

        def first_step() -> None:
            left_at_first_step.append(part.parent.exists())
            create_folders_table()

        monkeypatch.setattr(main, "db_create_folders_table", first_step)

        async def scenario() -> None:
            async with main.lifespan(main.app):
                """Starting and quitting is all this needs."""

        asyncio.run(scenario())
        assert left_at_first_step == [False]
