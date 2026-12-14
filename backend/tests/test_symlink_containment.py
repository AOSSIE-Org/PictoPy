import os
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
