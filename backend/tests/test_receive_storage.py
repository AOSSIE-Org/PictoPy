"""How received files are named, checked and saved."""

import errno
import hashlib
import io
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, NamedTuple, NoReturn, Optional, Set

import pytest
from PIL import Image

from app.receive import storage
from app.receive.storage import (
    receive_storage_check_folder,
    receive_storage_clean_name,
    receive_storage_discard,
    receive_storage_fingerprint,
    receive_storage_free_bytes,
    receive_storage_is_media,
    receive_storage_is_supported,
    receive_storage_matches,
    receive_storage_needed_bytes,
    receive_storage_part,
    receive_storage_save,
    receive_storage_sessions,
    receive_storage_write,
)

SESSION, OTHER, FILE = "a" * 16, "b" * 16, "f" * 16


@pytest.fixture(autouse=True)
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The PictoShare folder, away from the user's real one."""
    monkeypatch.setattr(storage, "RECEIVE_INCOMING_PATH", str(tmp_path / "receiving"))
    pictures = tmp_path / "Pictures"  # Some Linux systems do not have it yet.
    monkeypatch.setattr(storage, "RECEIVE_FOLDER_PATH", str(pictures / "PictoShare"))
    return pictures / "PictoShare"


def _received(data: bytes, file_id: str = FILE, name: str = "IMG.jpg") -> Path:
    """A file that has arrived but is not saved yet."""
    part = receive_storage_part(SESSION, file_id, name)
    receive_storage_write(part, 0, data)
    return part


def _save(
    data: bytes,
    name: str = "IMG.jpg",
    file_id: str = FILE,
    modified_at: Optional[float] = None,
    unusable: Optional[Set[str]] = None,
) -> str:
    return receive_storage_save(
        _received(data, file_id, name),
        name,
        len(data),
        receive_storage_fingerprint(io.BytesIO(data)),
        modified_at,
        unusable or set(),
    )


def _contents(folder: Path) -> Dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def _keep_open(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Windows refuses to delete a file that another program has open."""
    unlink = os.unlink

    def refuse(path: str, **kwargs: int) -> None:
        if os.path.basename(path) in names:
            raise PermissionError(errno.EACCES, "In use")
        unlink(path, **kwargs)

    monkeypatch.setattr(os, "unlink", refuse)


class TestNames:
    @pytest.mark.parametrize(
        ("given", "kept"),
        [
            ("IMG_0001.JPG", "IMG_0001.JPG"),
            ("📷 Été 2026.jpg", "📷 Été 2026.jpg"),
            # An accent sent as a separate character, as Macs and iPhones do.
            ("e\u0301te\u0301.jpg", "\u00e9t\u00e9.jpg"),
            ("../../../etc/photo.jpg", "photo.jpg"),
            ("..\\..\\Windows\\photo.jpg", "photo.jpg"),
            ("/etc/photo.jpg", "photo.jpg"),
            ("C:photo.jpg", "C_photo.jpg"),
            ('a<b>c:d"e|f?g*h.jpg', "a_b_c_d_e_f_g_h.jpg"),
            ("CON.jpg", "_CON.jpg"),
            ("com1.backup.jpg", "_com1.backup.jpg"),
            ("nul .jpg", "_nul .jpg"),
            ("Console.jpg", "Console.jpg"),
            (".hidden.jpg", "hidden.jpg"),
            ("photo.jpg. .", "photo.jpg"),
            ("line\nbreak\x00.jpg", "line break_.jpg"),
            ("Screenshot at 10.04\u202fAM.png", "Screenshot at 10.04 AM.png"),
            ("safe\u202egpj.png", "safe_gpj.png"),
        ],
    )
    def test_a_name_is_kept_as_far_as_every_system_allows(
        self, folder: Path, given: str, kept: str
    ) -> None:
        assert receive_storage_clean_name(given) == kept
        # What this system really makes of it, not just what we expect.
        assert _save(b"photo", kept) == kept
        assert _contents(folder) == {kept: b"photo"}

    @pytest.mark.parametrize("letter", ["x", "é", "📷"])
    def test_a_long_name_is_cut_but_keeps_its_extension(
        self, folder: Path, letter: str
    ) -> None:
        name = receive_storage_clean_name(letter * 300 + ".jpg")
        assert name.strip(letter) == ".jpg"
        assert 120 < len(name.encode("utf-8")) <= 150
        assert _save(b"photo", name) == name

    @pytest.mark.parametrize(
        "name", ["", "..", "../", ".jpg", "a.exe", "jpg", "a.jpg/"]
    )
    def test_a_name_without_a_known_extension_is_not_supported(self, name: str) -> None:
        assert not receive_storage_is_supported(receive_storage_clean_name(name))

    @pytest.mark.parametrize("name", ["a.jpg", "A.JPEG", "b.MOV", "c.mp4"])
    def test_photos_and_videos_are_supported(self, name: str) -> None:
        assert receive_storage_is_supported(name)


class TestWriting:
    def test_pieces_are_put_together(self) -> None:
        part = _received(b"one ")
        receive_storage_write(part, 4, b"two")
        assert part.read_bytes() == b"one two"

    def test_starting_over_drops_what_was_there(self) -> None:
        part = _received(b"something long")
        receive_storage_write(part, 0, b"short")
        assert part.read_bytes() == b"short"

    def test_only_the_exact_file_matches(self) -> None:
        part = _received(b"photo")
        # The phone makes it the same way, so this may never change by itself.
        fingerprint = hashlib.sha256(hashlib.sha256(b"photo").digest()).hexdigest()
        assert receive_storage_matches(part, 5, fingerprint)
        assert not receive_storage_matches(part, 4, fingerprint)
        assert not receive_storage_matches(part, 5, "0" * 64)

    def test_a_long_file_is_hashed_block_by_block(self) -> None:
        block = 8 * 1024**2
        data = bytes(range(256)) * (block // 256) * 2 + b"the end"
        hashes = [
            hashlib.sha256(data[at : at + block]).digest()
            for at in (0, block, 2 * block)
        ]
        assert (
            receive_storage_fingerprint(io.BytesIO(data))
            == hashlib.sha256(b"".join(hashes)).hexdigest()
        )


class TestContent:
    @pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP", "GIF", "TIFF", "BMP"])
    def test_real_photos_are_accepted(self, kind: str) -> None:
        data = io.BytesIO()
        Image.new("RGB", (4, 4)).save(data, kind)
        assert receive_storage_is_media(
            _received(data.getvalue(), name=f"a.{kind.lower()}")
        )

    @pytest.mark.parametrize(
        ("name", "start"),
        [
            ("a.mp4", b"\0\0\0\x18ftypmp42"),
            ("a.MOV", b"\0\0\0\x08wide\0\0\0\0mdat"),
            ("a.webm", b"\x1a\x45\xdf\xa3\x01\0\0\0"),
        ],
    )
    def test_real_videos_are_accepted(self, name: str, start: bytes) -> None:
        assert receive_storage_is_media(_received(start, name=name))

    def test_a_photo_that_comes_with_another_inside_is_accepted(self) -> None:
        """As new phones make them, with a second picture for bright screens."""
        data, photo = io.BytesIO(), Image.new("RGB", (4, 4))
        photo.save(data, "MPO", save_all=True, append_images=[photo.copy()])
        assert receive_storage_is_media(_received(data.getvalue(), name="a.jpg"))

    @pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
    def test_one_with_too_many_pixels_is_told_apart(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = io.BytesIO()
        Image.new("RGB", (30, 30)).save(data, "JPEG")
        part = _received(data.getvalue())
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 450)
        assert receive_storage_is_media(part)
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 449)
        with pytest.raises(Image.DecompressionBombError):
            receive_storage_is_media(part)

    @pytest.mark.parametrize("kind", ["EPS", "PPM", "ICO", "PDF"])
    def test_other_formats_do_not_pass_for_a_photo(self, kind: str) -> None:
        """To show PostScript, Pillow starts a program that can do more."""
        data = io.BytesIO()
        Image.new("RGB", (16, 16)).save(data, kind)
        for name in ("a.jpg", "a.tiff"):
            assert not receive_storage_is_media(_received(data.getvalue(), name=name))

    @pytest.mark.parametrize("name", ["a.jpg", "a.png", "a.mp4", "a.webm"])
    @pytest.mark.parametrize("data", [b"<html>not a photo</html>", b"MZ", b""])
    def test_anything_else_is_refused(self, name: str, data: bytes) -> None:
        assert not receive_storage_is_media(_received(data, name=name))


class TestSaving:
    def test_the_file_moves_out_of_the_temporary_folder(self, folder: Path) -> None:
        part = _received(b"photo")
        assert _save(b"photo") == "IMG.jpg"
        assert _contents(folder) == {"IMG.jpg": b"photo"}
        assert not part.exists()

    def test_the_same_name_never_replaces_a_file(self, folder: Path) -> None:
        assert [_save(data) for data in (b"1", b"2", b"3")] == [
            "IMG.jpg",
            "IMG (1).jpg",
            "IMG (2).jpg",
        ]
        assert sorted(_contents(folder).values()) == [b"1", b"2", b"3"]

    def test_hundreds_with_one_name_do_not_slow_it_down(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An iPhone calls every photo that is taken for a website image.jpg."""
        folder.mkdir(parents=True)
        for name in ("IMG.jpg", *(f"img ({n}).JPG" for n in range(1, 300))):
            (folder / name).write_bytes(b"old")
        tried: List[str] = []
        move = storage._move_without_replacing

        def count(source: Path, target: Path) -> None:
            tried.append(target.name)
            move(source, target)

        monkeypatch.setattr(storage, "_move_without_replacing", count)
        assert _save(b"new") == "IMG (300).jpg"
        assert tried == ["IMG.jpg", "IMG (300).jpg"]

    def test_a_folder_that_refuses_to_be_listed_works_as_well(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(path: Path) -> NoReturn:
            raise PermissionError(errno.EACCES, "Permission denied")

        _save(b"1")
        with monkeypatch.context() as patch:
            patch.setattr(os, "listdir", refuse)
            assert _save(b"2") == "IMG (1).jpg"
        assert sorted(_contents(folder).values()) == [b"1", b"2"]

    def test_names_that_differ_only_in_case_are_both_kept(self, folder: Path) -> None:
        # One file on Windows and most Macs, two on Linux.
        _save(b"1", "IMG.jpg")
        _save(b"2", "img.JPG")
        assert sorted(_contents(folder).values()) == [b"1", b"2"]

    def test_a_folder_with_that_name_is_left_alone(self, folder: Path) -> None:
        (folder / "IMG.jpg").mkdir(parents=True)
        assert _save(b"photo") == "IMG (1).jpg"
        assert (folder / "IMG.jpg").is_dir()

    def test_a_name_the_library_ignores_is_skipped(self, folder: Path) -> None:
        # Nothing has these names any more, but the library still skips them.
        names = ("IMG.jpg", "IMG (1).jpg")
        ignored = {os.path.normcase(os.path.abspath(folder / name)) for name in names}
        assert _save(b"photo", unusable=ignored) == "IMG (2).jpg"
        assert _save(b"other", "other.jpg", unusable=ignored) == "other.jpg"

    def test_many_files_with_one_name_at_the_same_moment(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        before = len(_contents(folder))
        with ThreadPoolExecutor(8) as pool:
            names = list(
                pool.map(lambda n: _save(b"%d" % n, file_id=f"f{n}"), range(24))
            )
        assert len(set(names)) == 24
        contents = _contents(folder)
        assert len(contents) == before + 24
        assert [contents[name] for name in names] == [b"%d" % n for n in range(24)]

    @pytest.mark.skipif(sys.platform == "win32", reason="Windows renames instead")
    def test_a_drive_without_hard_links_never_replaces_a_file_either(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def no_links(source: Path, target: Path) -> NoReturn:
            raise OSError(errno.ENOTSUP, "Operation not supported")

        monkeypatch.setattr(os, "link", no_links)
        assert [_save(b"1"), _save(b"2")] == ["IMG.jpg", "IMG (1).jpg"]
        assert _contents(folder) == {"IMG.jpg": b"1", "IMG (1).jpg": b"2"}
        self.test_many_files_with_one_name_at_the_same_moment(folder)

    def test_the_date_from_the_phone_is_kept(self, folder: Path) -> None:
        _save(b"photo", modified_at=1_600_000_000.5)
        assert (folder / "IMG.jpg").stat().st_mtime == pytest.approx(
            1_600_000_000.5, abs=2
        )

    def test_a_drive_that_cannot_store_the_date_still_gets_the_file(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def no_dates(*args: object) -> NoReturn:
            raise PermissionError(errno.EPERM, "Operation not permitted")

        monkeypatch.setattr(os, "utime", no_dates)
        _save(b"photo", modified_at=1_600_000_000)
        assert _contents(folder) == {"IMG.jpg": b"photo"}

    def test_a_file_is_flushed_before_it_gets_its_name(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: List[tuple[str, bool]] = []
        flush = storage._flush

        def record(path: Path, flags: int) -> None:
            seen.append((path.name, (folder / "IMG.jpg").exists()))
            flush(path, flags)

        monkeypatch.setattr(storage, "_flush", record)
        _save(b"photo")
        assert seen[0] == (f"{FILE}.jpg", False)
        # Then the name itself, which Windows takes care of.
        assert seen[1:] == ([] if sys.platform == "win32" else [("PictoShare", True)])

    @pytest.mark.skipif(sys.platform != "darwin", reason="Only macOS has this command")
    def test_a_drive_without_a_full_flush_gets_a_normal_one(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tried: List[int] = []
        flushed: List[int] = []

        def no_full_flush(descriptor: int, command: int) -> NoReturn:
            tried.append(descriptor)
            raise OSError(errno.ENOTSUP, "Operation not supported")

        monkeypatch.setattr("fcntl.fcntl", no_full_flush)
        monkeypatch.setattr(os, "fsync", flushed.append)
        _save(b"photo")
        assert len(flushed) == 2 and tried == flushed

    def test_a_drive_that_cannot_flush_a_folder_still_gets_the_file(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        flush = storage._flush

        def files_only(path: Path, flags: int) -> None:
            if path == folder:
                raise OSError(errno.EINVAL, "Invalid argument")
            flush(path, flags)

        monkeypatch.setattr(storage, "_flush", files_only)
        assert _save(b"photo") == "IMG.jpg"

    def test_nothing_stays_open(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # A Mac allows 256 open files, and a transfer can have thousands.
        opened: List[int] = []
        open_file = os.open

        def record(path: Path, flags: int) -> int:
            opened.append(open_file(path, flags))
            return opened[-1]

        monkeypatch.setattr(os, "open", record)
        _save(b"photo")
        assert opened
        for descriptor in opened:
            with pytest.raises(OSError):
                os.fstat(descriptor)

    def test_a_temporary_file_in_use_does_not_matter(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _keep_open(monkeypatch, f"{FILE}.jpg")
        assert _save(b"photo") == "IMG.jpg"
        assert _contents(folder) == {"IMG.jpg": b"photo"}


class TestAnotherDrive:
    """The PictoShare folder is on a different drive from the temporary one."""

    @pytest.fixture(autouse=True)
    def other_drive(self, monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
        move = storage._move_without_replacing

        def between_drives(source: Path, target: Path) -> None:
            if source.parent != target.parent:
                raise OSError(errno.EXDEV, "Cross-device link")
            move(source, target)

        monkeypatch.setattr(storage, "_move_without_replacing", between_drives)

    def test_the_file_is_copied_and_nothing_is_replaced(self, folder: Path) -> None:
        assert [_save(b"1", modified_at=1_600_000_000), _save(b"2")] == [
            "IMG.jpg",
            "IMG (1).jpg",
        ]
        assert _contents(folder) == {"IMG.jpg": b"1", "IMG (1).jpg": b"2"}
        assert (folder / "IMG.jpg").stat().st_mtime == pytest.approx(
            1_600_000_000, abs=2
        )
        assert not receive_storage_part(SESSION, FILE, "IMG.jpg").exists()

    def test_a_name_the_library_ignores_is_skipped(self, folder: Path) -> None:
        ignored = {os.path.normcase(os.path.abspath(folder / "IMG.jpg"))}
        assert _save(b"photo", unusable=ignored) == "IMG (1).jpg"

    def test_the_copy_has_a_name_the_library_ignores(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: List[str] = []
        copy = shutil.copy2

        def record(source: Path, target: Path) -> None:
            copy(source, target)
            seen.extend(path.name for path in folder.iterdir())

        monkeypatch.setattr(shutil, "copy2", record)
        _save(b"photo")
        assert seen == [f".{SESSION}-{FILE}.part"]
        assert not receive_storage_is_supported(seen[0])

    def test_the_copy_is_flushed_while_the_original_is_still_there(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: List[tuple[str, bool]] = []
        flush = storage._flush

        def record(path: Path, flags: int) -> None:
            part = receive_storage_part(SESSION, FILE, "IMG.jpg")
            seen.append((path.name, part.exists()))
            flush(path, flags)

        monkeypatch.setattr(storage, "_flush", record)
        _save(b"photo")
        assert (f".{SESSION}-{FILE}.part", True) in seen

    def test_a_temporary_file_in_use_does_not_matter(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _keep_open(monkeypatch, f"{FILE}.jpg")
        assert _save(b"photo") == "IMG.jpg"
        assert _contents(folder) == {"IMG.jpg": b"photo"}

    def test_room_that_its_copy_takes_up_is_not_needed_again(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = b"x" * 1024**2
        part = _received(data)
        needed = [receive_storage_needed_bytes(part, len(data))]

        def watch(owner: object, step: str) -> None:
            original = getattr(owner, step)

            def watched(*args: object) -> None:
                original(*args)
                needed.append(receive_storage_needed_bytes(part, len(data)))

            monkeypatch.setattr(owner, step, watched)

        watch(shutil, "copy2")
        # By then it has its final name.
        watch(storage, "_flush_folder")
        _save(data)
        assert needed == [len(data), 0, 0]

    @pytest.mark.parametrize(
        ("platform", "needed"), [("darwin", 0), ("linux", 0), ("win32", 700)]
    )
    def test_room_that_is_set_aside_for_its_copy_counts_as_taken(
        self, monkeypatch: pytest.MonkeyPatch, platform: str, needed: int
    ) -> None:
        class Copy(NamedTuple):
            st_size: int
            st_blocks: int

        part = _received(b"photo")
        monkeypatch.setattr(storage.sys, "platform", platform)
        monkeypatch.setattr(Path, "stat", lambda path, **_: Copy(300, st_blocks=2))
        assert receive_storage_needed_bytes(part, 1000) == needed

    @pytest.mark.parametrize("damage", ["cut short", "drive full"])
    def test_a_bad_copy_is_deleted_and_the_original_stays(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch, damage: str
    ) -> None:
        def bad_copy(source: Path, target: Path) -> None:
            target.write_bytes(b"pho")
            if damage == "drive full":
                raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(shutil, "copy2", bad_copy)
        with pytest.raises(OSError):
            _save(b"photo")
        assert _contents(folder) == {}
        part = receive_storage_part(SESSION, FILE, "IMG.jpg")
        assert part.read_bytes() == b"photo"


class TestCheckingTheFolder:
    def test_it_is_made_and_nothing_stays_in_it(self, folder: Path) -> None:
        receive_storage_check_folder(SESSION)
        assert _contents(folder) == {}

    def test_what_is_already_in_it_stays(self, folder: Path) -> None:
        _save(b"photo")
        receive_storage_check_folder(SESSION)
        assert _contents(folder) == {"IMG.jpg": b"photo"}

    def test_a_file_where_the_folder_should_be_is_reported(self, folder: Path) -> None:
        folder.parent.mkdir()
        folder.write_bytes(b"the user's")
        with pytest.raises(OSError, match="cannot save files in .*PictoShare"):
            receive_storage_check_folder(SESSION)
        assert folder.read_bytes() == b"the user's"

    def test_a_folder_that_refuses_new_files_is_reported(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(path: Path) -> NoReturn:
            raise PermissionError(errno.EACCES, "Permission denied")

        monkeypatch.setattr(Path, "touch", refuse)
        with pytest.raises(OSError, match=r"PictoShare \(Permission denied\)"):
            receive_storage_check_folder(SESSION)

    def test_what_cannot_be_deleted_yet_is_found_by_the_cleaning(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def in_use(path: Path) -> NoReturn:
            raise PermissionError(errno.EACCES, "In use by a virus scanner")

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", in_use)
            receive_storage_check_folder(SESSION)
        assert receive_storage_sessions() == {SESSION}
        receive_storage_discard(SESSION)
        assert _contents(folder) == {}


class _Usage(NamedTuple):
    free: int


class TestSpace:
    def test_the_fuller_drive_counts_and_a_reserve_is_kept(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def usage(path: Path) -> _Usage:
            return _Usage(6 * 1024**3 if path == folder else 9 * 1024**3)

        class Drive(NamedTuple):
            st_dev: int

        def drive(path: Path) -> Drive:
            return Drive(st_dev=int(path == folder))

        gigabyte = 1024**3
        monkeypatch.setattr(shutil, "disk_usage", usage)
        # On one drive, a file that has arrived takes no more space.
        assert receive_storage_free_bytes(0, 4 * gigabyte) == 8 * gigabyte
        assert receive_storage_free_bytes(4 * gigabyte, 0) == 4 * gigabyte

        folder.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(Path, "mkdir", lambda path, **_: None)
        monkeypatch.setattr(Path, "stat", drive)
        assert receive_storage_free_bytes(0, 0) == 5 * gigabyte
        assert receive_storage_free_bytes(0, 4 * gigabyte) == gigabyte
        assert receive_storage_free_bytes(8 * gigabyte, 0) == 0

    def test_it_works_before_the_folders_exist(self, folder: Path) -> None:
        assert receive_storage_free_bytes(0, 0) < shutil.disk_usage(folder).total


class TestDiscarding:
    def test_only_that_session_is_deleted(self, folder: Path) -> None:
        mine = _received(b"photo")
        other = receive_storage_part(OTHER, FILE, "IMG.jpg")
        receive_storage_write(other, 0, b"other")
        _save(b"saved", file_id="e" * 16)
        copies = [folder / f".{owner}-{FILE}.part" for owner in (SESSION, OTHER)]
        for copy in copies:
            copy.write_bytes(b"half")
        # From a crash while the listener was starting.
        (mine.parent / "tmp").mkdir()
        (mine.parent / "tmp" / "key.pem").write_bytes(b"key")
        receive_storage_discard(SESSION)
        assert list(mine.parent.iterdir()) == []
        assert other.read_bytes() == b"other"
        assert _contents(folder) == {"IMG.jpg": b"saved", copies[1].name: b"half"}

    def test_nothing_to_delete_is_fine(self) -> None:
        receive_storage_discard(SESSION)

    def test_one_file_that_is_in_use_does_not_keep_the_others(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        folder.mkdir(parents=True)
        files: Dict[str, List[Path]] = {}
        for digit in "01234":
            copy = folder / f".{SESSION}-{digit * 16}.part"
            copy.write_bytes(b"half")
            files[digit] = [_received(b"photo", digit * 16), copy]
        in_use = files.pop("1")
        _keep_open(monkeypatch, *(path.name for path in in_use))
        receive_storage_discard(SESSION)
        assert all(path.exists() for path in in_use)
        assert not any(path.exists() for pair in files.values() for path in pair)


class TestFindingSessions:
    def test_only_what_is_ours_is_found(self, folder: Path, tmp_path: Path) -> None:
        assert receive_storage_sessions() == set()
        _received(b"photo")
        folder.mkdir(parents=True)
        (folder / f".{OTHER}-{FILE}.part").write_bytes(b"half")
        for name in ("IMG.jpg", ".hidden.part", f"{OTHER}-{FILE}.part", ".DS_Store"):
            (folder / name).write_bytes(b"the user's")
            (tmp_path / "receiving" / name).write_bytes(b"not a session")
        assert receive_storage_sessions() == {SESSION, OTHER}
