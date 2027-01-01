"""Tests for image_util_find_folder_id_for_image."""

import os
from unittest.mock import patch

from app.utils.images import image_util_find_folder_id_for_image


def test_returns_none_for_unmatched_absolute_path() -> None:
    folder_map = {"/photos/vacation": "folder-1"}
    result = image_util_find_folder_id_for_image(
        "/other/unmatched/dir/photo.jpg", folder_map
    )
    assert result is None


def test_returns_none_for_empty_folder_map_with_absolute_path() -> None:
    result = image_util_find_folder_id_for_image("/a/b/c/photo.jpg", {})
    assert result is None


def test_returns_most_specific_ancestor_folder_id() -> None:
    folder_map = {
        "/photos": "root-folder",
        "/photos/vacation": "vacation-folder",
    }
    result = image_util_find_folder_id_for_image(
        "/photos/vacation/2026/beach.jpg", folder_map
    )
    assert result == "vacation-folder"


def test_returns_root_folder_id_when_root_is_mapped() -> None:
    folder_map = {"/": "fs-root"}
    result = image_util_find_folder_id_for_image("/unlisted/photo.jpg", folder_map)
    assert result == "fs-root"


def test_stops_when_dirname_reaches_fixed_point() -> None:
    # Simulate Windows-style root where os.path.dirname("C:\\") == "C:\\"
    def fake_dirname(path: str) -> str:
        if path in ("C:\\", ""):
            return path
        if "\\" in path:
            parent, _, _ = path.rpartition("\\")
            return parent if parent != "C:" else "C:\\"
        return ""

    with patch.object(os.path, "dirname", side_effect=fake_dirname):
        result = image_util_find_folder_id_for_image(
            "C:\\unmatched\\dir\\photo.jpg", {"D:\\photos": "folder-d"}
        )

    assert result is None


def test_returns_none_for_unmatched_relative_path() -> None:
    result = image_util_find_folder_id_for_image(
        "relative/dir/photo.jpg", {"/photos": "folder-1"}
    )
    assert result is None
