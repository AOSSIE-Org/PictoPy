"""Cleaning up after sessions, with other PictoPy processes that really stop."""

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import BinaryIO, Callable, Iterator, List, NoReturn

import pytest

from app.receive import cleanup, registry, storage, uploads
from app.receive import server as receive_server
from app.receive.cleanup import (
    receive_cleanup_claim,
    receive_cleanup_leftovers,
    receive_cleanup_release,
)
from app.receive.registry import (
    ReceiveCaller,
    ReceiveSession,
    ReceiveState,
    receive_registry_answer,
    receive_registry_current,
    receive_registry_end,
    receive_registry_for_phone,
    receive_registry_pair,
    receive_registry_request,
)
from app.receive.server import receive_server_port
from app.receive.storage import (
    receive_storage_folder,
    receive_storage_part,
    receive_storage_write,
)
from app.utils import receive as receive_utils
from app.utils.receive import receive_util_close, receive_util_create

KEY = "c" * 64
MINE, THEIRS, FILE = "a" * 16, "b" * 16, "f" * 16


@pytest.fixture(autouse=True)
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """The PictoShare folder, away from the user's real one."""
    monkeypatch.setattr(cleanup, "_held", {})
    monkeypatch.setattr(registry, "_session", None)
    monkeypatch.setattr(uploads, "_files", {})
    monkeypatch.setattr(storage, "RECEIVE_INCOMING_PATH", str(tmp_path / "receiving"))
    monkeypatch.setattr(storage, "RECEIVE_FOLDER_PATH", str(tmp_path / "PictoShare"))
    (tmp_path / "PictoShare").mkdir()
    yield tmp_path / "PictoShare"
    for file in cleanup._held.values():
        file.close()


def _leave_files(session_id: str, folder: Path) -> List[Path]:
    """Half a photo, half a video and half a copy from another drive."""
    photo = receive_storage_part(session_id, FILE, "a.jpg")
    video = receive_storage_part(session_id, "e" * 16, "b.mp4")
    for part in (photo, video):
        receive_storage_write(part, 0, b"half")
    copy = folder / f".{session_id}-{FILE}.part"
    copy.write_bytes(b"half")
    return [photo, video, copy]


def other_pictopy() -> None:
    """Runs in a process of its own: claims a folder and waits to be stopped."""
    incoming, share, session_id, with_helper = sys.argv[1:]
    storage.RECEIVE_INCOMING_PATH, storage.RECEIVE_FOLDER_PATH = incoming, share
    receive_cleanup_claim(session_id)
    helper = 0
    if with_helper:
        if sys.platform == "win32":
            sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
            helper = subprocess.Popen(sleep, close_fds=False).pid
        else:
            # Like the workers that index photos, which start as a copy of us.
            helper = os.fork()
            if helper == 0:
                os.close(sys.stdout.fileno())
                time.sleep(60)
    print(helper, flush=True)
    time.sleep(60)


class OtherPictoPy:
    def __init__(self, session_id: str, with_helper: bool) -> None:
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "from tests.test_receive_cleanup import other_pictopy; other_pictopy()",
                storage.RECEIVE_INCOMING_PATH,
                storage.RECEIVE_FOLDER_PATH,
                session_id,
                "helper" if with_helper else "",
            ],
            cwd=Path(__file__).parent.parent,
            stdout=subprocess.PIPE,
        )
        assert self.process.stdout is not None
        self.helper = int(self.process.stdout.readline())

    def crash(self) -> None:
        self.process.kill()
        self.process.wait()


StartOther = Callable[..., OtherPictoPy]


@pytest.fixture
def start_other() -> Iterator[StartOther]:
    started: List[OtherPictoPy] = []

    def start(session_id: str, with_helper: bool = False) -> OtherPictoPy:
        started.append(OtherPictoPy(session_id, with_helper))
        return started[-1]

    yield start
    for other in started:
        other.crash()
        assert other.process.stdout is not None
        other.process.stdout.close()
        if other.helper:
            os.kill(other.helper, signal.SIGTERM)


class TestLeftovers:
    def test_everything_of_a_stopped_session_is_deleted(
        self, folder: Path, tmp_path: Path
    ) -> None:
        left = _leave_files(MINE, folder)
        saved = folder / "IMG.jpg"
        saved.write_bytes(b"the user's photo")
        receive_cleanup_leftovers()
        assert not any(path.exists() for path in left)
        assert list((tmp_path / "receiving").iterdir()) == []
        assert [path.name for path in folder.iterdir()] == ["IMG.jpg"]
        assert saved.read_bytes() == b"the user's photo"

    def test_a_copy_is_found_even_without_its_folder(self, folder: Path) -> None:
        # As when the drive with PictoShare was unplugged during the last cleaning.
        copy = folder / f".{MINE}-{FILE}.part"
        copy.write_bytes(b"half")
        receive_cleanup_leftovers()
        assert list(folder.iterdir()) == []
        assert not receive_storage_folder(MINE).exists()

    def test_nothing_is_created_when_there_is_nothing_to_clean(
        self, folder: Path, tmp_path: Path
    ) -> None:
        folder.rmdir()
        receive_cleanup_leftovers()
        assert list(tmp_path.iterdir()) == []

    def test_our_own_session_is_left_alone(self, folder: Path) -> None:
        receive_cleanup_claim(MINE)
        files = _leave_files(MINE, folder)
        for _ in range(2):
            receive_cleanup_leftovers()
        assert all(path.exists() for path in files)
        receive_cleanup_release(MINE)
        assert not any(path.exists() for path in files)
        assert not receive_storage_folder(MINE).exists()

    def test_cleaning_that_is_cut_off_continues_the_next_time(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        left = _leave_files(MINE, folder) + _leave_files(THEIRS, folder)
        discard = cleanup.receive_storage_discard

        def cut_off(session_id: str) -> NoReturn:
            left[0].unlink()
            raise KeyboardInterrupt

        monkeypatch.setattr(cleanup, "receive_storage_discard", cut_off)
        with pytest.raises(KeyboardInterrupt):
            receive_cleanup_leftovers()
        monkeypatch.setattr(cleanup, "receive_storage_discard", discard)
        receive_cleanup_leftovers()
        assert not any(path.exists() for path in left)

    def test_a_folder_that_cannot_be_locked_does_not_stop_pictopy(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        left = _leave_files(MINE, folder)

        def refuse(file: BinaryIO) -> NoReturn:
            raise PermissionError("no locks on this drive")

        monkeypatch.setattr(cleanup, "_lock_file", refuse)
        receive_cleanup_leftovers()
        assert all(path.exists() for path in left)


class TestOtherProcesses:
    def test_a_running_transfer_is_left_alone_until_it_crashes(
        self, folder: Path, start_other: StartOther
    ) -> None:
        other = start_other(THEIRS)
        files = _leave_files(THEIRS, folder)
        stale = _leave_files(MINE, folder)
        for _ in range(2):
            receive_cleanup_leftovers()
        assert all(path.exists() for path in files)
        assert not any(path.exists() for path in stale)

        other.crash()
        receive_cleanup_leftovers()
        assert not any(path.exists() for path in files)
        assert not receive_storage_folder(THEIRS).exists()

    def test_a_helper_that_survives_the_crash_does_not_hold_the_folder(
        self, folder: Path, start_other: StartOther
    ) -> None:
        other = start_other(THEIRS, with_helper=True)
        files = _leave_files(THEIRS, folder)
        other.crash()
        # Raises if the helper is gone, which would make this test pointless.
        if sys.platform != "win32":
            os.kill(other.helper, 0)
        receive_cleanup_leftovers()
        assert not any(path.exists() for path in files)


def try_to_take() -> None:
    """Runs in a process of its own: says whether a folder could be taken over."""
    storage.RECEIVE_INCOMING_PATH, session_id = sys.argv[1:]
    try:
        cleanup._take(session_id)
        print("taken")
    except OSError:
        print("in use")


class TestClaiming:
    @pytest.mark.parametrize("how", ["leftover", "own session"])
    def test_a_folder_cannot_be_taken_over_while_it_is_being_deleted(
        self, monkeypatch: pytest.MonkeyPatch, how: str
    ) -> None:
        answers: List[str] = []
        unlink = Path.unlink

        def try_from_outside(session_id: str) -> None:
            answers.append(
                subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        "from tests.test_receive_cleanup import try_to_take;"
                        "try_to_take()",
                        storage.RECEIVE_INCOMING_PATH,
                        session_id,
                    ],
                    cwd=Path(__file__).parent.parent,
                    stdout=subprocess.PIPE,
                    text=True,
                ).stdout.strip()
            )

        def delete_lock(path: Path) -> None:
            try_from_outside(MINE)
            unlink(path)

        monkeypatch.setattr(cleanup, "receive_storage_discard", try_from_outside)
        # Windows has to let go of the lock first, or it could not be deleted.
        if sys.platform != "win32":
            monkeypatch.setattr(Path, "unlink", delete_lock)
        if how == "leftover":
            receive_storage_folder(MINE).mkdir(parents=True)
            receive_cleanup_leftovers()
        else:
            receive_cleanup_claim(MINE)
            receive_cleanup_release(MINE)
        assert set(answers) == {"in use"}
        assert not receive_storage_folder(MINE).exists()

    @pytest.mark.parametrize("moment", ["before opening", "before locking"])
    def test_a_new_folder_that_another_pictopy_cleans_away_is_made_again(
        self, monkeypatch: pytest.MonkeyPatch, moment: str
    ) -> None:
        if moment == "before locking" and sys.platform == "win32":
            pytest.skip("Windows does not delete a file that is open")
        interrupted: List[str] = []
        lock_file, mkdir = cleanup._lock_file, Path.mkdir

        def clean_away() -> None:
            if not interrupted and receive_storage_folder(MINE).exists():
                interrupted.append(moment)
                shutil.rmtree(receive_storage_folder(MINE))

        def slow_mkdir(
            path: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False
        ) -> None:
            mkdir(path, mode, parents, exist_ok)
            clean_away()

        def slow_lock(file: BinaryIO) -> None:
            clean_away()
            lock_file(file)

        if moment == "before opening":
            monkeypatch.setattr(Path, "mkdir", slow_mkdir)
        else:
            monkeypatch.setattr(cleanup, "_lock_file", slow_lock)
        receive_cleanup_claim(MINE)
        claimed = storage.receive_storage_folder(MINE)
        assert interrupted == [moment]
        assert (claimed / "lock").exists()
        held = cleanup._held[MINE]
        assert os.path.samestat(os.fstat(held.fileno()), os.stat(claimed / "lock"))

    def test_a_folder_that_cannot_be_made_is_reported(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(cleanup, "_CLAIM_WAIT_SECONDS", 0)
        (tmp_path / "receiving").write_bytes(b"a file where the folder should be")
        with pytest.raises(OSError):
            receive_cleanup_claim(MINE)
        assert cleanup._held == {}


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """An asyncio lock binds to the first loop that awaits it, so renew both."""
    monkeypatch.setattr(receive_server, "_listener", None)
    monkeypatch.setattr(receive_server, "_lifecycle_lock", asyncio.Lock())
    monkeypatch.setattr(receive_utils, "_orchestration_lock", asyncio.Lock())
    monkeypatch.setattr(receive_utils, "_CHECK_SECONDS", 0.02)
    monkeypatch.setattr(receive_utils, "_GOODBYE_SECONDS", 0.05)


async def _receiving() -> ReceiveSession:
    created = await receive_util_create(lambda: None)
    assert created is not None
    receive_registry_pair(created.token, created.code, KEY, "iPhone")
    receive_registry_request(created.token, KEY, 2, 1000)
    session = receive_registry_answer(created.id, accept=True)
    assert session is not None
    return session


@pytest.mark.usefixtures("quick")
class TestSessions:
    def test_cleaning_comes_before_the_qr_code(
        self, folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        left = _leave_files(MINE, folder)
        start = receive_utils.receive_server_start
        found_at_start: List[bool] = []

        async def record() -> int:
            found_at_start.extend(path.exists() for path in left)
            return await start()

        monkeypatch.setattr(receive_utils, "receive_server_start", record)

        async def scenario() -> None:
            session = await receive_util_create(lambda: None)
            assert session is not None
            own = receive_storage_folder(session.id)
            assert [path.name for path in own.iterdir()] == ["lock"]
            await receive_util_close()

        asyncio.run(scenario())
        assert found_at_start == [False] * 3
        assert list((tmp_path / "receiving").iterdir()) == []

    @pytest.mark.parametrize(
        "state",
        [
            ReceiveState.COMPLETED,
            ReceiveState.STOPPED,
            ReceiveState.CANCELLED,
            ReceiveState.DISK_FULL,
            ReceiveState.EXPIRED,
        ],
    )
    def test_however_a_session_ends_nothing_is_left(
        self, folder: Path, tmp_path: Path, state: ReceiveState
    ) -> None:
        async def scenario() -> None:
            session = await _receiving()
            _leave_files(session.id, folder)
            receive_registry_end(session.id, state)
            async with asyncio.timeout(5):
                while receive_server_port() is not None:
                    await asyncio.sleep(0.02)

        asyncio.run(scenario())
        assert list((tmp_path / "receiving").iterdir()) == []
        assert list(folder.iterdir()) == []
        assert cleanup._held == {}

    def test_a_replaced_session_does_not_wait_for_the_new_one(
        self, tmp_path: Path
    ) -> None:
        async def scenario() -> None:
            await receive_util_create(lambda: None)
            session = await receive_util_create(lambda: None)
            assert session is not None
            await asyncio.sleep(0.2)
            assert list((tmp_path / "receiving").iterdir()) == [
                receive_storage_folder(session.id)
            ]
            await receive_util_close()

        asyncio.run(scenario())

    @pytest.mark.parametrize(("minutes", "goes_on"), [(9, True), (11, False)])
    def test_waking_up_after_the_laptop_slept(
        self,
        folder: Path,
        monkeypatch: pytest.MonkeyPatch,
        minutes: int,
        goes_on: bool,
    ) -> None:
        async def scenario() -> None:
            session = await _receiving()
            files = _leave_files(session.id, folder)
            later = registry._now() + timedelta(minutes=minutes)
            monkeypatch.setattr(registry, "_now", lambda: later)
            await asyncio.sleep(0.3)
            assert [path.exists() for path in files] == [goes_on] * 3
            assert (receive_server_port() is not None) is goes_on
            caller = ReceiveCaller(session.token, KEY, "1" * 16, is_repeat=False)
            phone = receive_registry_for_phone(caller)
            assert phone is not None
            assert phone.state.value == ("receiving" if goes_on else "expired")
            await receive_util_close()

        asyncio.run(scenario())

    def test_a_leftover_that_cannot_be_deleted_stays_apart(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stuck = _leave_files(MINE, folder)[0]
        unlink = os.unlink

        def in_use(path: str, **kwargs: int) -> None:
            if os.path.basename(path) == stuck.name:
                raise PermissionError("in use by another program")
            unlink(path, **kwargs)

        async def scenario() -> None:
            with monkeypatch.context() as patch:
                patch.setattr(os, "unlink", in_use)
                session = await receive_util_create(lambda: None)
            assert session is not None
            own = receive_storage_folder(session.id)
            assert stuck.exists() and stuck.parent != own
            assert [path.name for path in own.iterdir()] == ["lock"]
            await receive_util_close()
            # The other program let go of it.
            await receive_util_create(lambda: None)
            assert not stuck.exists()
            await receive_util_close()

        asyncio.run(scenario())

    def test_a_session_that_cannot_start_leaves_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def no_port() -> NoReturn:
            raise OSError("no free port")

        monkeypatch.setattr(receive_utils, "receive_server_start", no_port)
        with pytest.raises(OSError, match="no free port"):
            asyncio.run(receive_util_create(lambda: None))
        assert list((tmp_path / "receiving").iterdir()) == []


@pytest.mark.usefixtures("quick")
class TestQuitting:
    def test_it_hangs_up_and_cleans(
        self, folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Quitting cannot count on the check that runs every second.
        monkeypatch.setattr(receive_utils, "_CHECK_SECONDS", 60)

        async def scenario() -> None:
            session = await _receiving()
            # Lets that check start its long wait.
            await asyncio.sleep(0.01)
            _leave_files(session.id, folder)
            await receive_util_close()
            assert receive_server_port() is None
            assert list((tmp_path / "receiving").iterdir()) == []
            assert list(folder.iterdir()) == []

        asyncio.run(scenario())
        session = receive_registry_current()
        assert session is not None and session.state is ReceiveState.STOPPED

    def test_it_does_not_wait_for_a_long_save(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(receive_utils, "_QUIT_SECONDS", 0.1)
        monkeypatch.setattr(receive_utils, "receive_uploads_are_busy", lambda _: True)

        async def scenario() -> List[Path]:
            session = await _receiving()
            files = _leave_files(session.id, folder)
            async with asyncio.timeout(3):
                await receive_util_close()
            return files

        files = asyncio.run(scenario())
        # The file being saved is not pulled away. The next start cleans up.
        assert all(path.exists() for path in files)

    def test_it_works_when_nothing_was_ever_received(self, tmp_path: Path) -> None:
        asyncio.run(receive_util_close())
        assert not (tmp_path / "receiving").exists()
