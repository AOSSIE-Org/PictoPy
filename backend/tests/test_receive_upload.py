"""Sending files: from the phone's list to the PictoShare folder."""

import asyncio
import errno
import io
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import (
    Any,
    AsyncIterator,
    Callable,
    Dict,
    Iterator,
    List,
    NoReturn,
    Optional,
    Tuple,
)

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image

from app.receive import cleanup, library, registry, routes, storage, uploads
from app.receive import server as receive_server
from app.receive.app import create_receive_app
from app.receive.cleanup import receive_cleanup_claim
from app.receive.registry import (
    ReceiveCaller,
    ReceiveSession,
    ReceiveState,
    receive_registry_answer,
    receive_registry_create,
    receive_registry_current,
    receive_registry_end,
    receive_registry_pair,
    receive_registry_request,
)
from app.receive.server import receive_server_port, receive_server_stop
from app.receive.storage import receive_storage_fingerprint
from app.receive.uploads import (
    receive_uploads_are_busy,
    receive_uploads_close,
    receive_uploads_commit,
    receive_uploads_forget_others,
    receive_uploads_list,
    receive_uploads_write,
)
from app.routes import receive as receive_control
from app.utils import receive as receive_utils
from app.utils.receive import receive_util_create, receive_util_describe
from tests.test_receive_seal import (
    KEY,
    PAGE,
    Overheard,
    Sealed,
    phone_client,
    seal,
    ticket_for,
)


ANYONE = ReceiveCaller("A" * 43, KEY, PAGE, is_repeat=False)


@dataclass(frozen=True)
class Item:
    """A file on the phone."""

    name: str
    data: bytes

    @property
    def listed(self) -> Dict[str, object]:
        return {
            "name": self.name,
            "size": len(self.data),
            "fingerprint": receive_storage_fingerprint(io.BytesIO(self.data)),
            "modified_ms": 1_600_000_000_000,
        }


def _photo(name: str = "IMG.jpg", shade: int = 0) -> Item:
    data = io.BytesIO()
    Image.new("RGB", (64, 64), (shade, 0, 0)).save(data, "JPEG")
    return Item(name, data.getvalue())


def _video(name: str = "clip.mp4", size: int = 1000) -> Item:
    return Item(
        name, (b"\0\0\0\x18ftypmp42" + bytes(range(256)) * (size // 256 + 1))[:size]
    )


@pytest.fixture(autouse=True)
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The PictoShare folder, away from the user's real one."""
    monkeypatch.setattr(registry, "_session", None)
    monkeypatch.setattr(uploads, "_files", {})
    monkeypatch.setattr(cleanup, "_held", {})
    monkeypatch.setattr(storage, "RECEIVE_INCOMING_PATH", str(tmp_path / "receiving"))
    monkeypatch.setattr(storage, "RECEIVE_FOLDER_PATH", str(tmp_path / "PictoShare"))
    return tmp_path / "PictoShare"


def _accepted(file_count: int = 10, total_bytes: int = 10**12) -> ReceiveSession:
    session = receive_registry_create()
    assert session is not None
    receive_registry_pair(session.token, session.code, KEY, "iPhone")
    receive_registry_request(session.token, KEY, file_count, total_bytes)
    accepted = receive_registry_answer(session.id, accept=True)
    assert accepted is not None
    return accepted


class Phone:
    """The requests the phone page makes."""

    def __init__(
        self, session: ReceiveSession, device_key: str = KEY, page: str = PAGE
    ) -> None:
        self.client = phone_client(session.token, device_key, page)

    def prepare(self, *items: Item) -> List[Dict[str, Any]]:
        answer = self.client.post(
            "/r/prepare", json={"files": [item.listed for item in items]}
        )
        assert answer.status_code == 200, answer.text
        files: List[Dict[str, Any]] = answer.json()["files"]
        return files

    def put(self, file_id: str, offset: int, data: bytes) -> httpx.Response:
        return self.client.put(
            f"/r/files/{file_id}", params={"offset": offset}, content=data
        )

    def commit(self, file_id: str) -> Dict[str, Any]:
        answer = self.client.post(f"/r/files/{file_id}/commit")
        assert answer.status_code == 200, answer.text
        file: Dict[str, Any] = answer.json()
        return file

    def finish(self) -> str:
        state: str = self.client.post("/r/done").json()["state"]
        return state

    def send(self, item: Item) -> Dict[str, Any]:
        """The whole way for one file, continuing from what is already there."""
        file = self.prepare(item)[0]
        if file["state"] == "uploading":
            received = file["received"]
            self.put(file["id"], received, item.data[received:])
            file = self.commit(file["id"])
        return file


@pytest.fixture
def session() -> ReceiveSession:
    return _accepted()


@pytest.fixture
def phone(session: ReceiveSession) -> Phone:
    return Phone(session)


def _contents(folder: Path) -> Dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def _unfinished() -> List[Path]:
    incoming = Path(storage.RECEIVE_INCOMING_PATH)
    return [p for p in incoming.rglob("*") if p.is_file() and p.name != "lock"]


def _state() -> ReceiveState:
    session = receive_registry_current()
    assert session is not None
    return session.state


def _break(monkeypatch: pytest.MonkeyPatch, step: str, error: Exception) -> None:
    def fail(*args: object, **named: object) -> NoReturn:
        raise error

    monkeypatch.setattr(uploads, step, fail)


class TestSending:
    @pytest.mark.parametrize("item", [_photo(), _video()], ids=["photo", "video"])
    def test_a_file_arrives_in_pieces_and_is_saved(
        self, phone: Phone, folder: Path, item: Item
    ) -> None:
        file = phone.prepare(item)[0]
        assert (file["state"], file["received"]) == ("uploading", 0)
        for offset in range(0, len(item.data), 300):
            piece = item.data[offset : offset + 300]
            answer = phone.put(file["id"], offset, piece).json()
            assert answer["received"] == offset + len(piece)
        # Not a moment earlier than it has been checked.
        assert _contents(folder) == {}
        assert phone.commit(file["id"])["state"] == "saved"
        assert _contents(folder) == {item.name: item.data}
        assert (folder / item.name).stat().st_mtime == pytest.approx(1.6e9, abs=2)
        assert _unfinished() == []

    @pytest.mark.parametrize("date", [None, -1, 10**18])
    def test_a_date_that_makes_no_sense_is_ignored(
        self, phone: Phone, folder: Path, date: Optional[int]
    ) -> None:
        item = _photo()
        file = phone.client.post(
            "/r/prepare", json={"files": [{**item.listed, "modified_ms": date}]}
        ).json()["files"][0]
        phone.put(file["id"], 0, item.data)
        assert phone.commit(file["id"])["state"] == "saved"
        age = time.time() - (folder / item.name).stat().st_mtime
        assert abs(age) < 60

    def test_after_a_drop_it_continues_from_the_last_piece(
        self, session: ReceiveSession, phone: Phone, folder: Path
    ) -> None:
        item = _photo()
        file = phone.prepare(item)[0]
        phone.put(file["id"], 0, item.data[:200])
        # A reloaded page knows nothing but its key and the link.
        again = Phone(session)
        resumed = again.prepare(item)[0]
        assert (resumed["id"], resumed["received"]) == (file["id"], 200)
        again.put(file["id"], 200, item.data[200:])
        assert again.commit(file["id"])["state"] == "saved"
        assert _contents(folder) == {"IMG.jpg": item.data}

    def test_a_repeated_or_misplaced_piece_changes_nothing(
        self, phone: Phone, folder: Path
    ) -> None:
        item = _photo()
        file_id = phone.prepare(item)[0]["id"]
        phone.put(file_id, 0, item.data[:200])
        for offset, data in (
            (0, b"x" * 200),
            (100, b"x" * 200),
            (300, b"x" * 10),
            (200, b"x" * len(item.data)),
        ):
            answer = phone.put(file_id, offset, data)
            assert (answer.status_code, answer.json()["received"]) == (200, 200)
        phone.put(file_id, 200, item.data[200:])
        assert phone.commit(file_id)["state"] == "saved"
        assert _contents(folder) == {"IMG.jpg": item.data}

    def test_an_incomplete_file_is_not_saved(self, phone: Phone, folder: Path) -> None:
        item = _photo()
        file_id = phone.prepare(item)[0]["id"]
        phone.put(file_id, 0, item.data[:-1])
        answer = phone.commit(file_id)
        assert (answer["state"], answer["received"]) == (
            "uploading",
            len(item.data) - 1,
        )
        assert _contents(folder) == {}

    def test_repeating_a_commit_after_a_lost_reply_saves_only_once(
        self, session: ReceiveSession, phone: Phone, folder: Path
    ) -> None:
        item = _photo()
        file = phone.send(item)
        assert phone.commit(file["id"]) == file
        assert Phone(session).prepare(item) == [file]
        assert _contents(folder) == {"IMG.jpg": item.data}

    def test_several_files_at_once_do_not_mix(
        self, session: ReceiveSession, folder: Path
    ) -> None:
        items = [_photo(shade=n * 30) for n in range(8)]
        threads = [
            threading.Thread(target=Phone(session).send, args=(item,)) for item in items
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        saved = _contents(folder)
        assert len(saved) == 8
        assert sorted(saved.values()) == sorted(item.data for item in items)


class TestRepeats:
    """Browsers repeat a request on their own, and so could somebody listening in."""

    @pytest.mark.parametrize("ending", ["done", "cancel"])
    def test_nothing_that_comes_again_changes_anything(
        self, folder: Path, ending: str
    ) -> None:
        folder.mkdir()
        created = receive_registry_create()
        assert created is not None
        phone, stranger = Phone(created), TestClient(create_receive_app())
        phone.client.auth = wifi = Overheard(created.token)

        def everything() -> Tuple[object, ...]:
            session = receive_registry_current()
            assert session is not None
            return session, receive_uploads_list(session.id), _contents(folder)

        def repeat_all() -> None:
            before = everything()
            for request in wifi.requests:
                stranger.send(request)
            assert everything() == before

        def ask(path: str, body: Dict[str, object]) -> None:
            phone.client.post(f"/r/{path}", json=body)
            repeat_all()

        wrong = "0000" if created.code != "0000" else "1111"
        ask("hello", {"code": wrong, "device_name": "iPhone"})
        ask("hello", {"code": created.code, "device_name": "iPhone"})
        ask("request", {"file_count": 2, "total_bytes": 10**6})
        receive_registry_answer(created.id, accept=True)
        photo, video = _photo(), _video()
        first, second = phone.prepare(photo, video)
        repeat_all()
        for offset, piece in ((0, photo.data[:200]), (200, photo.data[200:])):
            phone.put(first["id"], offset, piece)
            repeat_all()
        assert phone.commit(first["id"])["state"] == "saved"
        phone.put(second["id"], 0, video.data[:500])
        ask(ending, {})
        assert _contents(folder) == {"IMG.jpg": photo.data}

        new = receive_registry_create()
        assert new is not None
        repeat_all()
        assert receive_registry_current() == new

    def test_a_recorded_piece_does_not_take_the_place_of_a_new_one(
        self, session: ReceiveSession, phone: Phone
    ) -> None:
        item = _photo()
        url = f"/r/files/{phone.prepare(item)[0]['id']}?offset=0"
        ticket = ticket_for(session.token, f"PUT {url}")

        async def endless() -> AsyncIterator[bytes]:
            yield b"x"
            await asyncio.sleep(30)

        async def scenario() -> Dict[str, Any]:
            async with _direct() as client:
                client.headers["X-Receive-Ticket"] = ticket
                sealed = seal(session.token, item.data, ticket)
                await client.put(url, content=sealed)
                again = client.put(url, content=endless())
                answer: Dict[str, Any] = (await asyncio.wait_for(again, 5)).json()
                return answer

        # The phone could go on from this, if the first answer was lost.
        assert asyncio.run(scenario())["received"] == len(item.data)


class TestTwoPages:
    """The same link, open in two tabs of one phone."""

    def test_both_can_send_everything(
        self, session: ReceiveSession, folder: Path
    ) -> None:
        first, second = Phone(session), Phone(session, page="2" * 16)
        early, late = _photo("a.jpg", 10), _photo("b.jpg", 20)
        file_id = second.prepare(late)[0]["id"]
        first.send(early)
        assert first.finish() == "receiving"
        second.put(file_id, 0, late.data)
        assert second.commit(file_id)["state"] == "saved"
        assert [second.finish(), first.finish()] == ["completed", "completed"]
        assert _contents(folder) == {"a.jpg": early.data, "b.jpg": late.data}

    def test_one_that_was_closed_is_not_waited_for_and_nothing_recorded_ends_it(
        self, session: ReceiveSession, phone: Phone, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        Phone(session, page="2" * 16).prepare(_photo())
        phone.client.auth = wifi = Overheard(session.token)
        assert phone.finish() == "receiving"
        later = registry._now() + timedelta(seconds=11)
        monkeypatch.setattr(registry, "_now", lambda: later)
        again = TestClient(create_receive_app()).send(wifi.requests[0])
        assert again.json()["state"] == "receiving"
        assert phone.finish() == "completed"


class TestChecking:
    def test_only_a_damaged_file_is_sent_again(
        self, phone: Phone, folder: Path
    ) -> None:
        good, damaged = _photo("good.jpg", 10), _photo("damaged.jpg", 20)
        phone.send(good)
        file_id = phone.prepare(damaged)[0]["id"]
        phone.put(file_id, 0, damaged.data[:-1] + b"?")
        answer = phone.commit(file_id)
        assert (answer["state"], answer["received"]) == ("uploading", 0)
        assert _contents(folder) == {"good.jpg": good.data}
        assert phone.send(damaged)["state"] == "saved"
        assert _contents(folder)["damaged.jpg"] == damaged.data

    def test_a_file_damaged_three_times_is_given_up_and_the_rest_continue(
        self, phone: Phone, folder: Path
    ) -> None:
        item = _photo("damaged.jpg")
        file_id = phone.prepare(item)[0]["id"]
        states = []
        for _ in range(3):
            phone.put(file_id, 0, b"x" * len(item.data))
            answer = phone.commit(file_id)
            states.append((answer["state"], answer["reason"]))
        assert states == [("uploading", None)] * 2 + [("failed", "damaged")]
        assert _unfinished() == []
        assert phone.send(_photo("next.jpg", 50))["state"] == "saved"
        # Choosing it again on the phone gives it a new chance.
        assert phone.send(item)["state"] == "saved"

    @pytest.mark.parametrize(
        ("item", "reason"),
        [
            (Item("notes.pdf", b"%PDF"), "unsupported"),
            (Item("empty.jpg", b""), "empty"),
        ],
    )
    def test_some_files_are_refused_before_sending(
        self, phone: Phone, folder: Path, item: Item, reason: str
    ) -> None:
        refused, fine = phone.prepare(item, _photo())
        assert (refused["state"], refused["reason"]) == ("failed", reason)
        assert fine["state"] == "uploading"
        assert phone.put(refused["id"], 0, item.data).json()["state"] == "failed"
        assert _unfinished() == []

    def test_a_fake_photo_is_refused(self, phone: Phone, folder: Path) -> None:
        answer = phone.send(Item("photo.jpg", b"<script>not a photo</script>"))
        assert (answer["state"], answer["reason"]) == ("failed", "not_media")
        assert _contents(folder) == {}
        assert _unfinished() == []

    def test_a_photo_that_is_too_large_to_open_is_refused_with_the_reason(
        self, phone: Phone, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
        answer = phone.send(_photo())
        assert (answer["state"], answer["reason"]) == ("failed", "too_many_pixels")
        assert _contents(folder) == {}
        assert _unfinished() == []

    def test_two_files_with_one_name_are_both_kept(
        self, phone: Phone, folder: Path
    ) -> None:
        first, second = _photo(shade=10), _photo(shade=20)
        phone.send(first)
        phone.send(second)
        assert _contents(folder) == {"IMG.jpg": first.data, "IMG (1).jpg": second.data}

    @pytest.mark.parametrize(
        "name", ["../../IMG.jpg", "..\\..\\IMG.jpg", "/tmp/IMG.jpg", "a/b/IMG.jpg"]
    )
    def test_a_dangerous_name_cannot_leave_the_folder(
        self, phone: Phone, folder: Path, tmp_path: Path, name: str
    ) -> None:
        item = _photo(name)
        assert phone.send(item)["state"] == "saved"
        assert [p for p in tmp_path.rglob("*") if p.is_file()] == [folder / "IMG.jpg"]

    def test_a_deleted_temporary_file_starts_over(
        self, phone: Phone, folder: Path
    ) -> None:
        item = _photo()
        file_id = phone.prepare(item)[0]["id"]
        phone.put(file_id, 0, item.data[:200])
        _unfinished()[0].unlink()
        assert phone.put(file_id, 200, item.data[200:]).json()["received"] == 0
        assert phone.send(item)["state"] == "saved"
        assert _contents(folder) == {"IMG.jpg": item.data}

    @pytest.mark.parametrize(
        "error",
        [PermissionError(errno.EACCES, "Permission denied"), ValueError("a surprise")],
        ids=["permission denied", "surprise"],
    )
    def test_a_file_that_cannot_be_saved_fails_after_three_tries(
        self, phone: Phone, monkeypatch: pytest.MonkeyPatch, error: Exception
    ) -> None:
        _break(monkeypatch, "receive_storage_save", error)
        item = _photo()
        file_id = phone.prepare(item)[0]["id"]
        phone.put(file_id, 0, item.data)
        answers = [phone.commit(file_id) for _ in range(3)]
        assert [answer["state"] for answer in answers] == [
            "uploading",
            "uploading",
            "failed",
        ]
        assert answers[-1]["reason"] == "cannot_save"
        assert _unfinished() == []

    def test_a_fake_photo_in_use_is_refused_as_well(
        self, session: ReceiveSession, phone: Phone, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def in_use(path: Path, missing_ok: bool = False) -> NoReturn:
            raise PermissionError(errno.EACCES, "In use by a virus scanner")

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", in_use)
            answer = phone.send(Item("a.jpg", b"<html>not a photo</html>"))
        assert (answer["state"], answer["reason"]) == ("failed", "not_media")
        assert not receive_uploads_are_busy(session.id)


class TestLimits:
    def test_a_file_over_the_limit_is_refused_before_sending(
        self, session: ReceiveSession, phone: Phone
    ) -> None:
        listed = _video().listed
        reasons = []
        # A USB stick with FAT32 holds files of less than 4 GB.
        for size in (4 * 1024**3, 4 * 1024**3 - 1):
            answer = phone.client.post(
                "/r/prepare", json={"files": [{**listed, "size": size}]}
            )
            reasons.append(answer.json()["files"][0]["reason"])
        assert reasons[0] == "too_large"
        assert reasons[1] != "too_large"

    def test_files_that_do_not_fit_are_refused_before_sending(
        self, phone: Phone, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        looks: List[int] = []

        def free(to_arrive: int, to_save: int) -> int:
            looks.append(to_arrive)
            return 2500 - to_arrive

        monkeypatch.setattr(uploads, "receive_storage_free_bytes", free)
        items = [_video(f"{n}.mp4", 1000 + n) for n in range(3)]
        answers = phone.prepare(*items)
        assert [answer["reason"] for answer in answers] == [None, None, "no_space"]
        # Room promised to a file counts, also when the phone asks separately.
        assert phone.prepare(_video("4.mp4", 1500))[0]["reason"] == "no_space"
        assert phone.prepare(_video("5.mp4", 400))[0]["reason"] is None
        # Nothing is being saved, so there is no reason to wait and look again.
        assert looks == [0, 2001, 2001]

    def test_folders_that_cannot_be_used_are_reported(
        self, phone: Phone, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        denied = PermissionError(errno.EACCES, "Permission denied")
        _break(monkeypatch, "receive_storage_free_bytes", denied)
        assert phone.prepare(_photo())[0]["reason"] == "cannot_save"

    def test_no_more_files_than_were_accepted(self, folder: Path) -> None:
        phone = Phone(_accepted(file_count=2))
        items = [_photo(f"{n}.jpg", n * 40) for n in range(3)]
        reasons = [answer["reason"] for answer in phone.prepare(*items)]
        assert reasons == [None, None, "not_accepted"]
        refused = phone.prepare(items[2])[0]
        assert phone.put(refused["id"], 0, items[2].data).status_code == 404
        for item in items:
            phone.send(item)
        assert set(_contents(folder)) == {"0.jpg", "1.jpg"}

    def test_a_file_too_many_does_not_take_the_place_of_another(self) -> None:
        phone = Phone(_accepted(file_count=2, total_bytes=2500))
        items = [_video(f"{size}.mp4", size) for size in (1000, 2000, 1400)]
        reasons = [phone.prepare(item)[0]["reason"] for item in items]
        assert reasons == [None, "not_accepted", None]

    def test_refused_files_cannot_make_the_list_endless(self) -> None:
        session = _accepted(file_count=3)
        phone = Phone(session)
        phone.prepare(*[Item(f"{n}.exe", b"%d" % n) for n in range(50)])
        assert len(receive_uploads_list(session.id)) == 3

    def test_asking_about_a_failed_file_again_uses_no_second_place(self) -> None:
        session = _accepted(file_count=1)
        phone = Phone(session)
        item = Item("notes.txt", b"text")
        reasons = [phone.prepare(item)[0]["reason"] for _ in range(2)]
        assert reasons == ["unsupported", "unsupported"]
        assert len(receive_uploads_list(session.id)) == 1

    def test_no_more_bytes_than_were_accepted(self) -> None:
        phone = Phone(_accepted(total_bytes=2500))
        items = [_video(f"{n}.mp4", 1000 + n) for n in range(3)]
        reasons = [answer["reason"] for answer in phone.prepare(*items)]
        assert reasons == [None, None, "not_accepted"]

    def test_a_piece_that_is_too_big_is_refused(
        self, phone: Phone, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(routes, "RECEIVE_BLOCK_BYTES", 100)
        item = _photo()
        file_id = phone.prepare(item)[0]["id"]
        assert phone.put(file_id, 0, item.data[:101]).status_code == 413
        assert phone.put(file_id, 0, item.data[:100]).json()["received"] == 100

    def test_a_phone_that_goes_silent_gives_up_its_place(
        self, session: ReceiveSession, phone: Phone, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(routes, "_SILENCE_SECONDS", 0.05)
        file_id = phone.prepare(_photo())[0]["id"]

        async def silent(sealed: bytes) -> AsyncIterator[bytes]:
            yield sealed[:20]
            await asyncio.sleep(30)

        async def scenario() -> int:
            async with _direct() as client:
                answer = await _put(client, session, file_id, b"a piece", silent)
                return answer.status_code

        assert asyncio.run(scenario()) == 408
        assert phone.prepare(_photo())[0]["received"] == 0

    def test_a_piece_that_arrives_slowly_does_not_look_like_silence(
        self, session: ReceiveSession, phone: Phone, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        item = _photo()
        file_id = phone.prepare(item)[0]["id"]
        paused: List[bool] = []

        async def slowly(sealed: bytes) -> AsyncIterator[bytes]:
            for start in range(0, len(sealed), 100):
                later = registry._now() + timedelta(minutes=9)
                monkeypatch.setattr(registry, "_now", lambda now=later: now)
                yield sealed[start : start + 100]
                current = receive_registry_current()
                assert current is not None
                paused.append(current.is_paused)

        async def scenario() -> Dict[str, Any]:
            async with _direct() as client:
                answer = await _put(client, session, file_id, item.data, slowly)
                file: Dict[str, Any] = answer.json()
                return file

        assert asyncio.run(scenario())["received"] == len(item.data)
        assert len(paused) > 3 and not any(paused)

    def test_a_phone_that_vanishes_mid_piece_is_not_an_error(self) -> None:
        messages: List[Dict[str, Any]] = [
            {"type": "http.request", "body": b"half a piece", "more_body": True},
            {"type": "http.disconnect"},
        ]

        async def receive() -> Dict[str, Any]:
            return messages.pop(0)

        request = Request({"type": "http"}, receive)
        with pytest.raises(HTTPException) as refusal:
            asyncio.run(routes._read_bytes(request, ANYONE, 100))
        assert refusal.value.status_code == 408

    def test_a_silent_phone_is_not_an_error_when_the_listener_closes(self) -> None:
        async def silence() -> Dict[str, Any]:
            await asyncio.sleep(30)
            return {}

        async def scenario() -> None:
            request = Request({"type": "http"}, silence)
            reading = asyncio.create_task(routes._read_bytes(request, ANYONE, 100))
            await asyncio.sleep(0.01)
            # What uvicorn does with requests that are still open then.
            reading.cancel()
            await reading

        with pytest.raises(HTTPException) as refusal:
            asyncio.run(scenario())
        assert refusal.value.status_code == 408

    def test_only_four_pieces_are_held_in_memory_at_once(
        self, session: ReceiveSession, phone: Phone
    ) -> None:
        items = [_photo(f"{n}.jpg", n * 25) for n in range(9)]
        files = phone.prepare(*items)
        arriving = most = 0

        async def slowly(sealed: bytes) -> AsyncIterator[bytes]:
            nonlocal arriving, most
            arriving += 1
            most = max(most, arriving)
            await asyncio.sleep(0.02)
            arriving -= 1
            yield sealed

        async def scenario() -> List[httpx.Response]:
            async with _direct() as client:
                return await asyncio.gather(
                    *(
                        _put(client, session, file["id"], item.data, slowly)
                        for file, item in zip(files, items)
                    )
                )

        answers = asyncio.run(scenario())
        assert [a.json()["received"] for a in answers] == [len(i.data) for i in items]
        assert most == 4


def _direct() -> httpx.AsyncClient:
    """Straight to the app without a network, for bodies that arrive slowly."""
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_receive_app()),
        base_url="http://testserver",
    )


async def _put(
    client: httpx.AsyncClient,
    session: ReceiveSession,
    file_id: str,
    piece: bytes,
    send: Callable[[bytes], AsyncIterator[bytes]],
) -> httpx.Response:
    """Send a piece the way the given function hands it out."""
    url = f"/r/files/{file_id}?offset=0"
    ticket = ticket_for(session.token, f"PUT {url}")
    body = send(seal(session.token, piece, ticket))
    return await client.put(url, content=body, headers={"X-Receive-Ticket": ticket})


class TestWhoMaySend:
    def _attempts(self, phone: Phone, file_id: str) -> List[httpx.Response]:
        return [
            phone.client.post("/r/prepare", json={"files": [_photo().listed]}),
            phone.put(file_id, 0, _photo().data),
            phone.client.post(f"/r/files/{file_id}/commit"),
        ]

    def test_another_phone_is_told_nothing(
        self, session: ReceiveSession, phone: Phone, folder: Path
    ) -> None:
        file_id = phone.prepare(_photo())[0]["id"]
        stranger = Phone(session, device_key="b" * 64)
        answers = self._attempts(stranger, file_id)
        answers += [stranger.client.post(f"/r/{end}") for end in ("done", "cancel")]
        assert [answer.status_code for answer in answers] == [404] * 5
        assert len({answer.content for answer in answers}) == 1
        assert _state() is ReceiveState.RECEIVING
        assert _unfinished() == []

    def test_nothing_can_be_sent_before_the_desktop_accepts(self) -> None:
        session = receive_registry_create()
        assert session is not None
        receive_registry_pair(session.token, session.code, KEY, "iPhone")
        receive_registry_request(session.token, KEY, 1, 1000)
        phone = Phone(session)
        answers = self._attempts(phone, "f1")
        assert [answer.status_code for answer in answers] == [409] * 3
        assert answers[0].json()["detail"] == "awaiting_accept"
        # Nor can it be finished, which would look like a transfer.
        assert phone.client.post("/r/done").json()["state"] == "awaiting_accept"
        assert receive_uploads_list(session.id) == []

    def test_a_file_of_an_earlier_session_is_out_of_reach(
        self, session: ReceiveSession, phone: Phone
    ) -> None:
        file_id = phone.prepare(_photo())[0]["id"]
        receive_registry_end(session.id, ReceiveState.STOPPED)
        answers = self._attempts(Phone(_accepted()), file_id)
        assert [answer.status_code for answer in answers] == [200, 404, 404]

    @pytest.mark.parametrize(
        "change",
        [
            {"size": -1},
            {"size": 1.5},
            {"size": 2**53},
            {"fingerprint": "A" * 64},
            {"fingerprint": "../../x"},
            {"modified_ms": "yesterday"},
            {"name": None},
        ],
    )
    def test_a_malformed_list_is_refused(
        self, session: ReceiveSession, phone: Phone, change: Dict[str, object]
    ) -> None:
        listed = {**_photo().listed, **change}
        answer = phone.client.post("/r/prepare", json={"files": [listed]})
        assert answer.status_code == 422
        assert receive_uploads_list(session.id) == []


class TestEnding:
    def test_done_gives_both_screens_the_same_summary(
        self, session: ReceiveSession, phone: Phone, folder: Path
    ) -> None:
        folder.mkdir()
        (folder / "old.jpg").write_bytes(_photo(shade=30).data)
        phone.send(_photo("a.jpg", 10))
        phone.send(_photo("b.jpg", 20))
        phone.send(Item("c.txt", b"text"))
        phone.send(_photo("d.jpg", 30))
        for _ in range(2):
            answer = phone.client.post("/r/done").json()
            assert answer == {
                "state": "completed",
                "saved": 2,
                "duplicates": 1,
                "failed": 1,
            }
        current = receive_registry_current()
        assert current is not None
        shown = receive_util_describe(current)
        assert [(f["name"], f["state"], f["reason"]) for f in shown["files"]] == [
            ("a.jpg", "saved", None),
            ("b.jpg", "saved", None),
            ("c.txt", "failed", "unsupported"),
            ("d.jpg", "duplicate", None),
        ]

    def test_a_file_that_never_arrived_is_in_the_summary(self, phone: Phone) -> None:
        file_id = phone.prepare(_photo("a.jpg", 10))[0]["id"]
        phone.put(file_id, 0, b"half")
        phone.send(_photo("b.jpg", 20))
        assert phone.client.get("/r/status").json()["failed"] == 0
        answer = phone.client.post("/r/done").json()
        assert (answer["state"], answer["saved"], answer["failed"]) == (
            "completed",
            1,
            1,
        )

    def test_a_file_asked_about_at_the_very_end_is_not_added(
        self, session: ReceiveSession, phone: Phone, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def end_meanwhile(session_id: str, fingerprint: str, size: int) -> bool:
            receive_registry_end(session_id, ReceiveState.STOPPED)
            receive_uploads_close(session_id)
            return False

        monkeypatch.setattr(uploads, "receive_library_has", end_meanwhile)
        listed = {"files": [_photo().listed]}
        assert phone.client.post("/r/prepare", json=listed).status_code == 408
        assert receive_uploads_list(session.id) == []
        again = phone.client.post("/r/prepare", json=listed)
        assert (again.status_code, again.json()["detail"]) == (409, "stopped")

    def test_cancel_ends_it_and_refuses_the_rest(
        self, phone: Phone, folder: Path
    ) -> None:
        saved, rest = _photo("a.jpg", 10), _photo("b.jpg", 20)
        phone.send(saved)
        file_id = phone.prepare(rest)[0]["id"]
        phone.put(file_id, 0, rest.data)
        assert phone.client.post("/r/cancel").json()["state"] == "cancelled"
        answer = phone.client.post(f"/r/files/{file_id}/commit")
        assert (answer.status_code, answer.json()["detail"]) == (409, "cancelled")
        assert _contents(folder) == {"a.jpg": saved.data}
        # The first reason stays, whatever the phone says next.
        assert phone.client.post("/r/done").json()["state"] == "cancelled"

    @pytest.mark.parametrize("step", ["receive_storage_write", "receive_storage_save"])
    @pytest.mark.parametrize("number", [errno.ENOSPC, errno.EDQUOT])
    def test_a_full_disk_stops_everything_but_keeps_finished_files(
        self,
        session: ReceiveSession,
        phone: Phone,
        folder: Path,
        monkeypatch: pytest.MonkeyPatch,
        step: str,
        number: int,
    ) -> None:
        saved, rest = _photo("a.jpg", 10), _photo("b.jpg", 20)
        phone.send(saved)
        file_id = phone.prepare(rest)[0]["id"]
        _break(monkeypatch, step, OSError(number, "No space left on device"))
        phone.put(file_id, 0, rest.data)
        phone.client.post(f"/r/files/{file_id}/commit")
        status = phone.client.get("/r/status").json()
        assert (status["state"], status["saved"]) == ("disk_full", 1)
        assert status["failed"] == 1
        assert phone.put(file_id, 0, rest.data).json()["detail"] == "disk_full"
        assert not receive_uploads_are_busy(session.id)
        assert _contents(folder) == {"a.jpg": saved.data}
        assert _unfinished() == []

    def test_a_request_that_overlaps_the_end_writes_nothing(
        self, session: ReceiveSession, phone: Phone, folder: Path
    ) -> None:
        # Let in while the session was going on, but it ended just after.
        complete, partial = _photo("a.jpg", 10), _photo("b.jpg", 20)
        first, second = phone.prepare(complete, partial)
        phone.put(first["id"], 0, complete.data)
        phone.put(second["id"], 0, partial.data[:200])
        receive_registry_end(session.id, ReceiveState.STOPPED)
        receive_uploads_commit(session.id, first["id"])
        late = receive_uploads_write(session.id, second["id"], 200, b"late")
        assert late is not None and late.received == 200
        assert not folder.exists() or _contents(folder) == {}

    def test_the_rest_of_a_piece_is_not_read_once_it_is_over(
        self, session: ReceiveSession, phone: Phone
    ) -> None:
        item = _photo()
        file_id = phone.prepare(item)[0]["id"]
        parts = 0

        async def stopped_halfway(sealed: bytes) -> AsyncIterator[bytes]:
            nonlocal parts
            for start in range(0, len(sealed), 100):
                if start == 200:
                    receive_registry_end(session.id, ReceiveState.STOPPED)
                parts += 1
                yield sealed[start : start + 100]

        async def scenario() -> int:
            async with _direct() as client:
                answer = await _put(
                    client, session, file_id, item.data, stopped_halfway
                )
                return answer.status_code

        assert asyncio.run(scenario()) == 408
        assert parts == 3

    def test_a_new_session_starts_with_an_empty_list(
        self, session: ReceiveSession, phone: Phone, listener: None
    ) -> None:
        phone.send(_photo())
        phone.client.post("/r/done")

        async def scenario() -> None:
            await receive_util_create(lambda: None)
            await receive_server_stop()

        asyncio.run(scenario())
        assert receive_uploads_list(session.id) == []

    def test_closing_deletes_the_unfinished_and_keeps_the_list(
        self, session: ReceiveSession, phone: Phone, folder: Path
    ) -> None:
        receive_cleanup_claim(session.id)
        saved, rest = _photo("a.jpg", 10), _photo("b.jpg", 20)
        phone.send(saved)
        phone.put(phone.prepare(rest)[0]["id"], 0, rest.data[:200])
        receive_registry_end(session.id, ReceiveState.STOPPED)
        receive_uploads_close(session.id)
        assert not (Path(storage.RECEIVE_INCOMING_PATH) / session.id).exists()
        assert _contents(folder) == {"a.jpg": saved.data}
        assert [(f.state, f.reason) for f in receive_uploads_list(session.id)] == [
            ("saved", None),
            ("failed", "interrupted"),
        ]
        receive_uploads_forget_others("next")
        assert receive_uploads_list(session.id) == []


class _Slow:
    """Holds a file at the moment something is done to it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, step: str) -> None:
        self.calls = 0
        self.started = threading.Event()
        self.may_finish = threading.Event()
        self.finished = threading.Event()
        original = getattr(uploads, step)

        def slowly(*args: Any) -> Any:
            self.calls += 1
            self.started.set()
            try:
                assert self.may_finish.wait(10)
                return original(*args)
            finally:
                self.finished.set()

        monkeypatch.setattr(uploads, step, slowly)


@pytest.fixture
def slow_write(monkeypatch: pytest.MonkeyPatch) -> _Slow:
    return _Slow(monkeypatch, "receive_storage_write")


@pytest.fixture
def slow_save(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Slow]:
    slow = _Slow(monkeypatch, "receive_storage_save")
    yield slow
    slow.may_finish.set()
    # After a failed test it would otherwise go on once the folders are put
    # back, and save into the user's real pictures.
    if slow.started.is_set():
        assert slow.finished.wait(10)


class TestWhileWriting:
    def test_a_piece_that_is_sent_again_is_not_written_twice(
        self, session: ReceiveSession, phone: Phone, folder: Path, slow_write: _Slow
    ) -> None:
        item = _photo()
        file_id = phone.prepare(item)[0]["id"]
        writing = threading.Thread(target=phone.put, args=(file_id, 0, item.data))
        writing.start()
        assert slow_write.started.wait(10)

        # The phone lost the connection meanwhile, and tries again.
        again = threading.Thread(
            target=Phone(session).put, args=(file_id, 0, item.data)
        )
        again.start()
        again.join(1)
        assert (again.is_alive(), slow_write.calls) == (False, 1)
        assert receive_uploads_are_busy(session.id)

        slow_write.may_finish.set()
        writing.join()
        assert not receive_uploads_are_busy(session.id)
        assert phone.commit(file_id)["state"] == "saved"
        assert _contents(folder) == {"IMG.jpg": item.data}


def _start_saving(
    phone: Phone, item: Item, slow_save: _Slow
) -> Tuple[str, threading.Thread]:
    """Send a file that is then held. Returns its ID and the thread that saves it."""
    file_id = phone.prepare(item)[0]["id"]
    phone.put(file_id, 0, item.data)
    saving = threading.Thread(target=phone.commit, args=(file_id,))
    saving.start()
    assert slow_save.started.wait(10)
    return file_id, saving


class TestWhileSaving:
    def test_nothing_else_touches_the_file(
        self, session: ReceiveSession, phone: Phone, folder: Path, slow_save: _Slow
    ) -> None:
        item = _photo()
        file_id, saving = _start_saving(phone, item, slow_save)

        other = Phone(session)
        assert other.commit(file_id)["state"] == "saving"
        assert other.put(file_id, 0, b"x").json()["state"] == "saving"
        # Not finished yet, so the phone has to ask again.
        assert other.client.post("/r/done").json()["state"] == "receiving"
        # Forgetting it would let the cleaning delete it halfway.
        receive_uploads_forget_others("next")
        assert receive_uploads_are_busy(session.id)

        slow_save.may_finish.set()
        saving.join()
        assert _contents(folder) == {"IMG.jpg": item.data}
        assert other.client.post("/r/done").json() == {
            "state": "completed",
            "saved": 1,
            "duplicates": 0,
            "failed": 0,
        }

    def test_its_room_is_kept_free_but_not_counted_twice(
        self,
        session: ReceiveSession,
        phone: Phone,
        folder: Path,
        slow_save: _Slow,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        kept_free: List[int] = []

        def free(to_arrive: int, to_save: int) -> int:
            kept_free.append(to_save)
            return 10**9

        monkeypatch.setattr(uploads, "receive_storage_free_bytes", free)
        item = _video(size=1024**2)
        file_id, saving = _start_saving(phone, item, slow_save)
        phone.prepare(_video("next.mp4", 100))

        # It is saved to the end, even if a new session starts meanwhile.
        receive_registry_end(session.id, ReceiveState.STOPPED)
        later = _accepted()
        receive_uploads_close(session.id)
        receive_uploads_forget_others(later.id)
        Phone(later).prepare(_video("later.mp4", 200))

        # On another drive, its copy already takes up the room.
        folder.mkdir()
        (folder / f".{session.id}-{file_id}.part").write_bytes(item.data)
        Phone(later).prepare(_video("last.mp4", 300))
        assert kept_free == [0, 1024**2, 1024**2, 200]

        slow_save.may_finish.set()
        saving.join()

    @pytest.mark.parametrize("is_late", [False, True], ids=["before", "after"])
    @pytest.mark.parametrize("event", ["starts", "ends", "fails"])
    def test_its_room_is_right_if_its_copy_changes_while_the_drive_is_read(
        self,
        session: ReceiveSession,
        phone: Phone,
        folder: Path,
        slow_save: _Slow,
        monkeypatch: pytest.MonkeyPatch,
        event: str,
        is_late: bool,
    ) -> None:
        item = _video(size=1_000_000)
        file_id, saving = _start_saving(phone, item, slow_save)
        part = _unfinished()[0]
        copy = folder / f".{session.id}-{file_id}.part"
        if event != "starts":
            copy.write_bytes(item.data)
        # It gets its name first, and what the phone sent is deleted after that.
        events: Dict[str, List[Callable[[], object]]] = {
            "starts": [lambda: copy.write_bytes(item.data)],
            "ends": [lambda: copy.rename(folder / item.name), part.unlink],
            "fails": [copy.unlink],
        }
        steps = events[event]

        def free(to_arrive: int, to_save: int) -> int:
            if steps and not is_late:
                steps.pop(0)()
            used = sum(path.stat().st_size for path in folder.iterdir())
            if steps and is_late:
                steps.pop(0)()
            return 2_500_000 - used - to_save

        monkeypatch.setattr(uploads, "receive_storage_free_bytes", free)
        monkeypatch.setattr(uploads, "_LOOK_AGAIN_SECONDS", (0.01, 0.01))
        # Its megabyte is either taken or still needed, so 1.5 are left.
        answers = phone.prepare(
            _video("fits.mp4", 1_400_000), _video("no.mp4", 200_000)
        )
        assert [answer["reason"] for answer in answers] == [None, "no_space"]

        slow_save.may_finish.set()
        saving.join()

    def test_nobody_waits_for_room_once_the_session_is_over(
        self,
        session: ReceiveSession,
        phone: Phone,
        slow_save: _Slow,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _, saving = _start_saving(phone, _photo(), slow_save)

        def free(to_arrive: int, to_save: int) -> int:
            receive_registry_end(session.id, ReceiveState.STOPPED)
            return 0

        monkeypatch.setattr(uploads, "receive_storage_free_bytes", free)
        wanted = {"files": [_video("next.mp4").listed]}
        assert phone.client.post("/r/prepare", json=wanted).status_code == 408
        assert [file.name for file in receive_uploads_list(session.id)] == ["IMG.jpg"]

        slow_save.may_finish.set()
        saving.join()

    def test_the_desktop_hears_when_it_is_saved_even_in_a_new_session(
        self, session: ReceiveSession, phone: Phone, slow_save: _Slow
    ) -> None:
        _, saving = _start_saving(phone, _photo(), slow_save)
        assert receive_util_describe(session)["saving_sessions"] == [session.id]

        receive_registry_end(session.id, ReceiveState.STOPPED)
        later = _accepted()
        receive_uploads_forget_others(later.id)
        assert receive_util_describe(later)["saving_sessions"] == [session.id]

        slow_save.may_finish.set()
        saving.join()
        assert receive_util_describe(later)["saving_sessions"] == []

    def test_stop_lets_it_finish_and_deletes_the_rest(
        self, folder: Path, slow_save: _Slow, listener: None
    ) -> None:
        async def scenario() -> str:
            created = await receive_util_create(lambda: None)
            assert created is not None
            receive_registry_pair(created.token, created.code, KEY, "iPhone")
            receive_registry_request(created.token, KEY, 2, 10**6)
            session = receive_registry_answer(created.id, accept=True)
            assert session is not None
            phone = Phone(session)
            saved, rest = _photo("a.jpg", 10), _photo("b.jpg", 20)
            first, second = await asyncio.to_thread(phone.prepare, saved, rest)
            await asyncio.to_thread(phone.put, first["id"], 0, saved.data)
            await asyncio.to_thread(phone.put, second["id"], 0, rest.data)
            saving = asyncio.create_task(
                asyncio.to_thread(receive_uploads_commit, session.id, first["id"])
            )
            await asyncio.to_thread(slow_save.started.wait, 10)

            receive_registry_end(session.id, ReceiveState.STOPPED)
            await asyncio.sleep(0.2)
            assert len(_unfinished()) == 2
            assert receive_server_port() is not None

            slow_save.may_finish.set()
            await saving
            await _until_closed()
            assert _contents(folder) == {"a.jpg": saved.data}
            return session.id

        session_id = asyncio.run(scenario())
        assert not (Path(storage.RECEIVE_INCOMING_PATH) / session_id).exists()
        assert not receive_uploads_are_busy(session_id)

    def test_a_long_save_does_not_let_the_session_expire(
        self,
        monkeypatch: pytest.MonkeyPatch,
        slow_save: _Slow,
        listener: None,
    ) -> None:
        async def scenario() -> ReceiveState:
            created = await receive_util_create(lambda: None)
            assert created is not None
            receive_registry_pair(created.token, created.code, KEY, "iPhone")
            receive_registry_request(created.token, KEY, 1, 10**6)
            session = receive_registry_answer(created.id, accept=True)
            assert session is not None
            phone, item = Phone(session), _photo()
            file = (await asyncio.to_thread(phone.prepare, item))[0]
            await asyncio.to_thread(phone.put, file["id"], 0, item.data)
            monkeypatch.setattr(registry, "_STEP_TIMEOUT", timedelta(seconds=0.2))
            saving = asyncio.create_task(
                asyncio.to_thread(receive_uploads_commit, session.id, file["id"])
            )
            await asyncio.to_thread(slow_save.started.wait, 10)
            await asyncio.sleep(0.6)
            state = _state()
            slow_save.may_finish.set()
            await saving
            await _until_closed()
            return state

        assert asyncio.run(scenario()) is ReceiveState.RECEIVING


@pytest.fixture
def listener(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real listener. An asyncio lock binds to its first loop, so renew both."""
    monkeypatch.setattr(receive_server, "_listener", None)
    monkeypatch.setattr(receive_server, "_lifecycle_lock", asyncio.Lock())
    monkeypatch.setattr(receive_utils, "_orchestration_lock", asyncio.Lock())
    monkeypatch.setattr(receive_utils, "_CHECK_SECONDS", 0.02)
    monkeypatch.setattr(receive_utils, "_GOODBYE_SECONDS", 0.05)


async def _until_closed(timeout: float = 5.0) -> None:
    async with asyncio.timeout(timeout):
        while receive_server_port() is not None:
            await asyncio.sleep(0.02)


async def _drop_halfway(port: int, session: ReceiveSession, file_id: str) -> None:
    """Send part of a piece over a real connection, then vanish."""
    request = f"PUT /r/files/{file_id}?offset=0"
    ticket = ticket_for(session.token, request)
    _, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(
        f"{request} HTTP/1.1\r\nHost: laptop\r\n"
        f"X-Receive-Ticket: {ticket}\r\n"
        "Content-Length: 1000000\r\n\r\nonly a little".encode()
    )
    await writer.drain()
    await asyncio.sleep(0.1)
    writer.transport.abort()
    await asyncio.sleep(0.1)


@pytest.mark.usefixtures("listener")
class TestOverTheNetwork:
    def test_a_whole_transfer(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Covered in test_receive_folder.py.
        monkeypatch.setattr(receive_control, "_refresh_library", lambda state: None)
        items = [_photo("a.jpg", 10), _video("big.mp4", 20 * 1024**2 + 7)]

        async def send(
            client: httpx.AsyncClient, file: Dict[str, Any], item: Item
        ) -> str:
            chunk = 8 * 1024**2
            for offset in range(0, len(item.data), chunk):
                piece = item.data[offset : offset + chunk]
                url = f"/r/files/{file['id']}?offset={offset}"
                assert (await client.put(url, content=piece)).status_code == 200
            answer = await client.post(f"/r/files/{file['id']}/commit")
            state: str = answer.json()["state"]
            return state

        async def scenario() -> Dict[str, Any]:
            app = FastAPI()
            app.include_router(receive_control.router, prefix="/receive")
            desktop = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://localhost"
            )
            created = (await desktop.post("/receive/sessions")).json()["data"]
            session, port = receive_registry_current(), receive_server_port()
            assert session is not None and port is not None
            async with httpx.AsyncClient(
                trust_env=False,
                timeout=30,
                base_url=f"http://127.0.0.1:{port}",
                auth=Sealed(session.token),
            ) as client:
                hello = {"code": created["code"], "device_name": "iPhone"}
                total = sum(len(item.data) for item in items)
                await client.post("/r/hello", json=hello)
                await client.post(
                    "/r/request", json={"file_count": 2, "total_bytes": total}
                )
                await desktop.post(f"/receive/sessions/{created['id']}/accept")
                listed = {"files": [item.listed for item in items]}
                files = (await client.post("/r/prepare", json=listed)).json()["files"]

                await _drop_halfway(port, session, files[1]["id"])
                again = (await client.post("/r/prepare", json=listed)).json()["files"]
                assert again == files

                states = await asyncio.gather(
                    *(send(client, file, item) for file, item in zip(files, items))
                )
                assert states == ["saved", "saved"]
                await client.post("/r/done")
            current = await desktop.get("/receive/sessions/current")
            await desktop.aclose()
            await _until_closed()
            data: Dict[str, Any] = current.json()["data"]
            return data

        data = asyncio.run(scenario())
        assert data["state"] == "completed"
        assert [(f["name"], f["state"], f["received"]) for f in data["files"]] == [
            (item.name, "saved", len(item.data)) for item in items
        ]
        assert _contents(folder) == {item.name: item.data for item in items}
        assert _unfinished() == []

    def test_it_leaves_nothing_in_memory_but_the_result(self, folder: Path) -> None:
        folder.mkdir()
        item = _photo()
        (folder / "old.jpg").write_bytes(item.data)

        async def scenario() -> List[str]:
            created = await receive_util_create(lambda: None)
            assert created is not None
            receive_registry_pair(created.token, created.code, KEY, "iPhone")
            receive_registry_request(created.token, KEY, 1, 10**6)
            session = receive_registry_answer(created.id, accept=True)
            assert session is not None
            phone = Phone(session)
            await asyncio.to_thread(phone.prepare, item)
            assert library._fingerprint.cache_info().currsize == 1
            assert registry._heard.tickets and registry._heard.pages
            await asyncio.to_thread(phone.finish)
            async with asyncio.timeout(5):
                while receive_utils._supervisors:
                    await asyncio.sleep(0.02)
            return [file.state.value for file in receive_uploads_list(session.id)]

        assert asyncio.run(scenario()) == ["duplicate"]
        assert library._fingerprint.cache_info().currsize == 0
        assert library._paths_by_size.cache_info().currsize == 0
        assert registry._heard == registry._Heard()

    def test_a_connection_lost_at_the_very_end_loses_nothing(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def scenario() -> None:
            created = await receive_util_create(lambda: None)
            assert created is not None
            receive_registry_pair(created.token, created.code, KEY, "iPhone")
            receive_registry_request(created.token, KEY, 1, 10**6)
            session = receive_registry_answer(created.id, accept=True)
            assert session is not None
            monkeypatch.setattr(registry, "_STEP_TIMEOUT", timedelta(seconds=0.3))
            # Everything was sent, but the phone never says it is done.
            await asyncio.to_thread(Phone(session).send, _photo())
            await _until_closed()
            await receive_server_stop()

        asyncio.run(scenario())
        current = receive_registry_current()
        assert current is not None and current.state is ReceiveState.EXPIRED
        shown = receive_util_describe(current)["files"]
        assert [(file["name"], file["state"]) for file in shown] == [
            ("IMG.jpg", "saved")
        ]
        assert _contents(folder) == {"IMG.jpg": _photo().data}
