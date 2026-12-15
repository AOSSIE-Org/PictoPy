import os
from pathlib import Path
from unittest.mock import patch

import pytest

from app.utils.images import image_util_get_images_from_folder
from app.utils.videos import video_util_get_videos_from_folder


@pytest.mark.parametrize("recursive", [True, False])
def test_image_scanner_blocks_escaping_symlink(tmp_path, recursive):
    watched = tmp_path / "watched"
    outside = tmp_path / "outside"
    watched.mkdir()
    outside.mkdir()

    inside_img = watched / "inside.jpg"
    outside_img = outside / "secret.jpg"
    inside_img.write_bytes(b"img")
    outside_img.write_bytes(b"secret")

    os.symlink(outside_img, watched / "escaped.jpg")

    with patch("app.utils.images.image_util_is_valid_image", return_value=True):
        result = image_util_get_images_from_folder(str(watched), recursive=recursive)

    assert result == [str(inside_img.resolve())]


@pytest.mark.parametrize("recursive", [True, False])
def test_video_scanner_blocks_escaping_symlink(tmp_path, recursive):
    watched = tmp_path / "watched"
    outside = tmp_path / "outside"
    watched.mkdir()
    outside.mkdir()

    inside_vid = watched / "inside.mp4"
    outside_vid = outside / "secret.mp4"
    inside_vid.write_bytes(b"vid")
    outside_vid.write_bytes(b"secret")

    os.symlink(outside_vid, watched / "escaped.mp4")

    with patch("app.utils.videos.video_util_is_valid_video", return_value=True):
        result = video_util_get_videos_from_folder(str(watched), recursive=recursive)

    assert result == [str(inside_vid.resolve())]


@pytest.mark.parametrize("recursive", [True, False])
def test_scanners_preserve_aliased_watched_root(
    tmp_path: Path, recursive: bool
) -> None:
    real_root = tmp_path / "real"
    alias_root = tmp_path / "alias"
    real_root.mkdir()
    os.symlink(real_root, alias_root)

    (real_root / "photo.jpg").write_bytes(b"img")
    (real_root / "clip.mp4").write_bytes(b"vid")

    with patch(
        "app.utils.images.image_util_is_valid_image",
        side_effect=lambda p: p.endswith(".jpg"),
    ):
        img_result = image_util_get_images_from_folder(
            str(alias_root), recursive=recursive
        )

    with patch(
        "app.utils.videos.video_util_is_valid_video",
        side_effect=lambda p: p.endswith(".mp4"),
    ):
        vid_result = video_util_get_videos_from_folder(
            str(alias_root), recursive=recursive
        )

    assert img_result == [str(alias_root / "photo.jpg")]
    assert vid_result == [str(alias_root / "clip.mp4")]
