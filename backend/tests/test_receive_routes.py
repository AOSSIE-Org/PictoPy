"""The routes a phone can reach, over the network."""

import re
from dataclasses import replace
from pathlib import Path
from typing import Dict, Iterator, List, Optional

import httpx
import pytest
from fastapi.testclient import TestClient

from app.receive import registry, routes
from app.receive.app import create_receive_app
from app.receive.registry import (
    ReceiveSession,
    ReceiveState,
    receive_registry_answer,
    receive_registry_create,
    receive_registry_current,
    receive_registry_end,
)
from tests.test_receive_seal import KEY, Sealed


@pytest.fixture(autouse=True)
def session(monkeypatch: pytest.MonkeyPatch) -> Iterator[ReceiveSession]:
    monkeypatch.setattr(registry, "_session", None)
    created = receive_registry_create()
    assert created is not None
    yield created


def _phone() -> TestClient:
    return TestClient(create_receive_app())


@pytest.fixture
def phone() -> TestClient:
    return _phone()


def _hello(
    phone: TestClient, session: ReceiveSession, key: str = KEY, **changes: object
) -> httpx.Response:
    body = {"code": session.code, "device_name": "iPhone", **changes}
    return phone.post("/r/hello", json=body, auth=Sealed(session.token, key))


def _request(
    phone: TestClient, session: ReceiveSession, key: str = KEY
) -> httpx.Response:
    return phone.post(
        "/r/request",
        json={"file_count": 24, "total_bytes": 180_000_000},
        auth=Sealed(session.token, key),
    )


def _status(
    phone: TestClient, session: ReceiveSession, key: str = KEY
) -> httpx.Response:
    return phone.get("/r/status", auth=Sealed(session.token, key))


def _static(name: str) -> str:
    path = Path(routes.__file__).parent / "static" / name
    return path.read_text(encoding="utf-8")


def _wrong_codes(session: ReceiveSession) -> List[str]:
    return [f"{(int(session.code) + n) % 10_000:04d}" for n in range(1, 6)]


class TestPage:
    def test_it_knows_the_limits_of_this_computer(self, phone: TestClient) -> None:
        page = phone.get("/r/").text
        for line in (
            "const BLOCK_BYTES = 8388608;",
            "const MAX_FILE_BYTES = 4294967296;",
            "const MAX_FILES = 10000;",
        ):
            assert line in page

    def test_anyone_may_open_it_because_it_says_nothing(
        self,
        phone: TestClient,
        session: ReceiveSession,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Some numbers, like 1000, are in the page anyway.
        session = replace(session, code="7391")
        monkeypatch.setattr(registry, "_session", session)
        page = phone.get("/r/")
        assert page.status_code == 200
        assert session.token not in page.text
        assert session.id not in page.text
        assert not re.search(rf"\b{session.code}\b", page.text)
        assert "set-cookie" not in page.headers
        current = receive_registry_current()
        assert current is not None
        assert current.state is ReceiveState.WAITING_FOR_PHONE

    def test_only_its_own_script_and_styles_run(self, phone: TestClient) -> None:
        page = phone.get("/r/")
        policy = page.headers["content-security-policy"]
        nonce = re.findall(r"script-src 'nonce-([\w-]{22})'", policy)[0]
        for tag in ("script", "style"):
            assert re.findall(f"<{tag}[^>]*>", page.text) == [
                f'<{tag} nonce="{nonce}">'
            ]
        # These would be blocked, and something would silently not work.
        assert not re.search(r" (style|on\w+)=", page.text)
        assert nonce not in phone.get("/r/").text

    def test_it_talks_to_nobody_but_this_computer(self, phone: TestClient) -> None:
        policy = phone.get("/r/").headers["content-security-policy"].split("; ")
        assert [rule for rule in policy if "nonce" not in rule] == [
            "default-src 'none'",
            "connect-src 'self'",
            "img-src 'self'",
            "worker-src 'self'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        ]

    def test_it_needs_nothing_from_the_internet(self, phone: TestClient) -> None:
        assert re.findall(r"(?:https?:)?//[\w.-]+\.\w+", phone.get("/r/").text) == []

    def test_the_phone_does_not_keep_it(self, phone: TestClient) -> None:
        # The next session has the same address, maybe after an update.
        for path in ("", "static/logo.png", "static/worker.js", "static/noble.js"):
            answer = phone.get(f"/r/{path}")
            assert answer.status_code == 200
            assert answer.headers["cache-control"] == "no-store"

    def test_everything_it_loads_is_there(self, phone: TestClient) -> None:
        loaded = set(re.findall(r"static/([\w.]+)", phone.get("/r/").text))
        loaded |= set(re.findall(r'importScripts\("(.+)"\)', _static("worker.js")))
        assert loaded == set(routes._STATIC)
        # Windows may not know the type, and a browser runs no other as a script.
        script = phone.get("/r/static/worker.js").headers["content-type"]
        assert script.startswith("text/javascript")
        image = phone.get("/r/static/logo.png")
        assert image.headers["content-type"] == "image/png"

    def test_the_worker_talks_to_nobody(self, phone: TestClient) -> None:
        answer = phone.get("/r/static/worker.js")
        policy = answer.headers["content-security-policy"]
        assert policy == "default-src 'none'; script-src 'self'"

    @pytest.mark.parametrize("name", ["routes.py", "..%2Froutes.py", "%2e%2e/app.py"])
    def test_no_other_file_can_be_read(self, phone: TestClient, name: str) -> None:
        answer = phone.get(f"/r/static/{name}")
        assert (answer.status_code, answer.text) == (404, '{"detail":"Not Found"}')

    @pytest.mark.parametrize(
        "name", ["crypto.subtle", "wakeLock", "userAgentData", "randomUUID"]
    )
    def test_it_uses_nothing_that_needs_https(
        self, phone: TestClient, name: str
    ) -> None:
        code = "\n".join(
            line
            for line in (phone.get("/r/").text + _static("worker.js")).splitlines()
            if not line.lstrip().startswith("//")
        )
        assert name not in code


class TestPairing:
    def test_a_phone_joins_asks_and_is_accepted(
        self, phone: TestClient, session: ReceiveSession
    ) -> None:
        assert _hello(phone, session).json()["state"] == "phone_connected"
        assert _request(phone, session).json()["state"] == "awaiting_accept"
        receive_registry_answer(session.id, accept=True)
        assert _status(phone, session).json()["state"] == "receiving"

    def test_it_does_not_depend_on_cookies(
        self, phone: TestClient, session: ReceiveSession
    ) -> None:
        # Over plain HTTP, a browser refuses one if it knows a safer one with the
        # same name, and everyone on the Wi-Fi could read it.
        for ask in (_hello, _request, _status):
            answer = ask(phone, session)
            assert answer.status_code == 200
            assert "set-cookie" not in answer.headers

    def test_a_wrong_code_says_how_many_tries_are_left(
        self, phone: TestClient, session: ReceiveSession
    ) -> None:
        codes = _wrong_codes(session)
        # The right one comes too late.
        answers = [_hello(phone, session, code=code) for code in codes]
        answers.append(_hello(phone, session))
        assert [answer.status_code for answer in answers] == [401] * 6
        assert [answer.json()["tries_left"] for answer in answers] == [4, 3, 2, 1, 0, 0]
        assert _status(phone, session).status_code == 404

    def test_repeating_hello_after_a_lost_reply_works(
        self, phone: TestClient, session: ReceiveSession
    ) -> None:
        for _ in range(2):
            assert _hello(phone, session).json()["state"] == "phone_connected"
        assert _status(phone, session).status_code == 200

    @pytest.mark.parametrize(
        ("given", "shown"),
        [
            ("Sam's iPhone", "Sam's iPhone"),
            ("  a \n\t b  ", "a b"),
            ("safe\u202egpj.exe", "safe gpj.exe"),
            ("\x00\u200b", "Phone"),
            ("x" * 500, "x" * 40),
        ],
    )
    def test_the_device_name_is_cleaned(
        self, phone: TestClient, session: ReceiveSession, given: str, shown: str
    ) -> None:
        _hello(phone, session, device_name=given)
        current = receive_registry_current()
        assert current is not None and current.device_name == shown


class TestRefusals:
    def test_every_refusal_looks_the_same(
        self, phone: TestClient, session: ReceiveSession
    ) -> None:
        _hello(phone, session)
        stranger = _phone()
        wrong_link = Sealed("A" * 43)
        refusals = [
            # No link, a wrong link, and one another phone is already using.
            stranger.post("/r/hello", json={}),
            stranger.post("/r/hello", json={}, auth=wrong_link),
            _hello(stranger, session, key="b" * 64),
            _request(stranger, session, key="b" * 64),
            _status(stranger, session, key="b" * 64),
            # The right phone, but without its link.
            phone.get("/r/status"),
            phone.get("/r/status", auth=wrong_link),
            # A page that does not exist.
            stranger.get("/r/nothing-here"),
        ]
        assert {(answer.status_code, answer.text) for answer in refusals} == {
            (404, '{"detail":"Not Found"}')
        }
        assert _status(phone, session).json()["state"] == "phone_connected"

    def test_an_old_page_cannot_reach_a_new_session(
        self, phone: TestClient, session: ReceiveSession
    ) -> None:
        _hello(phone, session)
        receive_registry_end(session.id, ReceiveState.STOPPED)
        assert _status(phone, session).json()["state"] == "stopped"

        new = receive_registry_create()
        assert new is not None
        assert _status(phone, session).status_code == 404
        assert _hello(phone, session).status_code == 404
        # Its key is no use with the new link either.
        assert _status(phone, new).status_code == 404
        current = receive_registry_current()
        assert current is not None
        assert current.state is ReceiveState.WAITING_FOR_PHONE
        assert current.tries_left == 5

    def test_a_session_replaced_while_the_phone_asks_is_gone(
        self,
        phone: TestClient,
        session: ReceiveSession,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _hello(phone, session)
        ask = routes.receive_registry_request

        def too_late(
            token: str, device_key: str, file_count: int, total_bytes: int
        ) -> Optional[ReceiveSession]:
            receive_registry_end(session.id, ReceiveState.STOPPED)
            receive_registry_create()
            return ask(token, device_key, file_count, total_bytes)

        monkeypatch.setattr(routes, "receive_registry_request", too_late)
        assert _request(phone, session).status_code == 404

    @pytest.mark.parametrize(
        "change",
        [
            {"code": "12"},
            {"code": "12345"},
            {"code": "١٢٣٤"},
            {"code": 1234},
            {"device_name": None},
        ],
    )
    def test_a_malformed_hello_is_refused_without_using_a_try(
        self, phone: TestClient, session: ReceiveSession, change: Dict[str, object]
    ) -> None:
        assert _hello(phone, session, KEY, **change).status_code == 422
        current = receive_registry_current()
        assert current is not None and current.tries_left == 5

    @pytest.mark.parametrize("body", [b"", b"{", b"[]", b"\xff\xfe"])
    def test_broken_json_is_refused(
        self, phone: TestClient, session: ReceiveSession, body: bytes
    ) -> None:
        answer = phone.post("/r/hello", content=body, auth=Sealed(session.token))
        assert answer.status_code == 422

    @pytest.mark.parametrize(
        ("count", "size"),
        [(0, 1), (-1, 1), (10_001, 1), ("many", 1), (1, -1), (1, 2**53)],
    )
    def test_impossible_amounts_are_refused(
        self, phone: TestClient, session: ReceiveSession, count: object, size: int
    ) -> None:
        _hello(phone, session)
        answer = phone.post(
            "/r/request",
            json={"file_count": count, "total_bytes": size},
            auth=Sealed(session.token),
        )
        assert answer.status_code == 422
        assert _status(phone, session).json()["state"] == "phone_connected"


class TestBodySize:
    def test_a_huge_body_is_cut_off(
        self, phone: TestClient, session: ReceiveSession
    ) -> None:
        answer = phone.post(
            "/r/hello", content=b" " * 1_000_000, auth=Sealed(session.token)
        )
        assert answer.status_code == 413

    def test_a_stranger_is_refused_before_the_body_is_read(
        self, monkeypatch: pytest.MonkeyPatch, phone: TestClient
    ) -> None:
        async def unread(*args: object) -> None:
            raise AssertionError("read the body of a stranger")

        monkeypatch.setattr("app.receive.routes._read", unread)
        for path in ("/r/hello", "/r/request"):
            assert phone.post(path, content=b"x" * 1_000_000).status_code == 404
