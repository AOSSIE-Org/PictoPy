"""
The localhost control surface, and the listener it opens and closes.

What the phone can reach is covered separately in test_receive_routes.py.
"""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Iterator, List, NoReturn, Optional

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.receive import cleanup, registry, storage, uploads
from app.receive import server as receive_server
from app.receive.registry import (
    ReceiveState,
    receive_registry_current,
    receive_registry_end,
    receive_registry_pair,
    receive_registry_request,
)
from app.receive.server import receive_server_port, receive_server_stop
from app.receive.speed import receive_speed_count
from app.routes import receive as receive_control
from app.utils import receive as receive_utils
from app.utils.network import InterfaceCandidate
from app.utils.receive import receive_util_create
from tests.test_receive_seal import KEY, Sealed
from tests.test_receive_server import lose_port


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """An asyncio lock binds to the first loop that awaits it, so renew both."""
    monkeypatch.setattr(registry, "_session", None)
    monkeypatch.setattr(uploads, "_files", {})
    monkeypatch.setattr(cleanup, "_held", {})
    monkeypatch.setattr(storage, "RECEIVE_INCOMING_PATH", str(tmp_path / "receiving"))
    monkeypatch.setattr(storage, "RECEIVE_FOLDER_PATH", str(tmp_path / "PictoShare"))
    monkeypatch.setattr(receive_server, "_listener", None)
    monkeypatch.setattr(receive_server, "_lifecycle_lock", asyncio.Lock())
    monkeypatch.setattr(receive_utils, "_orchestration_lock", asyncio.Lock())
    monkeypatch.setattr(receive_utils, "_CHECK_SECONDS", 0.02)
    monkeypatch.setattr(receive_utils, "_GOODBYE_SECONDS", 0.05)
    # Covered in test_receive_folder.py.
    monkeypatch.setattr(receive_control, "_refresh_library", lambda state: None)
    yield


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(receive_control.router, prefix="/receive")
    return app


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """The control API with a pretend listener and a fixed network."""

    async def nothing(*args: object) -> None:
        """The real listener is used in TestListener."""

    monkeypatch.setattr(receive_utils, "receive_server_start", nothing)
    monkeypatch.setattr(receive_utils, "receive_server_stop", nothing)
    monkeypatch.setattr(receive_utils, "receive_server_port", lambda: 52130)
    monkeypatch.setattr(
        receive_utils,
        "network_util_list_candidates",
        lambda: [
            InterfaceCandidate(
                interface="en0",
                ip="192.168.1.5",
                is_default_route=True,
                looks_virtual=False,
                is_up=True,
                is_link_local=False,
            )
        ],
    )
    return TestClient(_app(), base_url="http://localhost:52123")


def _phone_asks() -> str:
    """A phone joins the current session and asks to send. Returns its ID."""
    session = receive_registry_current()
    assert session is not None
    receive_registry_pair(session.token, session.code, KEY, "Sam's iPhone")
    receive_registry_request(session.token, KEY, 24, 180_000_000)
    return session.id


class TestControl:
    def test_a_new_session_shows_a_code_and_a_link(self, desktop: TestClient) -> None:
        answer = desktop.post("/receive/sessions")
        session = receive_registry_current()
        assert session is not None
        assert answer.status_code == 200
        assert answer.json()["data"] == {
            "id": session.id,
            "state": "waiting_for_phone",
            "expires_at": session.expires_at.isoformat(),
            "is_paused": False,
            "code": session.code,
            "urls": [
                {
                    "interface": "en0",
                    "ip": "192.168.1.5",
                    "url": f"http://192.168.1.5:52130/r/#{session.token}",
                }
            ],
            "device_name": None,
            "file_count": None,
            "total_bytes": None,
            "bits_per_second": 0,
            "files": [],
        }

    def test_a_new_session_does_not_show_the_speed_of_the_last(
        self, desktop: TestClient
    ) -> None:
        receive_speed_count(1_000_000)
        data = desktop.post("/receive/sessions").json()["data"]
        assert data["bits_per_second"] == 0

    def test_there_is_no_link_while_nothing_listens(
        self, desktop: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(receive_utils, "receive_server_port", lambda: None)
        assert desktop.post("/receive/sessions").json()["data"]["urls"] == []

    def test_the_desktop_sees_who_wants_to_send_what(self, desktop: TestClient) -> None:
        desktop.post("/receive/sessions")
        _phone_asks()
        data = desktop.get("/receive/sessions/current").json()["data"]
        assert data["state"] == "awaiting_accept"
        assert data["device_name"] == "Sam's iPhone"
        assert (data["file_count"], data["total_bytes"]) == (24, 180_000_000)

    def test_the_desktop_sees_that_the_phone_went_quiet(
        self, desktop: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        desktop.post("/receive/sessions")
        session_id = _phone_asks()
        desktop.post(f"/receive/sessions/{session_id}/accept")
        later = registry._now() + timedelta(seconds=11)
        monkeypatch.setattr(registry, "_now", lambda: later)
        data = desktop.get("/receive/sessions/current").json()["data"]
        assert (data["state"], data["is_paused"]) == ("receiving", True)

    def test_the_link_and_code_are_gone_once_a_phone_is_in(
        self, desktop: TestClient
    ) -> None:
        desktop.post("/receive/sessions")
        session = receive_registry_current()
        assert session is not None
        _phone_asks()
        answer = desktop.get("/receive/sessions/current")
        assert answer.json()["data"]["code"] is None
        assert answer.json()["data"]["urls"] == []
        assert session.token not in answer.text
        assert KEY not in answer.text

    @pytest.mark.parametrize(
        ("action", "state"), [("accept", "receiving"), ("decline", "declined")]
    )
    def test_the_answer_takes_effect_and_can_be_repeated(
        self, desktop: TestClient, action: str, state: str
    ) -> None:
        desktop.post("/receive/sessions")
        session_id = _phone_asks()
        for _ in range(2):
            answer = desktop.post(f"/receive/sessions/{session_id}/{action}")
            assert answer.status_code == 200
            assert answer.json()["data"]["state"] == state

    @pytest.mark.parametrize("action", ["accept", "decline"])
    def test_answering_before_the_phone_asks_is_a_conflict(
        self, desktop: TestClient, action: str
    ) -> None:
        session_id = desktop.post("/receive/sessions").json()["data"]["id"]
        answer = desktop.post(f"/receive/sessions/{session_id}/{action}")
        assert answer.status_code == 409
        assert answer.json()["detail"]["success"] is False

    def test_a_second_session_is_refused_while_a_phone_is_connected(
        self, desktop: TestClient
    ) -> None:
        desktop.post("/receive/sessions")
        session_id = _phone_asks()
        assert desktop.post("/receive/sessions").status_code == 409
        data = desktop.get("/receive/sessions/current").json()["data"]
        assert (data["id"], data["state"]) == (session_id, "awaiting_accept")

    def test_stopping_ends_the_session(self, desktop: TestClient) -> None:
        session_id = desktop.post("/receive/sessions").json()["data"]["id"]
        answer = desktop.delete(f"/receive/sessions/{session_id}")
        assert answer.json()["data"]["state"] == "stopped"
        assert answer.json()["data"]["code"] is None

    def test_unknown_sessions_are_not_found(self, desktop: TestClient) -> None:
        assert desktop.get("/receive/sessions/current").status_code == 404
        desktop.post("/receive/sessions")
        assert desktop.post("/receive/sessions/old/accept").status_code == 404
        assert desktop.post("/receive/sessions/old/decline").status_code == 404
        assert desktop.delete("/receive/sessions/old").status_code == 404

    def test_a_listener_that_cannot_start_is_reported(
        self, desktop: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def no_port() -> None:
            raise OSError("no free port")

        monkeypatch.setattr(receive_utils, "receive_server_start", no_port)
        answer = desktop.post("/receive/sessions")
        assert answer.status_code == 500
        assert "no free port" in answer.json()["detail"]["message"]
        session = receive_registry_current()
        assert session is not None and session.state is ReceiveState.STOPPED


class TestOnlyPictoPy:
    """Any website can send requests to localhost from a browser on it."""

    def _answers(self, desktop: TestClient, **headers: str) -> List[int]:
        session = receive_registry_current()
        assert session is not None
        address = f"/receive/sessions/{session.id}"
        return [
            desktop.request(method, path, headers=headers).status_code
            for method, path in (
                ("GET", "/receive/sessions/current"),
                ("POST", f"{address}/accept"),
                ("POST", f"{address}/decline"),
                ("DELETE", address),
                ("POST", "/receive/sessions"),
            )
        ]

    @pytest.mark.parametrize(
        "origin",
        ["https://example.com", "null", "http://localhost:3000", "http://localhost"],
    )
    def test_a_website_gets_nothing_and_changes_nothing(
        self, desktop: TestClient, origin: str
    ) -> None:
        desktop.post("/receive/sessions")
        _phone_asks()
        before = receive_registry_current()
        assert self._answers(desktop, Origin=origin) == [403] * 5
        assert receive_registry_current() == before

    def test_a_website_that_points_its_name_here_is_refused_too(
        self, desktop: TestClient
    ) -> None:
        desktop.post("/receive/sessions")
        assert self._answers(desktop, Host="example.com:52123") == [403] * 5

    @pytest.mark.parametrize(
        "origin",
        ["tauri://localhost", "http://tauri.localhost", "http://localhost:1420"],
    )
    def test_the_window_works_on_every_system(
        self, desktop: TestClient, origin: str
    ) -> None:
        headers = {"Origin": origin}
        assert desktop.post("/receive/sessions", headers=headers).status_code == 200
        current = desktop.get("/receive/sessions/current", headers=headers)
        assert current.status_code == 200


async def _until_closed(timeout: float = 5.0) -> Optional[int]:
    """The listener's port once it has had time to close, None if it did."""
    deadline = asyncio.get_running_loop().time() + timeout
    while receive_server_port() and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.02)
    return receive_server_port()


class TestListener:
    def test_a_whole_visit_over_a_real_connection(self) -> None:
        async def scenario() -> List[str]:
            seen: List[str] = []
            desktop = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=_app()), base_url="http://localhost"
            )
            created = (await desktop.post("/receive/sessions")).json()["data"]
            port = receive_server_port()
            session = receive_registry_current()
            assert session is not None

            async with httpx.AsyncClient(
                trust_env=False,
                base_url=f"http://127.0.0.1:{port}",
                auth=Sealed(session.token),
            ) as phone:
                hello = {"code": created["code"], "device_name": "iPhone"}
                wanted = {"file_count": 2, "total_bytes": 10}
                seen.append((await phone.post("/r/hello", json=hello)).json()["state"])
                seen.append(
                    (await phone.post("/r/request", json=wanted)).json()["state"]
                )
                await desktop.post(f"/receive/sessions/{created['id']}/accept")
                seen.append((await phone.get("/r/status")).json()["state"])
                await desktop.delete(f"/receive/sessions/{created['id']}")
                # The listener stays just long enough for the phone to hear it.
                seen.append((await phone.get("/r/status")).json()["state"])
            await desktop.aclose()
            assert await _until_closed() is None
            return seen

        assert asyncio.run(scenario()) == [
            "phone_connected",
            "awaiting_accept",
            "receiving",
            "stopped",
        ]

    def test_an_expired_session_closes_the_listener_by_itself(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(registry, "_STEP_TIMEOUT", timedelta(seconds=0.2))

        async def scenario() -> Optional[int]:
            await receive_util_create(lambda: None)
            assert receive_server_port() is not None
            return await _until_closed()

        assert asyncio.run(scenario()) is None
        session = receive_registry_current()
        assert session is not None and session.state is ReceiveState.EXPIRED

    def test_a_phone_has_a_moment_to_ask_how_it_ended(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(receive_utils, "_GOODBYE_SECONDS", 0.5)

        async def scenario() -> Optional[int]:
            session = await receive_util_create(lambda: None)
            assert session is not None
            receive_registry_end(session.id, ReceiveState.STOPPED)
            await asyncio.sleep(0.2)
            assert receive_server_port() is not None
            return await _until_closed()

        assert asyncio.run(scenario()) is None

    def test_a_new_session_that_cannot_start_closes_the_one_before(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def denied(session_id: str) -> None:
            raise PermissionError("The folder is read-only")

        async def scenario() -> Optional[int]:
            await receive_util_create(lambda: None)
            assert receive_server_port() is not None
            monkeypatch.setattr(receive_utils, "receive_storage_check_folder", denied)
            with pytest.raises(PermissionError):
                await receive_util_create(lambda: None)
            return receive_server_port()

        assert asyncio.run(scenario()) is None

    def test_a_new_session_gets_its_own_listener_and_stays_open(self) -> None:
        async def scenario() -> None:
            await receive_util_create(lambda: None)
            first = receive_server._listener
            await receive_util_create(lambda: None)
            assert receive_server._listener is not first
            # Longer than the first session's goodbye.
            await asyncio.sleep(0.3)
            assert receive_server_port() is not None
            await receive_server_stop()

        asyncio.run(scenario())

    @pytest.mark.parametrize("is_free", [True, False])
    def test_a_session_goes_on_if_its_port_can_be_opened_again(
        self, monkeypatch: pytest.MonkeyPatch, is_free: bool
    ) -> None:
        def taken() -> NoReturn:
            raise OSError("Address already in use")

        async def scenario() -> ReceiveState:
            session = await receive_util_create(lambda: None)
            assert session is not None
            receive_registry_pair(session.token, session.code, KEY, "iPhone")
            port = receive_server_port()
            if not is_free:
                monkeypatch.setattr(receive_server, "_bind_first_free", taken)
            lose_port()
            await asyncio.sleep(0.5)
            if is_free:
                async with httpx.AsyncClient(
                    trust_env=False, auth=Sealed(session.token)
                ) as phone:
                    answer = await phone.get(f"http://127.0.0.1:{port}/r/status")
                    assert answer.json()["state"] == "phone_connected"
            current = receive_registry_current()
            assert current is not None
            await receive_server_stop()
            return current.state

        assert asyncio.run(scenario()) is (
            ReceiveState.PHONE_CONNECTED if is_free else ReceiveState.STOPPED
        )

    def test_a_session_ends_if_its_listener_dies(self) -> None:
        async def scenario() -> ReceiveState:
            session = await receive_util_create(lambda: None)
            assert session is not None
            receive_registry_pair(session.token, session.code, KEY, "iPhone")
            listener = receive_server._listener
            assert listener is not None
            listener.task.cancel()
            await asyncio.sleep(0.2)
            current = receive_registry_current()
            assert current is not None
            # Otherwise every new session would be refused for ten minutes.
            assert await receive_util_create(lambda: None) is not None
            await receive_server_stop()
            return current.state

        assert asyncio.run(scenario()) is ReceiveState.STOPPED

    def test_starting_again_right_after_stopping_works(self) -> None:
        async def scenario() -> Optional[int]:
            for _ in range(3):
                session = await receive_util_create(lambda: None)
                assert session is not None
                receive_registry_end(session.id, ReceiveState.STOPPED)
            session = await receive_util_create(lambda: None)
            await asyncio.sleep(0.3)
            port = receive_server_port()
            await receive_server_stop()
            return port

        assert asyncio.run(scenario()) is not None
