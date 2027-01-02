"""What a phone sends over plain HTTP: hidden, protected, and from this phone only."""

import os
from base64 import urlsafe_b64decode
from typing import Generator, Iterator, List

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from fastapi.testclient import TestClient

from app.receive import registry, speed
from app.receive.app import create_receive_app
from app.receive.registry import (
    ReceiveCaller,
    ReceiveSession,
    receive_registry_create,
    receive_registry_identify,
    receive_registry_pair,
)
from app.receive.seal import RECEIVE_SEAL_BYTES, receive_seal_open
from app.receive.speed import (
    receive_speed_bits_per_second,
    receive_speed_count,
    receive_speed_reset,
)

SECRET = "A" * 43
# What a phone picks to be recognised by, and a page that is open on it.
KEY = "a" * 64
PAGE = "1" * 16


def seal(secret: str, content: bytes, label: str) -> bytes:
    """What seal() in worker.js does."""
    nonce = os.urandom(12)
    cipher = ChaCha20Poly1305(urlsafe_b64decode(secret + "="))
    return nonce + cipher.encrypt(nonce, content, label.encode())


class Sealed(httpx.Auth):
    """Seals every request, like the phone page. Pass it as auth."""

    requires_request_body = True

    def __init__(self, secret: str, device_key: str = KEY, page: str = PAGE) -> None:
        self.secret = secret
        self.phone = f"{device_key}{page}".encode()

    def auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response, None]:
        address = request.url.raw_path.decode()
        ticket = seal(self.secret, self.phone, f"{request.method} {address}").hex()
        headers = {**request.headers, "X-Receive-Ticket": ticket}
        headers.pop("content-length", None)
        body = seal(self.secret, request.content, ticket)
        yield httpx.Request(
            request.method,
            request.url,
            headers=headers,
            content=b"" if request.method == "GET" else body,
            extensions=request.extensions,
        )


def phone_client(secret: str, device_key: str = KEY, page: str = PAGE) -> TestClient:
    client = TestClient(create_receive_app())
    client.auth = Sealed(secret, device_key, page)
    return client


def ticket_for(secret: str, request: str, phone: str = KEY + PAGE) -> str:
    return seal(secret, phone.encode(), request).hex()


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> Iterator[ReceiveSession]:
    monkeypatch.setattr(registry, "_session", None)
    created = receive_registry_create()
    assert created is not None
    yield created


class TestSeal:
    @pytest.mark.parametrize("size", [0, 1, 100_000])
    def test_it_opens_with_the_same_secret_and_label(self, size: int) -> None:
        content = os.urandom(size)
        sealed = seal(SECRET, content, "label")
        assert len(sealed) == len(content) + RECEIVE_SEAL_BYTES
        assert receive_seal_open(SECRET, sealed, "label") == content

    def test_it_stays_shut_for_anything_else(self) -> None:
        sealed = seal(SECRET, b"a photo", "label")
        assert receive_seal_open("B" * 43, sealed, "label") is None
        assert receive_seal_open(SECRET, sealed, "another") is None
        assert receive_seal_open(SECRET, sealed[:-1], "label") is None
        assert receive_seal_open(SECRET, sealed + b"x", "label") is None
        assert receive_seal_open(SECRET, b"", "label") is None
        for place in range(len(sealed)):
            changed = bytearray(sealed)
            changed[place] ^= 1
            assert receive_seal_open(SECRET, bytes(changed), "label") is None

    def test_it_understands_the_library_of_the_phone_page(self) -> None:
        # Made with noble.js: key 0…31, nonce 0…11, content "a photo".
        secret = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
        sealed = bytes.fromhex(
            "000102030405060708090a0be8db78684663ca8d4c97e4e95c018fd9c41b8fb463863a"
        )
        assert receive_seal_open(secret, sealed, "PUT /r/files/1") == b"a photo"


class TestTickets:
    def test_a_ticket_says_who_is_asking_and_fits_one_request(
        self, session: ReceiveSession
    ) -> None:
        ticket = ticket_for(session.token, "GET /r/status")
        caller = receive_registry_identify(ticket, "GET /r/status")
        assert caller == ReceiveCaller(session.token, KEY, PAGE, is_repeat=False)
        assert receive_registry_identify(ticket, "POST /r/cancel") is None

    def test_one_of_the_paired_phone_is_new_only_once(
        self, session: ReceiveSession
    ) -> None:
        """A browser may repeat a request, and so can anyone who recorded it."""
        receive_registry_pair(session.token, session.code, KEY, "iPhone")
        ticket = ticket_for(session.token, "GET /r/status")
        # The last two are the same ticket, written in another way.
        for given, is_repeat in (
            (ticket, False),
            (ticket, True),
            (ticket.upper(), True),
            (f" {ticket[:2]} {ticket[2:]}", True),
            (ticket_for(session.token, "GET /r/status"), False),
        ):
            caller = receive_registry_identify(given, "GET /r/status")
            assert caller is not None and caller.is_repeat is is_repeat

    def test_others_with_the_link_cannot_fill_the_memory(
        self, session: ReceiveSession
    ) -> None:
        receive_registry_pair(session.token, session.code, "b" * 64, "iPhone")
        for _ in range(10):
            ticket = ticket_for(session.token, "GET /r/status")
            assert receive_registry_identify(ticket, "GET /r/status") is not None
        assert registry._heard.tickets == set()

    @pytest.mark.parametrize("ticket", ["", "zz", "ab", "ä", "00" * 28, "00" * 92])
    def test_anything_else_is_refused(
        self, session: ReceiveSession, ticket: str
    ) -> None:
        assert receive_registry_identify(ticket, "GET /r/status") is None

    @pytest.mark.parametrize(
        "phone", ["", KEY, "a" * 79, "a" * 81, "A" * 80, "a" * 79 + "\n", "ä" * 40]
    )
    def test_a_phone_that_is_not_40_random_bytes_is_refused(
        self, session: ReceiveSession, phone: str
    ) -> None:
        ticket = ticket_for(session.token, "GET /r/status", phone)
        assert receive_registry_identify(ticket, "GET /r/status") is None

    def test_one_of_another_session_is_refused(self, session: ReceiveSession) -> None:
        ticket = ticket_for(session.token, "GET /r/status")
        assert receive_registry_create() is not None
        assert receive_registry_identify(ticket, "GET /r/status") is None

    def test_there_may_be_no_session(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(registry, "_session", None)
        ticket = ticket_for(SECRET, "GET /r/status")
        assert receive_registry_identify(ticket, "GET /r/status") is None


class Overheard(Sealed):
    """Remembers what went over the Wi-Fi."""

    def __init__(self, secret: str, device_key: str = KEY) -> None:
        super().__init__(secret, device_key)
        self.requests: List[httpx.Request] = []

    def auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response, None]:
        for sealed in super().auth_flow(request):
            self.requests.append(sealed)
            yield sealed

    @property
    def everything(self) -> bytes:
        return b"".join(
            f"{sent.method} {sent.url} {sent.headers.raw}".encode() + sent.content
            for sent in self.requests
        )


class TestSomeoneListeningIn:
    def test_nothing_that_lets_them_in_ever_travels(
        self, session: ReceiveSession
    ) -> None:
        key = os.urandom(32)
        wifi = Overheard(session.token, key.hex())
        phone = TestClient(create_receive_app())
        phone.auth = wifi
        hello = {"code": session.code, "device_name": "My name"}
        answer = phone.post("/r/hello", json=hello)
        assert answer.json()["state"] == "phone_connected"
        assert phone.get("/r/status").status_code == 200
        for secret in (
            session.token.encode(),
            urlsafe_b64decode(session.token + "="),
            b'"code"',
            b"My name",
            key,
            key.hex().encode(),
            key.hex().encode().hex().encode(),
        ):
            assert secret not in wifi.everything

    def test_a_body_that_was_altered_is_asked_for_again(
        self, session: ReceiveSession
    ) -> None:
        ticket = ticket_for(session.token, "POST /r/hello")
        body = seal(session.token, b"{}", "the ticket of another request")
        answer = TestClient(create_receive_app()).post(
            "/r/hello", content=body, headers={"X-Receive-Ticket": ticket}
        )
        assert answer.status_code == 408


class TestSpeed:
    @pytest.fixture(autouse=True)
    def clock(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
        now = [100.0]
        receive_speed_reset()
        monkeypatch.setattr(speed.time, "monotonic", lambda: now[0])
        yield now
        receive_speed_reset()

    def test_it_is_the_average_of_the_last_seconds(self, clock: list[float]) -> None:
        assert receive_speed_bits_per_second() == 0
        # 1 MB a second, which is 8 Mbps.
        for _ in range(20):
            receive_speed_count(1_000_000)
            clock[0] += 1
        assert receive_speed_bits_per_second() == 8_000_000

    def test_the_first_instant_is_not_exaggerated(self, clock: list[float]) -> None:
        receive_speed_count(1_000_000)
        clock[0] += 0.001
        assert receive_speed_bits_per_second() == 8_000_000

    def test_it_falls_to_nothing_when_nothing_arrives(self, clock: list[float]) -> None:
        receive_speed_count(1_000_000)
        clock[0] += 5.1
        assert receive_speed_bits_per_second() == 0
