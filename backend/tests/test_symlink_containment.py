import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Iterator
from unittest.mock import patch

import pytest

from app.database.folders import db_create_folders_table
from app.database.images import (
    db_bulk_insert_images,
    db_create_images_table,
    db_get_all_images,
    db_get_unembedded_images,
)
from app.database.semantic_labels import db_create_semantic_labels_table
from app.database.videos import (
    db_bulk_insert_videos,
    db_create_videos_table,
    db_get_all_videos,
)
from app.database.yolo_mapping import db_create_YOLO_classes_table
from app.utils.images import (
    image_util_get_images_from_folder,
    image_util_remove_obsolete_images,
)
from app.utils.videos import (
    video_util_get_videos_from_folder,
    video_util_remove_obsolete_videos,
)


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


@pytest.mark.parametrize("recursive", [True, False])
def test_scanners_include_in_tree_symlink(tmp_path: Path, recursive: bool) -> None:
    watched = tmp_path / "watched"
    watched.mkdir()

    target_img = watched / "photo.jpg"
    target_vid = watched / "clip.mp4"
    target_img.write_bytes(b"img")
    target_vid.write_bytes(b"vid")

    link_img = watched / "link_photo.jpg"
    link_vid = watched / "link_clip.mp4"
    os.symlink(target_img, link_img)
    os.symlink(target_vid, link_vid)

    with patch(
        "app.utils.images.image_util_is_valid_image",
        side_effect=lambda p: os.path.exists(p) and p.endswith(".jpg"),
    ):
        img_result = image_util_get_images_from_folder(
            str(watched), recursive=recursive
        )

    with patch(
        "app.utils.videos.video_util_is_valid_video",
        side_effect=lambda p: os.path.exists(p) and p.endswith(".mp4"),
    ):
        vid_result = video_util_get_videos_from_folder(
            str(watched), recursive=recursive
        )

    assert sorted(img_result) == sorted([str(target_img), str(link_img)])
    assert sorted(vid_result) == sorted([str(target_vid), str(link_vid)])


@pytest.mark.parametrize("recursive", [True, False])
def test_scanners_handle_broken_symlink_cleanly(
    tmp_path: Path, recursive: bool
) -> None:
    watched = tmp_path / "watched"
    watched.mkdir()

    valid_img = watched / "valid.jpg"
    valid_vid = watched / "valid.mp4"
    valid_img.write_bytes(b"img")
    valid_vid.write_bytes(b"vid")

    os.symlink(watched / "missing.jpg", watched / "broken.jpg")
    os.symlink(watched / "missing.mp4", watched / "broken.mp4")

    with patch(
        "app.utils.images.image_util_is_valid_image",
        side_effect=lambda p: os.path.exists(p) and p.endswith(".jpg"),
    ):
        img_result = image_util_get_images_from_folder(
            str(watched), recursive=recursive
        )

    with patch(
        "app.utils.videos.video_util_is_valid_video",
        side_effect=lambda p: os.path.exists(p) and p.endswith(".mp4"),
    ):
        vid_result = video_util_get_videos_from_folder(
            str(watched), recursive=recursive
        )

    assert img_result == [str(valid_img)]
    assert vid_result == [str(valid_vid)]


@pytest.fixture
def containment_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Point image, video, and folder DB modules at an isolated temp database."""
    db_fd, db_path = tempfile.mkstemp()
    os.close(db_fd)

    monkeypatch.setattr("app.config.settings.DATABASE_PATH", db_path)
    monkeypatch.setattr("app.database.folders.DATABASE_PATH", db_path)
    monkeypatch.setattr("app.database.images.DATABASE_PATH", db_path)
    monkeypatch.setattr("app.database.videos.DATABASE_PATH", db_path)
    monkeypatch.setattr("app.database.yolo_mapping.DATABASE_PATH", db_path)

    db_create_YOLO_classes_table()
    db_create_folders_table()
    db_create_images_table()
    db_create_semantic_labels_table()
    db_create_videos_table()

    yield db_path

    os.unlink(db_path)


def test_obsolete_image_cleanup_removes_stored_escaping_symlink(
    tmp_path: Path, containment_db: str
) -> None:
    watched = tmp_path / "watched"
    outside = tmp_path / "outside"
    thumbs = tmp_path / "thumbs"
    watched.mkdir()
    outside.mkdir()
    thumbs.mkdir()

    inside_img = watched / "inside.jpg"
    in_tree_link = watched / "in_tree.jpg"
    outside_img = outside / "secret.jpg"
    escaped_link = watched / "escaped.jpg"
    inside_img.write_bytes(b"img")
    outside_img.write_bytes(b"secret")
    os.symlink(inside_img, in_tree_link)
    os.symlink(outside_img, escaped_link)

    inside_thumb = thumbs / "inside.jpg"
    in_tree_thumb = thumbs / "in_tree.jpg"
    escaped_thumb = thumbs / "escaped.jpg"
    for thumb in (inside_thumb, in_tree_thumb, escaped_thumb):
        thumb.write_bytes(b"thumb")

    conn = sqlite3.connect(containment_db)
    conn.execute(
        "INSERT INTO folders (folder_id, folder_path, last_modified_time, AI_Tagging) "
        "VALUES (?, ?, 0, 1)",
        ("folder-1", str(watched)),
    )
    conn.commit()
    conn.close()

    assert (
        db_bulk_insert_images(
            [
                {
                    "id": "img-inside",
                    "path": str(inside_img),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(inside_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "isEmbedded": False,
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                },
                {
                    "id": "img-in-tree",
                    "path": str(in_tree_link),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(in_tree_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "isEmbedded": False,
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                },
                {
                    "id": "img-escaped",
                    "path": str(escaped_link),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(escaped_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "isEmbedded": False,
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                },
            ]
        )
        is True
    )

    removed = image_util_remove_obsolete_images(["folder-1"])

    assert removed == 1
    assert {img["id"] for img in db_get_all_images()} == {"img-inside", "img-in-tree"}
    assert {img["id"] for img in db_get_unembedded_images()} == {
        "img-inside",
        "img-in-tree",
    }
    assert not escaped_thumb.exists()
    assert inside_thumb.exists()
    assert in_tree_thumb.exists()


def test_obsolete_image_cleanup_keeps_thumbnails_when_db_delete_fails(
    tmp_path: Path, containment_db: str
) -> None:
    watched = tmp_path / "watched"
    outside = tmp_path / "outside"
    thumbs = tmp_path / "thumbs"
    watched.mkdir()
    outside.mkdir()
    thumbs.mkdir()

    outside_img = outside / "secret.jpg"
    escaped_link = watched / "escaped.jpg"
    outside_img.write_bytes(b"secret")
    os.symlink(outside_img, escaped_link)

    escaped_thumb = thumbs / "escaped.jpg"
    escaped_thumb.write_bytes(b"thumb")

    conn = sqlite3.connect(containment_db)
    conn.execute(
        "INSERT INTO folders (folder_id, folder_path, last_modified_time, AI_Tagging) "
        "VALUES (?, ?, 0, 1)",
        ("folder-1", str(watched)),
    )
    conn.commit()
    conn.close()

    assert (
        db_bulk_insert_images(
            [
                {
                    "id": "img-escaped",
                    "path": str(escaped_link),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(escaped_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "isEmbedded": False,
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                },
            ]
        )
        is True
    )

    with patch("app.utils.images.db_delete_images_by_ids", return_value=False):
        removed = image_util_remove_obsolete_images(["folder-1"])

    assert removed == 0
    assert escaped_thumb.exists()
    assert {img["id"] for img in db_get_all_images()} == {"img-escaped"}


def test_obsolete_video_cleanup_removes_stored_escaping_symlink(
    tmp_path: Path, containment_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    watched = tmp_path / "watched"
    outside = tmp_path / "outside"
    thumbs = tmp_path / "thumbs"
    frames = tmp_path / "frames"
    watched.mkdir()
    outside.mkdir()
    thumbs.mkdir()
    frames.mkdir()
    monkeypatch.setattr("app.utils.videos.VIDEO_FRAMES_PATH", str(frames))

    inside_vid = watched / "inside.mp4"
    in_tree_link = watched / "in_tree.mp4"
    outside_vid = outside / "secret.mp4"
    escaped_link = watched / "escaped.mp4"
    inside_vid.write_bytes(b"vid")
    outside_vid.write_bytes(b"secret")
    os.symlink(inside_vid, in_tree_link)
    os.symlink(outside_vid, escaped_link)

    inside_thumb = thumbs / "inside.jpg"
    in_tree_thumb = thumbs / "in_tree.jpg"
    escaped_thumb = thumbs / "escaped.jpg"
    for thumb in (inside_thumb, in_tree_thumb, escaped_thumb):
        thumb.write_bytes(b"thumb")

    conn = sqlite3.connect(containment_db)
    conn.execute(
        "INSERT INTO folders (folder_id, folder_path, last_modified_time, AI_Tagging) "
        "VALUES (?, ?, 0, 1)",
        ("folder-1", str(watched)),
    )
    conn.commit()
    conn.close()

    assert (
        db_bulk_insert_videos(
            [
                {
                    "id": "vid-inside",
                    "path": str(inside_vid),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(inside_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "captured_at": None,
                },
                {
                    "id": "vid-in-tree",
                    "path": str(in_tree_link),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(in_tree_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "captured_at": None,
                },
                {
                    "id": "vid-escaped",
                    "path": str(escaped_link),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(escaped_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "captured_at": None,
                },
            ]
        )
        is True
    )

    removed = video_util_remove_obsolete_videos(["folder-1"])

    assert removed == 1
    assert {vid["id"] for vid in db_get_all_videos()} == {"vid-inside", "vid-in-tree"}
    assert not escaped_thumb.exists()
    assert inside_thumb.exists()
    assert in_tree_thumb.exists()


def test_obsolete_cleanup_skips_unresolvable_aliased_root(
    tmp_path: Path, containment_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_root = tmp_path / "real"
    alias_root = tmp_path / "alias"
    thumbs = tmp_path / "thumbs"
    frames = tmp_path / "frames"
    real_root.mkdir()
    thumbs.mkdir()
    frames.mkdir()
    monkeypatch.setattr("app.utils.videos.VIDEO_FRAMES_PATH", str(frames))

    photo = real_root / "photo.jpg"
    video = real_root / "clip.mp4"
    photo.write_bytes(b"img")
    video.write_bytes(b"vid")

    img_thumb = thumbs / "photo.jpg"
    vid_thumb = thumbs / "clip.jpg"
    img_thumb.write_bytes(b"thumb")
    vid_thumb.write_bytes(b"thumb")

    conn = sqlite3.connect(containment_db)
    conn.execute(
        "INSERT INTO folders (folder_id, folder_path, last_modified_time, AI_Tagging) "
        "VALUES (?, ?, 0, 1)",
        ("folder-1", str(alias_root)),
    )
    conn.commit()
    conn.close()

    assert (
        db_bulk_insert_images(
            [
                {
                    "id": "img-1",
                    "path": str(alias_root / "photo.jpg"),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(img_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "isEmbedded": False,
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                },
            ]
        )
        is True
    )
    assert (
        db_bulk_insert_videos(
            [
                {
                    "id": "vid-1",
                    "path": str(alias_root / "clip.mp4"),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(vid_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "captured_at": None,
                },
            ]
        )
        is True
    )

    # Alias root is temporarily absent when root resolution runs; even if the
    # alias reappears before media checks, cleanup must skip unresolvable roots.
    assert image_util_remove_obsolete_images(["folder-1"]) == 0
    assert video_util_remove_obsolete_videos(["folder-1"]) == 0
    assert {img["id"] for img in db_get_all_images()} == {"img-1"}
    assert {vid["id"] for vid in db_get_all_videos()} == {"vid-1"}
    assert img_thumb.exists()
    assert vid_thumb.exists()


def test_obsolete_cleanup_preserves_valid_rows_when_alias_retargeted(
    tmp_path: Path, containment_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    alias_root = tmp_path / "alias"
    thumbs = tmp_path / "thumbs"
    frames = tmp_path / "frames"
    root_a.mkdir()
    root_b.mkdir()
    thumbs.mkdir()
    frames.mkdir()
    monkeypatch.setattr("app.utils.videos.VIDEO_FRAMES_PATH", str(frames))

    (root_a / "photo.jpg").write_bytes(b"img-a")
    (root_b / "photo.jpg").write_bytes(b"img-b")
    (root_a / "clip.mp4").write_bytes(b"vid-a")
    (root_b / "clip.mp4").write_bytes(b"vid-b")
    os.symlink(root_a, alias_root)

    img_thumb = thumbs / "photo.jpg"
    vid_thumb = thumbs / "clip.jpg"
    img_thumb.write_bytes(b"thumb")
    vid_thumb.write_bytes(b"thumb")

    conn = sqlite3.connect(containment_db)
    conn.execute(
        "INSERT INTO folders (folder_id, folder_path, last_modified_time, AI_Tagging) "
        "VALUES (?, ?, 0, 1)",
        ("folder-1", str(alias_root)),
    )
    conn.commit()
    conn.close()

    assert (
        db_bulk_insert_images(
            [
                {
                    "id": "img-1",
                    "path": str(alias_root / "photo.jpg"),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(img_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "isEmbedded": False,
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                },
            ]
        )
        is True
    )
    assert (
        db_bulk_insert_videos(
            [
                {
                    "id": "vid-1",
                    "path": str(alias_root / "clip.mp4"),
                    "folder_id": "folder-1",
                    "thumbnailPath": str(vid_thumb),
                    "metadata": "{}",
                    "isTagged": False,
                    "captured_at": None,
                },
            ]
        )
        is True
    )

    import app.utils.images as images_module

    orig_is_within = images_module._is_within_folder

    def retarget_mid_check(file_path: str, folder_real: str) -> bool:
        if os.path.realpath(alias_root) == str(root_a.resolve()):
            alias_root.unlink()
            os.symlink(root_b, alias_root)
            return False
        return orig_is_within(file_path, folder_real)

    with patch.object(
        images_module, "_is_within_folder", side_effect=retarget_mid_check
    ):
        assert image_util_remove_obsolete_images(["folder-1"]) == 0
        alias_root.unlink()
        os.symlink(root_a, alias_root)
        assert video_util_remove_obsolete_videos(["folder-1"]) == 0

    assert {img["id"] for img in db_get_all_images()} == {"img-1"}
    assert {vid["id"] for vid in db_get_all_videos()} == {"vid-1"}
    assert img_thumb.exists()
    assert vid_thumb.exists()
