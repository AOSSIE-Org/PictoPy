import json
import os
from typing import Dict, List, Optional

from app.config.settings import FOLDER_VOLUMES_PATH
from app.logging.setup_logging import get_sync_logger

logger = get_sync_logger(__name__)

# A Windows path starts with its drive, so a reachable parent already proves the
# drive is there. Elsewhere an unmounted drive can leave an empty directory
# behind, so the volume has to be remembered while the folder is still present.
PATHS_NAME_THEIR_VOLUME = os.name == "nt"


def _load_volumes() -> Dict[str, str]:
    try:
        with open(FOLDER_VOLUMES_PATH, encoding="utf-8") as file:
            volumes = json.load(file)
        return volumes if isinstance(volumes, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        logger.warning(f"Could not read folder volumes: {e}")
        return {}


def _find_volume_root(path: str) -> str:
    """Return the mount point of the volume that holds the given path."""
    current = os.path.realpath(path)
    while not os.path.ismount(current):
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return current


def _is_volume_available(volume_root: str) -> bool:
    return os.path.ismount(volume_root) and os.path.isdir(volume_root)


def folder_util_record_volumes(folder_paths: List[str]) -> None:
    """
    Remember which volume each reachable folder is on.

    Args:
        folder_paths: Every folder in the library; others are forgotten
    """
    known = _load_volumes()
    volumes: Dict[str, str] = {}
    for path in folder_paths:
        volume = known.get(path)
        # While its volume is unmounted, an empty mount point looks like a folder
        # on the parent volume, so keep what was recorded before.
        if os.path.isdir(path) and (volume is None or _is_volume_available(volume)):
            volume = _find_volume_root(path)
        if volume is not None:
            volumes[path] = volume

    if volumes == known:
        return
    try:
        temporary_path = f"{FOLDER_VOLUMES_PATH}.tmp"
        with open(temporary_path, "w", encoding="utf-8") as file:
            json.dump(volumes, file, indent=2)
        os.replace(temporary_path, FOLDER_VOLUMES_PATH)
    except OSError as e:
        logger.warning(f"Could not save folder volumes: {e}")


def folder_util_is_deleted(
    folder_path: str, volumes: Optional[Dict[str, str]] = None
) -> bool:
    """
    Check whether a folder is confirmed gone rather than temporarily unreachable.

    Removing a folder also drops its tags and faces, so anything uncertain, such
    as a permission error or an unplugged drive, counts as not deleted.
    """
    try:
        os.lstat(folder_path)
        return False
    except FileNotFoundError:
        pass
    except OSError:
        return False

    if not os.path.isdir(os.path.dirname(os.path.abspath(folder_path))):
        return False

    volume = (_load_volumes() if volumes is None else volumes).get(folder_path)
    if volume is None:
        return PATHS_NAME_THEIR_VOLUME
    return _is_volume_available(volume)


def folder_util_find_deleted(folder_paths: List[str]) -> List[str]:
    """Return the paths that are confirmed to be deleted from disk."""
    volumes = _load_volumes()
    return [path for path in folder_paths if folder_util_is_deleted(path, volumes)]
