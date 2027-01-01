import asyncio
import logging
import signal
import socket
import ssl
import sys
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

import httpx
import pytest

import main
from app.receive import registry, storage
from app.receive import server as receive_server
from app.receive.server import (
    receive_server_port,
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
