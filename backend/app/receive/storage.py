"""
Everything the receive server does to the disk.

A file is written where the library never looks, checked, and only then given
its name in the PictoShare folder, so half a photo can never appear there.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import itertools
import os
import re
import shutil
import sys
import threading
import unicodedata
from pathlib import Path
from typing import BinaryIO, Iterator, Optional, Set, Tuple

from PIL import Image

from app.config.settings import (
    RECEIVE_BLOCK_BYTES,
    RECEIVE_FOLDER_PATH,
    RECEIVE_INCOMING_PATH,
    SUPPORTED_IMAGE_EXTENSIONS,
    SUPPORTED_VIDEO_EXTENSIONS,
)
from app.logging.setup_logging import get_logger

if sys.platform == "darwin":
    import fcntl

logger = get_logger(__name__)

# Left free after a transfer, so receiving never fills the computer completely.
_RESERVED_BYTES = 1024**3

# Together they leave room for the folder within the 260 characters Windows allows.
_MAX_STEM_BYTES = 130
_MAX_EXTENSION_BYTES = 20

# Windows refuses these whatever the extension, and also refuses the characters
# below. Applied on every system, so the folder can be copied between them.
_RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"]
    + [f"{port}{number}" for port in ("COM", "LPT") for number in "123456789¹²³"]
)
_FORBIDDEN_CHARACTERS = frozenset('<>:"|?*')

# Deleting goes by these, so it can never hit a file that is not ours.
_SESSION_ID = re.compile(r"[0-9a-f]{16}")
_COPY_NAME = re.compile(r"\.([0-9a-f]{16})-[0-9a-f]{16}\.part")

# What a photo may contain, whatever its name says. Pillow opens more, and
# starts another program for some of it, such as PostScript.
_PHOTO_FORMATS = ("JPEG", "PNG", "GIF", "BMP", "TIFF", "WEBP")

# The first box of an MP4 or MOV file, and the first bytes of a WebM file.
_MP4_BOXES = frozenset([b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide", b"pnot"])
_WEBM_HEADER = b"\x1a\x45\xdf\xa3"

# Several files are saved at once, and may all want the same name.
_rename_lock = threading.Lock()


def receive_storage_clean_name(name: str) -> str:
    """
    A name every system accepts, with no way out of the folder.

    Close to what the phone sent, because it is what the user will look for.
    """
    base = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    spaced = "".join(" " if c.isspace() else c for c in base)
    safe = "".join(
        c if c.isprintable() and c not in _FORBIDDEN_CHARACTERS else "_" for c in spaced
    )
    stem, extension = os.path.splitext(safe.strip(". "))
    if stem.split(".")[0].rstrip().upper() in _RESERVED_NAMES:
        stem = f"_{stem}"
    return _shorten(stem, _MAX_STEM_BYTES) + _shorten(extension, _MAX_EXTENSION_BYTES)


def _shorten(text: str, limit: int) -> str:
    """Cut to a number of bytes without leaving half a character."""
    return text.encode("utf-8")[:limit].decode("utf-8", "ignore")


def receive_storage_is_supported(name: str) -> bool:
    extension = os.path.splitext(name)[1].lower()
    return extension in SUPPORTED_IMAGE_EXTENSIONS | SUPPORTED_VIDEO_EXTENSIONS


def receive_storage_folder(session_id: str) -> Path:
    """The temporary folder of one session."""
    return Path(RECEIVE_INCOMING_PATH) / session_id


def receive_storage_lock(session_id: str) -> Path:
    """The file that shows whether a session's folder is in use."""
    return receive_storage_folder(session_id) / "lock"


def receive_storage_part(session_id: str, file_id: str, name: str) -> Path:
    """Where a file is collected. Its extension is what the photo check reads."""
    extension = os.path.splitext(name)[1].lower()
    return receive_storage_folder(session_id) / f"{file_id}{extension}"


def _copy_path(session_id: str, file_id: str) -> Path:
    """A name in PictoShare that the library ignores and the cleaning finds."""
    return Path(RECEIVE_FOLDER_PATH) / f".{session_id}-{file_id}.part"


def receive_storage_check_folder(session_id: str) -> None:
    """Make the PictoShare folder, and find out whether it can be written to."""
    probe = _copy_path(session_id, "0" * 16)
    try:
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.touch()
    except OSError as error:
        raise OSError(
            f"PictoPy cannot save files in {probe.parent} ({error.strerror})"
        ) from error
    # A virus scanner may hold it for a moment. The cleaning deletes it then.
    with contextlib.suppress(OSError):
        probe.unlink()


def receive_storage_free_bytes(to_arrive: int, to_save: int) -> int:
    """
    How much more may be received, going by the fuller of the drives involved.

    On a drive of its own, PictoShare needs room for a file until it is saved,
    even if all of it has arrived.
    """
    incoming, final = Path(RECEIVE_INCOMING_PATH), Path(RECEIVE_FOLDER_PATH)
    for folder in (incoming, final):
        folder.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(incoming).free - to_arrive
    if incoming.stat().st_dev != final.stat().st_dev:
        free = min(free, shutil.disk_usage(final).free - to_save)
    return free - _RESERVED_BYTES


def receive_storage_needed_bytes(part: Path, size: int) -> int:
    """
    How much more room PictoShare needs for a file that is being saved.

    On a drive of its own, the copy of the file already takes up some of that.
    """
    if not part.exists():
        # Already in place. Only the new name has yet to be made permanent.
        return 0
    try:
        copy = _copy_path(part.parent.name, part.stem).stat()
    except OSError:
        return size
    # macOS sets all of the room aside at the start, and the size does not show it.
    taken = copy.st_size if sys.platform == "win32" else copy.st_blocks * 512
    return max(0, size - taken)


def receive_storage_write(part: Path, offset: int, data: bytes) -> None:
    part.parent.mkdir(parents=True, exist_ok=True)
    # Starting over also drops whatever an earlier try left behind.
    with open(part, "r+b" if offset else "wb") as file:
        file.seek(offset)
        file.write(data)


def receive_storage_fingerprint(file: BinaryIO) -> str:
    """
    The SHA-256 of the SHA-256 of every block, exactly as the phone makes it.

    A browser can only hash what it has in memory, which a long video is not.
    """
    fingerprint = hashlib.sha256()
    while block := file.read(RECEIVE_BLOCK_BYTES):
        fingerprint.update(hashlib.sha256(block).digest())
    return fingerprint.hexdigest()


def receive_storage_matches(path: Path, size: int, fingerprint: str) -> bool:
    """Whether the file on the disk is exactly the one the phone described."""
    if path.stat().st_size != size:
        return False
    with open(path, "rb") as file:
        return receive_storage_fingerprint(file) == fingerprint


def _is_photo(part: Path) -> bool:
    try:
        with Image.open(part, formats=_PHOTO_FORMATS) as photo:
            photo.verify()
        return True
    except Image.DecompressionBombError:
        raise
    except Exception:
        return False


def receive_storage_is_media(part: Path) -> bool:
    """
    Whether the content is what the name promises.

    Raises Pillow's DecompressionBombError for a photo with so many pixels that
    the library could not open it.
    """
    if part.suffix in SUPPORTED_IMAGE_EXTENSIONS:
        return _is_photo(part)
    with open(part, "rb") as file:
        start = file.read(8)
    return start.startswith(_WEBM_HEADER) or start[4:8] in _MP4_BOXES


def receive_storage_save(
    part: Path,
    name: str,
    size: int,
    fingerprint: str,
    modified_at: Optional[float],
    unusable: Set[str],
) -> str:
    """
    Move a checked file into the PictoShare folder and return its final name.

    Once this returns, the file survives a power cut. It never gets one of the
    unusable paths, even if nothing is there.
    """
    if modified_at is not None:
        # The library dates a video by this. Not every drive can store it.
        with contextlib.suppress(OSError):
            os.utime(part, (modified_at, modified_at))
    _flush_file(part)

    folder = Path(RECEIVE_FOLDER_PATH)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        final = _place(part, folder, name, unusable)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        final = _place_from_other_drive(part, folder, name, size, fingerprint, unusable)
    _flush_folder(folder)
    return final


def receive_storage_saved_files() -> Iterator[Tuple[str, int]]:
    """The photos and videos in the PictoShare folder, with their sizes."""
    with contextlib.suppress(OSError), os.scandir(RECEIVE_FOLDER_PATH) as entries:
        for entry in entries:
            if receive_storage_is_supported(entry.name) and entry.is_file():
                yield entry.path, entry.stat().st_size


def _copies() -> Iterator[Tuple[str, Path]]:
    """Copies from another drive that were never finished, with their session."""
    try:
        names = os.listdir(RECEIVE_FOLDER_PATH)
    except OSError:
        return
    for name in names:
        if match := _COPY_NAME.fullmatch(name):
            yield match[1], Path(RECEIVE_FOLDER_PATH) / name


def receive_storage_sessions() -> Set[str]:
    """Every session with unfinished files on the disk."""
    sessions = {session_id for session_id, _ in _copies()}
    with contextlib.suppress(OSError):
        sessions.update(
            filter(_SESSION_ID.fullmatch, os.listdir(RECEIVE_INCOMING_PATH))
        )
    return sessions


def receive_storage_discard(session_id: str) -> None:
    """Delete everything a session left unfinished, apart from its lock."""
    for owner, copy in _copies():
        if owner == session_id:
            with contextlib.suppress(OSError):
                copy.unlink()
    for path in receive_storage_folder(session_id).glob("*"):
        if path == receive_storage_lock(session_id):
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError as error:
            # One file that is in use must not keep the others.
            logger.warning(f"Could not delete an unfinished file yet: {error}")


def _names(name: str) -> Iterator[str]:
    """The name itself, then "name (1)", "name (2)" and so on."""
    yield name
    stem, extension = os.path.splitext(name)
    for number in itertools.count(1):
        yield f"{stem} ({number}){extension}"


def _place(source: Path, folder: Path, name: str, unusable: Set[str]) -> str:
    """Move a file to the first free name, without ever replacing another file."""
    names = _names(name)
    taken: Set[str] = set()
    while True:
        candidate = next(names)
        if candidate.lower() in taken:
            continue
        # Written the way the library compares paths.
        if os.path.normcase(os.path.abspath(folder / candidate)) in unusable:
            continue
        try:
            _move_without_replacing(source, folder / candidate)
            return candidate
        except FileExistsError:
            # Hundreds can have this name, and trying them all on the disk would
            # take longer with every one. Some folders refuse to be listed.
            with contextlib.suppress(OSError):
                taken = taken or {other.lower() for other in os.listdir(folder)}


def _move_without_replacing(source: Path, target: Path) -> None:
    # Only Windows refuses to rename onto an existing file. A hard link refuses
    # everywhere else, and also appears complete or not at all.
    if sys.platform == "win32":
        os.rename(source, target)
        return
    try:
        os.link(source, target)
    except OSError as error:
        if error.errno in (errno.EEXIST, errno.EXDEV):
            raise
        # USB sticks and some network drives have no hard links.
        with _rename_lock:
            if os.path.lexists(target):
                raise FileExistsError(
                    errno.EEXIST, "File exists", str(target)
                ) from error
            os.rename(source, target)
        return
    # The file is safely in place, so failing here must not look like a failure.
    with contextlib.suppress(OSError):
        os.unlink(source)


def _place_from_other_drive(
    part: Path,
    folder: Path,
    name: str,
    size: int,
    fingerprint: str,
    unusable: Set[str],
) -> str:
    """Copy across under a temporary name, check it again, then move."""
    copy = _copy_path(session_id=part.parent.name, file_id=part.stem)
    try:
        shutil.copy2(part, copy)
        if not receive_storage_matches(copy, size, fingerprint):
            raise OSError(errno.EIO, "The copy does not match", str(copy))
        _flush_file(copy)
        final = _place(copy, folder, name, unusable)
    finally:
        with contextlib.suppress(OSError):
            copy.unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        part.unlink()
    return final


def _flush_file(path: Path) -> None:
    # Windows only flushes a file that is open for writing.
    _flush(path, os.O_RDWR)


def _flush_folder(folder: Path) -> None:
    """Make the new name itself permanent. Windows does this on its own."""
    if sys.platform != "win32":
        # The file is already in place, and some drives cannot do this.
        with contextlib.suppress(OSError):
            _flush(folder, os.O_RDONLY)


def _flush(path: Path, flags: int) -> None:
    descriptor = os.open(path, flags)
    try:
        if sys.platform == "darwin":
            # On macOS fsync stops at the drive's own memory, which a power cut
            # empties. Drives that lack this command still get the fsync.
            try:
                fcntl.fcntl(descriptor, fcntl.F_FULLFSYNC)
                return
            except OSError:
                pass
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
