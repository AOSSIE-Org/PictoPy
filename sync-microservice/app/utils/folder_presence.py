import json
import os
import plistlib
import re
import subprocess
import sys
import threading
import time
from functools import lru_cache
from typing import Callable, Dict, List, Optional, TypedDict

from app.config.settings import FOLDER_VOLUMES_PATH
from app.logging.setup_logging import get_sync_logger

logger = get_sync_logger(__name__)

# Watcher threads read and replace the volumes file independently.
_volumes_lock = threading.RLock()

SAVE_ATTEMPTS = 10
SAVE_RETRY_DELAY = 0.05

ReadVolumeId = Callable[[str], Optional[str]]


class FolderVolume(TypedDict):
    """The volume a folder was on when it was last reachable."""

    root: str
    id: str


def _read_windows_volume_id(root: str) -> Optional[str]:
    # The low half is the volume serial number, on every Python version.
    return f"{os.stat(root).st_dev & 0xFFFFFFFF:08x}"


def _read_macos_volume_id(root: str) -> Optional[str]:
    # df first, because diskutil does not accept paths such as /Users.
    usage = subprocess.run(
        ["df", "-P", root], capture_output=True, text=True, timeout=10, check=True
    )
    device = usage.stdout.splitlines()[-1].split()[0]
    info = subprocess.run(
        ["diskutil", "info", "-plist", device],
        capture_output=True,
        timeout=10,
        check=True,
    )
    return plistlib.loads(info.stdout).get("VolumeUUID")


def _read_linux_volume_id(root: str) -> Optional[str]:
    if root == "/":
        return "/"  # the running system's own volume cannot be swapped
    source = fstype = ""
    with open("/proc/self/mountinfo", encoding="utf-8") as file:
        for line in file:
            mount, _, filesystem = line.partition(" - ")
            # Spaces and a few other characters are octal-escaped.
            mount_point = re.sub(
                r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), mount.split()[4]
            )
            if mount_point == root:  # the last match is the one on top
                fstype, source = filesystem.split()[:2]
    if not source:
        return None
    if not source.startswith("/dev/"):
        return f"{fstype}:{source}"  # a network share is named by its source
    # Device names such as /dev/sdb1 are reused, so look up the filesystem UUID.
    uuid_dir = "/dev/disk/by-uuid"
    device = os.path.realpath(source)
    for uuid in os.listdir(uuid_dir):
        if os.path.realpath(os.path.join(uuid_dir, uuid)) == device:
            return uuid
    return None


def _read_volume_id(root: str) -> Optional[str]:
    """
    Return a lasting ID for the volume mounted at root.

    None means there is no such volume right now, or that it cannot be told apart
    from another one mounted at the same place.
    """
    if not os.path.ismount(root):
        return None
    try:
        if sys.platform == "win32":
            return _read_windows_volume_id(root)
        if sys.platform == "darwin":
            return _read_macos_volume_id(root)
        return _read_linux_volume_id(root)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
        logger.debug(f"Could not identify the volume at {root}: {e}")
        return None


def _find_volume_root(path: str) -> str:
    """Return the mount point of the volume that holds the given path."""
    current = os.path.realpath(path)
    while not os.path.ismount(current):
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return current


def _is_on_windows_system_drive(path: str) -> bool:
    system_drive = os.environ.get("SystemDrive", "").lower()
    drive = os.path.splitdrive(os.path.abspath(path))[0].lower()
    return sys.platform == "win32" and drive != "" and drive == system_drive


def _load_volumes() -> Dict[str, FolderVolume]:
    try:
        with _volumes_lock, open(FOLDER_VOLUMES_PATH, encoding="utf-8") as file:
            volumes = json.load(file)
        return {
            path: {"root": volume["root"], "id": volume["id"]}
            for path, volume in volumes.items()
        }
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as e:
        logger.warning(f"Could not read folder volumes: {e}")
        return {}


def folder_util_record_volumes(folder_paths: List[str]) -> None:
    """
    Remember which volume each reachable folder is on.

    Args:
        folder_paths: Every folder in the library; others are forgotten
    """
    with _volumes_lock:
        _update_volumes(folder_paths)


def _update_volumes(folder_paths: List[str]) -> None:
    read_volume_id = lru_cache(maxsize=None)(_read_volume_id)
    known = _load_volumes()
    volumes: Dict[str, FolderVolume] = {}
    for path in folder_paths:
        volume = known.get(path)
        # An empty mount point or another disk at the same place can make the
        # path exist, so a record only changes while its own volume is there.
        if os.path.isdir(path) and (
            volume is None or read_volume_id(volume["root"]) == volume["id"]
        ):
            root = _find_volume_root(path)
            volume_id = read_volume_id(root)
            if volume_id is not None:
                volume = {"root": root, "id": volume_id}
        if volume is not None:
            volumes[path] = volume

    if volumes == known:
        return
    try:
        temporary_path = f"{FOLDER_VOLUMES_PATH}.tmp"
        with open(temporary_path, "w", encoding="utf-8") as file:
            json.dump(volumes, file, indent=2)
        _replace_with_retry(temporary_path, FOLDER_VOLUMES_PATH)
    except OSError as e:
        logger.warning(f"Could not save folder volumes: {e}")


def _replace_with_retry(source: str, destination: str) -> None:
    # Windows refuses while another program, such as a virus scanner, is reading
    # the destination.
    for _ in range(SAVE_ATTEMPTS - 1):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            time.sleep(SAVE_RETRY_DELAY)
    os.replace(source, destination)


def _is_volume_present(
    path: str, volumes: Dict[str, FolderVolume], read_volume_id: ReadVolumeId
) -> bool:
    """Check that the volume the folder was last seen on is mounted right now."""
    volume = volumes.get(path)
    if volume is None:
        # Never seen on disk by this version. Only the system drive is certain.
        return _is_on_windows_system_drive(path)
    return read_volume_id(volume["root"]) == volume["id"]


def _is_missing(path: str) -> bool:
    """Check that nothing exists at the path; an unreadable path is not missing."""
    try:
        os.lstat(path)
        return False
    except FileNotFoundError:
        return True
    except OSError:
        return False


def folder_util_is_same_or_inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def folder_util_find_deleted(folder_paths: List[str]) -> List[str]:
    """
    Return the folders that are confirmed deleted rather than unreachable.

    Removing a folder also drops the tags and faces of everything inside it, so
    anything uncertain counts as not deleted: a permission error, a volume that
    is missing or was swapped, or a subfolder on such a volume.

    Subfolders of a returned folder are left out, as they go with it.

    Args:
        folder_paths: Every folder in the library
    """
    missing = [path for path in folder_paths if _is_missing(path)]
    if not missing:
        return []

    read_volume_id = lru_cache(maxsize=None)(_read_volume_id)
    volumes = _load_volumes()
    deleted = [
        folder
        for folder in missing
        # Without a record, a missing parent could be a link to an absent drive.
        if (folder in volumes or os.path.isdir(os.path.dirname(folder)))
        and all(
            _is_volume_present(path, volumes, read_volume_id)
            for path in folder_paths
            if folder_util_is_same_or_inside(path, folder)
        )
    ]
    return [
        folder
        for folder in deleted
        if not any(
            folder != other and folder_util_is_same_or_inside(folder, other)
            for other in deleted
        )
    ]
