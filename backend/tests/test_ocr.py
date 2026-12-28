from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Self
from unittest.mock import MagicMock, patch

import numpy as np
import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import ExifTags, Image, ImageDraw

from app.config.settings import DATABASE_PATH
from app.utils import ocr as ocr_utils
from main import app

client = TestClient(app)


def insert_test_image(image_id: str, path: str = "") -> None:
    conn = sqlite3.connect(DATABASE_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    meta = json.dumps(
        {
            "name": f"{image_id}.png",
            "date_created": "2026-01-01T00:00:00",
            "width": 200,
            "height": 100,
            "file_location": path or f"/test/path/{image_id}.png",
            "file_size": 1024,
            "item_type": "image/png",
        }
    )
    conn.execute(
        "INSERT OR IGNORE INTO images (id, path, thumbnailPath, metadata) VALUES (?, ?, ?, ?)",
        (
            image_id,
            path or f"/test/path/{image_id}.png",
            f"/thumb/{image_id}.png",
            meta,
        ),
    )
    conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def cleanup_test_ocr_images() -> Iterator[None]:
    yield
    conn = sqlite3.connect(DATABASE_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        """
        DELETE FROM images
        WHERE id LIKE 'test-image-ocr-%' OR id LIKE 'img-receipt-%'
           OR id LIKE 'unit-test-ocr-%' OR id LIKE 'img-get-ocr-%'
           OR id LIKE 'img-del-ocr-%' OR id LIKE 'batch-ocr-%'
           OR id LIKE 'img-trigger-%' OR id LIKE 'img-search-full-%'
        """
    )
    conn.commit()
    conn.close()


@pytest.fixture
def temp_image() -> Iterator[str]:
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        img = Image.new("RGB", (300, 100), color=(255, 255, 255))
        ImageDraw.Draw(img).text((20, 30), "HELLO PICTOPY", fill=(0, 0, 0))
        img.save(f.name)
        path = f.name
    yield path
    if os.path.exists(path):
        os.remove(path)


def test_get_ocr_status() -> None:
    res = client.get("/ocr/status")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert "available" in body["data"]
    assert "supported_engines" in body["data"]


def test_extract_missing_parameters() -> None:
    res = client.post("/ocr/extract", json={})
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert detail["success"] is False and "must be provided" in detail["message"]


def test_extract_unindexed_image_path_rejected() -> None:
    bad_path = "/path/does/not/exist/image_test_123.jpg"
    res = client.post("/ocr/extract", json={"image_path": bad_path})
    assert res.status_code == 403
    detail = res.json()["detail"]
    assert detail["success"] is False and bad_path not in detail["message"]


def test_extract_nonexistent_image_in_indexed_folder(tmp_path: Path) -> None:
    missing = str(tmp_path / "missing_image.png")
    with patch("app.routes.ocr.db_get_all_folders", return_value=[str(tmp_path)]):
        res = client.post("/ocr/extract", json={"image_path": missing})
    assert res.status_code == 404
    detail = res.json()["detail"]
    assert detail["success"] is False and missing not in detail["message"]


def test_extract_invalid_image_id_does_not_fallback_to_path(temp_image: str) -> None:
    res = client.post(
        "/ocr/extract",
        json={"image_id": "nonexistent-id-999", "image_path": temp_image},
    )
    assert res.status_code == 404 and res.json()["detail"]["success"] is False


def test_extract_returns_500_error_response_on_sqlite_lookup_failures(
    temp_image: str,
) -> None:
    with patch(
        "app.routes.ocr.db_get_image_by_id",
        side_effect=sqlite3.OperationalError("database is locked"),
    ):
        res = client.post("/ocr/extract", json={"image_id": "any-id"})
    assert res.status_code == 500
    detail = res.json()["detail"]
    assert detail["success"] is False
    assert detail["error"] == "Internal server error"
    assert detail["message"] == "Failed to look up image"

    with patch(
        "app.routes.ocr.db_get_all_folders",
        side_effect=sqlite3.OperationalError("database is locked"),
    ):
        res = client.post("/ocr/extract", json={"image_path": temp_image})
    assert res.status_code == 500
    detail = res.json()["detail"]
    assert detail["success"] is False
    assert detail["error"] == "Internal server error"
    assert detail["message"] == "Failed to verify image path"


def test_extract_returns_500_when_engine_fails(temp_image: str) -> None:
    image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(image_id, temp_image)
    with (
        patch(
            "app.routes.ocr.db_get_all_folders",
            return_value=[os.path.dirname(temp_image)],
        ),
        patch(
            "app.routes.ocr.extract_text_from_image",
            return_value={"text": "", "lines": [], "engine_used": "failed"},
        ),
    ):
        res = client.post("/ocr/extract", json={"image_id": image_id})
    assert res.status_code == 500
    assert res.json()["detail"]["message"] == "OCR extraction failed"


def test_extract_text_success_and_cache(temp_image: str) -> None:
    ocr_utils._ocr_result_cache.clear()
    image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(image_id, temp_image)
    payload = {"image_id": image_id, "image_path": temp_image}
    stub_lines = [
        {"text": "HELLO PICTOPY", "confidence": 0.99, "box": [20, 30, 120, 20]}
    ]
    with (
        patch(
            "app.routes.ocr.db_get_all_folders",
            return_value=[os.path.dirname(temp_image)],
        ),
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "rapid_ocr"},
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=("HELLO PICTOPY", stub_lines),
        ) as mock_extract,
    ):
        first = client.post("/ocr/extract", json=payload).json()
        repeat = client.post("/ocr/extract", json=payload).json()
    assert first["success"] is True and first["data"]["cached"] is False
    assert first["data"]["text"] == "HELLO PICTOPY"
    assert first["data"]["lines"] == stub_lines
    assert repeat["success"] is True and repeat["data"]["cached"] is True
    assert repeat["data"]["text"] == first["data"]["text"]
    assert repeat["data"]["lines"] == first["data"]["lines"]
    assert mock_extract.call_count == 1


def test_rapidocr_engine_integration(temp_image: str) -> None:
    if not ocr_utils.is_rapidocr_available():
        pytest.skip("RapidOCR is not installed in current environment")
    text, lines = ocr_utils._extract_rapidocr(temp_image)
    assert isinstance(text, str) and isinstance(lines, list)
    if lines:
        assert "text" in lines[0] and "confidence" in lines[0]


def test_apple_vision_detection_and_extraction(temp_image: str) -> None:
    with (
        patch("sys.platform", "darwin"),
        patch(
            "app.utils.ocr._get_macos_osascript_path", return_value="/usr/bin/osascript"
        ),
    ):
        assert ocr_utils.is_apple_vision_available() is True
    with (
        patch("sys.platform", "darwin"),
        patch("app.utils.ocr._get_macos_osascript_path", return_value=None),
    ):
        assert ocr_utils.is_apple_vision_available() is False
    with patch("sys.platform", "linux"):
        assert ocr_utils.is_apple_vision_available() is False

    payload = {
        "lines": [
            {
                "text": "Apple Vision Text",
                "confidence": 0.99,
                "bbox": {"x": 0.1, "y": 0.2, "width": 0.5, "height": 0.3},
            }
        ]
    }
    with (
        patch(
            "app.utils.ocr._get_macos_osascript_path", return_value="/usr/bin/osascript"
        ),
        patch(
            "app.utils.ocr.subprocess.run",
            return_value=MagicMock(returncode=0, stdout=json.dumps(payload), stderr=""),
        ) as mock_run,
    ):
        text, lines = ocr_utils._extract_apple_vision(temp_image)
        assert text == "Apple Vision Text" and len(lines) == 1
        assert lines[0]["confidence"] == 0.99 and len(lines[0]["box"]) == 4
        assert mock_run.call_args.kwargs["env"][
            "PICTOPY_OCR_IMAGE_PATH"
        ] == os.path.normpath(os.path.abspath(temp_image))

        mock_run.return_value = MagicMock(
            returncode=1, stdout="", stderr="Vision NSError"
        )
        with pytest.raises(RuntimeError, match="Vision NSError"):
            ocr_utils._extract_apple_vision(temp_image)


def test_rapidocr_does_not_retry_inference_failure(temp_image: str) -> None:
    mock_engine = MagicMock(side_effect=RuntimeError("Inference failed"))
    with (
        patch("app.utils.ocr._get_rapid_ocr_engine", return_value=mock_engine),
        pytest.raises(RuntimeError, match="Inference failed"),
    ):
        ocr_utils._extract_rapidocr(temp_image)
    assert mock_engine.call_count == 1


def test_rapidocr_falls_back_to_path_on_image_open_error(temp_image: str) -> None:
    mock_engine = MagicMock(
        return_value=([[[[0, 0], [10, 0], [10, 10], [0, 10]], "Fallback", 0.9]], None)
    )
    with (
        patch("app.utils.ocr._get_rapid_ocr_engine", return_value=mock_engine),
        patch("app.utils.ocr.Image.open", side_effect=OSError("PIL decode error")),
    ):
        text, lines = ocr_utils._extract_rapidocr(temp_image)
    assert mock_engine.call_count == 1 and mock_engine.call_args[0][0] == temp_image
    assert text == "Fallback" and len(lines) == 1


def test_rapidocr_preprocessing_bgr_transparency_and_grayscale(
    tmp_path: Path,
) -> None:
    def _run(pil_img: Image.Image, name: str) -> np.ndarray[Any, Any]:
        path = str(tmp_path / name)
        pil_img.save(path)
        mock_engine = MagicMock(return_value=([], None))
        with patch("app.utils.ocr._get_rapid_ocr_engine", return_value=mock_engine):
            ocr_utils._extract_rapidocr(path)
        return mock_engine.call_args[0][0]

    bgr = _run(Image.new("RGB", (4, 4), color=(10, 20, 30)), "rgb.png")
    assert (
        bgr.shape == (4, 4, 3)
        and bgr.flags["C_CONTIGUOUS"]
        and tuple(bgr[0, 0]) == (30, 20, 10)
    )
    rgba = _run(Image.new("RGBA", (4, 4), color=(0, 0, 0, 0)), "rgba.png")
    assert rgba.shape == (4, 4, 3) and tuple(rgba[0, 0]) == (255, 255, 255)
    gray = _run(Image.new("L", (4, 4), color=128), "gray.png")
    assert gray.shape == (4, 4) and gray[0, 0] == 128


def test_windows_ocr_detection_and_extraction(temp_image: str) -> None:
    ps_path = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    with (
        patch("sys.platform", "win32"),
        patch("app.utils.ocr._get_windows_powershell_path", return_value=ps_path),
    ):
        assert ocr_utils.is_windows_ocr_available() is True
    with (
        patch("sys.platform", "win32"),
        patch("app.utils.ocr._get_windows_powershell_path", return_value=None),
    ):
        assert ocr_utils.is_windows_ocr_available() is False
    with patch("sys.platform", "linux"):
        assert ocr_utils.is_windows_ocr_available() is False

    line_item = {
        "text": "Windows Recognized Text",
        "bounds": {"min_x": 10.0, "min_y": 20.0, "max_x": 110.0, "max_y": 50.0},
    }
    with (
        patch("app.utils.ocr._get_windows_powershell_path", return_value=ps_path),
        patch(
            "app.utils.ocr.subprocess.run",
            return_value=MagicMock(
                returncode=0, stdout=json.dumps({"lines": [line_item]}), stderr=""
            ),
        ) as mock_run,
    ):
        text, lines = ocr_utils._extract_windows_ocr(temp_image)
        assert text == "Windows Recognized Text" and lines == [
            {
                "text": "Windows Recognized Text",
                "confidence": 1.0,
                "box": [10, 20, 100, 30],
            }
        ]
        cmd = mock_run.call_args.args[0]
        assert cmd[0] == ps_path and "-EncodedCommand" in cmd
        decoded = base64.b64decode(cmd[cmd.index("-EncodedCommand") + 1]).decode(
            "utf-16-le"
        )
        assert "Windows.Media.Ocr.OcrEngine" in decoded

        # PowerShell ConvertTo-Json can serialize a 1-element array as a dict
        mock_run.return_value = MagicMock(
            returncode=0, stdout=json.dumps({"lines": line_item}), stderr=""
        )
        s_text, s_lines = ocr_utils._extract_windows_ocr(temp_image)
        assert s_text == "Windows Recognized Text" and len(s_lines) == 1

        mock_run.return_value = MagicMock(
            returncode=2,
            stdout="",
            stderr="No user profile OCR languages available in Windows",
        )
        with pytest.raises(RuntimeError, match="No user profile OCR languages"):
            ocr_utils._extract_windows_ocr(temp_image)


@pytest.mark.parametrize(
    ("active_engine", "patch_target"),
    [
        ("apple_vision", "app.utils.ocr._extract_apple_vision"),
        ("windows_media_ocr", "app.utils.ocr._extract_windows_ocr"),
    ],
)
def test_native_engine_fallback_to_rapidocr(
    temp_image: str, active_engine: str, patch_target: str
) -> None:
    ocr_utils._ocr_result_cache.clear()
    fallback_lines = [
        {"text": "Fallback Line", "confidence": 0.98, "box": [10, 20, 100, 30]}
    ]
    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": active_engine},
        ),
        patch(patch_target, side_effect=RuntimeError("Native OCR failed")),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=("Fallback Line", fallback_lines),
        ),
    ):
        res = ocr_utils.extract_text_from_image(temp_image)
    assert (
        res["engine_used"] == "rapid_ocr"
        and res["text"] == "Fallback Line"
        and res["lines"] == fallback_lines
    )


def test_extract_with_image_id_only(temp_image: str) -> None:
    ocr_utils._ocr_result_cache.clear()
    image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(image_id, temp_image)
    stub_lines = [{"text": "ID Routed", "confidence": 0.98, "box": [10, 10, 80, 20]}]
    with (
        patch(
            "app.routes.ocr.db_get_all_folders",
            return_value=[os.path.dirname(temp_image)],
        ),
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "rapid_ocr"},
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=("ID Routed", stub_lines),
        ),
    ):
        res = client.post("/ocr/extract", json={"image_id": image_id})
    assert res.status_code == 200
    body = res.json()["data"]
    assert body["image_id"] == image_id
    assert body["text"] == "ID Routed"
    assert body["lines"] == stub_lines


def test_extract_handles_malformed_request_and_stored_paths(
    caplog: pytest.LogCaptureFixture,
) -> None:
    res_null = client.post("/ocr/extract", json={"image_path": "bad\x00path.png"})
    assert res_null.status_code == 400
    assert res_null.json()["detail"] == {
        "success": False,
        "error": "Bad request",
        "message": "Invalid image path",
    }

    res_blank = client.post("/ocr/extract", json={"image_path": "   "})
    assert res_blank.status_code == 400
    assert res_blank.json()["detail"]["message"] == "Invalid image path"

    malformed_stored = "stored\x00secret_path.png"
    with patch(
        "app.routes.ocr.db_get_image_by_id",
        return_value={"id": "bad-db-row", "path": malformed_stored},
    ):
        res_stored = client.post("/ocr/extract", json={"image_id": "bad-db-row"})
    assert res_stored.status_code == 500
    detail = res_stored.json()["detail"]
    assert detail == {
        "success": False,
        "error": "Internal server error",
        "message": "Failed to verify image path",
    }
    assert malformed_stored not in detail["message"]
    assert "secret_path.png" not in detail["message"]
    assert "secret_path.png" not in caplog.text
    assert any(
        "Malformed stored path for image 'bad-db-row'" in record.message
        for record in caplog.records
    )


def test_folder_containment_compares_resolved_ancestor_identities(
    tmp_path: Path,
) -> None:
    from app.routes.ocr import _is_path_in_indexed_folders

    real_root = tmp_path / "Photos"
    sub_dir = real_root / "Trip"
    sub_dir.mkdir(parents=True)
    img_file = sub_dir / "pic.png"
    Image.new("RGB", (10, 10), (255, 255, 255)).save(img_file)

    alias_root = tmp_path / "PhotosAlias"
    try:
        os.symlink(real_root, alias_root)
    except OSError:
        pytest.skip("Symlinks are not supported in this environment")

    with patch("app.routes.ocr.db_get_all_folders", return_value=[str(alias_root)]):
        assert _is_path_in_indexed_folders(str(img_file)) is True
        assert _is_path_in_indexed_folders(str(real_root)) is False


def test_extract_rejects_unindexed_id_and_symlink_escapes(tmp_path: Path) -> None:
    indexed_dir = tmp_path / "indexed"
    outside_dir = tmp_path / "outside"
    indexed_dir.mkdir()
    outside_dir.mkdir()

    outside_img = outside_dir / "secret.png"
    Image.new("RGB", (20, 20), (255, 255, 255)).save(outside_img)
    inside_img = indexed_dir / "allowed.png"
    Image.new("RGB", (20, 20), (255, 255, 255)).save(inside_img)

    escape_link = indexed_dir / "escape_link.png"
    inside_link = indexed_dir / "inside_link.png"
    try:
        os.symlink(outside_img, escape_link)
        os.symlink(inside_img, inside_link)
    except OSError:
        pytest.skip("Symlinks are not supported in this environment")

    outside_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(outside_id, str(outside_img))
    escape_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(escape_id, str(escape_link))

    with patch("app.routes.ocr.db_get_all_folders", return_value=[str(indexed_dir)]):
        res_outside_id = client.post("/ocr/extract", json={"image_id": outside_id})
        res_escape_id = client.post("/ocr/extract", json={"image_id": escape_id})
        res_escape_path = client.post(
            "/ocr/extract", json={"image_path": str(escape_link)}
        )
        assert res_outside_id.status_code == 403
        assert res_escape_id.status_code == 403
        assert res_escape_path.status_code == 403

        with patch(
            "app.routes.ocr.extract_text_from_image",
            return_value={
                "text": "OK",
                "lines": [],
                "engine_used": "rapid_ocr",
                "cached": False,
            },
        ) as mock_extract:
            res_inside = client.post(
                "/ocr/extract", json={"image_path": str(inside_link)}
            )
        assert res_inside.status_code == 200
        assert mock_extract.call_args[0][0] == os.path.realpath(inside_link)

    with patch(
        "app.routes.ocr.db_get_all_folders",
        side_effect=sqlite3.OperationalError("database is locked"),
    ):
        res_db_err = client.post("/ocr/extract", json={"image_id": outside_id})
    assert res_db_err.status_code == 500
    assert res_db_err.json()["detail"]["message"] == "Failed to verify image path"


def test_rapidocr_unavailable_when_models_missing(tmp_path: Path) -> None:
    empty_pkg = tmp_path / "rapidocr_onnxruntime"
    empty_pkg.mkdir()
    mock_spec = MagicMock(submodule_search_locations=[str(empty_pkg)], origin=None)
    with (
        patch("importlib.util.find_spec", return_value=mock_spec),
        patch("app.utils.ocr.USER_DATA_MODELS", str(tmp_path / "user_models")),
    ):
        assert ocr_utils.is_rapidocr_available() is False
        (empty_pkg / "config.yaml").write_text("Global: {}", encoding="utf-8")
        assert ocr_utils.is_rapidocr_available() is False


def test_linux_clean_install_status_and_model_download_flow(
    tmp_path: Path, temp_image: str
) -> None:
    ocr_utils._ocr_result_cache.clear()
    pkg_dir = tmp_path / "rapidocr_onnxruntime"
    pkg_dir.mkdir()
    (pkg_dir / "config.yaml").write_text("Global: {}", encoding="utf-8")

    with (
        patch("app.utils.ocr.is_apple_vision_available", return_value=False),
        patch("app.utils.ocr.is_windows_ocr_available", return_value=False),
        patch("app.utils.ocr._find_rapidocr_pkg_dir", return_value=str(pkg_dir)),
        patch("app.utils.ocr.USER_DATA_MODELS", str(tmp_path / "user_models")),
    ):
        status_info = ocr_utils.get_ocr_engine_status()
        assert status_info == {
            "available": True,
            "active_engine": "rapid_ocr",
            "supported_engines": ["rapid_ocr"],
            "model_installed": False,
        }

    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "rapid_ocr"},
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=False),
        patch("app.utils.ocr._ensure_rapidocr_models", return_value=True) as mock_dl,
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=(
                "Linux Downloaded",
                [
                    {
                        "text": "Linux Downloaded",
                        "confidence": 0.99,
                        "box": [0, 0, 50, 12],
                    }
                ],
            ),
        ),
    ):
        res = ocr_utils.extract_text_from_image(temp_image)
    assert mock_dl.call_count == 1
    assert res["engine_used"] == "rapid_ocr"
    assert res["text"] == "Linux Downloaded"


def test_windows_ocr_script_handles_max_dimension_and_pixel_format() -> None:
    script = ocr_utils._WINDOWS_OCR_SCRIPT
    for token in (
        "MaxImageDimension",
        "BitmapTransform",
        "BitmapPixelFormat]::Bgra8",
        "$decoder.PixelWidth",
        "$decoder.OrientedPixelWidth",
        "AvailableRecognizerLanguages",
        "TryCreateFromLanguage",
        "OpenStandardOutput",
        "try { [Console]::OutputEncoding",
    ):
        assert token in script


def test_windows_ocr_transcodes_non_wic_image_and_sets_devnull_stdin(
    tmp_path: Path,
) -> None:
    webp_path = str(tmp_path / "sample.webp")
    Image.new("RGB", (40, 20), color=(255, 255, 255)).save(webp_path, format="WEBP")
    ps_path = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    captured_paths: list[str] = []

    def _fake_run(_cmd: list[str], **kwargs: Any) -> MagicMock:
        target = kwargs["env"]["PICTOPY_OCR_IMAGE_PATH"]
        captured_paths.append(target)
        assert kwargs.get("stdin") is subprocess.DEVNULL
        assert target.endswith(".png") and os.path.isfile(target)
        return MagicMock(
            returncode=0,
            stdout=json.dumps({"lines": [{"text": "WebP Text", "bounds": None}]}),
            stderr="",
        )

    with (
        patch("app.utils.ocr._get_windows_powershell_path", return_value=ps_path),
        patch("app.utils.ocr.subprocess.run", side_effect=_fake_run),
    ):
        text, lines = ocr_utils._extract_windows_ocr(webp_path)

    assert text == "WebP Text" and len(lines) == 1
    assert len(captured_paths) == 1 and not os.path.exists(captured_paths[0])


def test_windows_ocr_missing_language_pack_raises_not_available_without_rapidocr(
    temp_image: str,
) -> None:
    ocr_utils._ocr_result_cache.clear()
    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "windows_media_ocr"},
        ),
        patch(
            "app.utils.ocr._extract_windows_ocr",
            side_effect=RuntimeError(
                "Windows Media OCR failed: No user profile OCR languages available in Windows"
            ),
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=False),
        patch("app.utils.ocr._ensure_rapidocr_models", return_value=False),
        pytest.raises(
            ocr_utils.OCRNotAvailableError, match="Windows OCR language pack"
        ),
    ):
        ocr_utils.extract_text_from_image(temp_image)


def test_windows_ocr_missing_language_pack_raises_not_available_when_rapidocr_also_fails(
    temp_image: str, caplog: pytest.LogCaptureFixture
) -> None:
    ocr_utils._ocr_result_cache.clear()
    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "windows_media_ocr"},
        ),
        patch(
            "app.utils.ocr._extract_windows_ocr",
            side_effect=RuntimeError(
                "Windows Media OCR failed: No user profile OCR languages available in Windows"
            ),
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_rapidocr",
            side_effect=RuntimeError("RapidOCR crashed"),
        ),
        pytest.raises(
            ocr_utils.OCRNotAvailableError, match="Windows OCR language pack"
        ),
    ):
        ocr_utils.extract_text_from_image(temp_image)
    assert "RapidOCR extraction failed: RapidOCR crashed" in caplog.text


def test_native_cache_not_suppressed_by_fallback_cache(temp_image: str) -> None:
    ocr_utils._ocr_result_cache.clear()
    fallback_lines = [
        {"text": "Rapid Fallback", "confidence": 0.9, "box": [0, 0, 20, 10]}
    ]
    native_lines = [
        {"text": "Recovered Native", "confidence": 1.0, "box": [0, 0, 30, 10]}
    ]
    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "windows_media_ocr"},
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_windows_ocr",
            side_effect=[
                RuntimeError("Transient WinRT failure"),
                RuntimeError("Transient WinRT failure"),
                ("Recovered Native", native_lines),
            ],
        ) as mock_native,
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=("Rapid Fallback", fallback_lines),
        ) as mock_rapid,
    ):
        first = ocr_utils.extract_text_from_image(temp_image)
        assert first["engine_used"] == "rapid_ocr" and first["cached"] is False

        # When native still fails, cached rapid_ocr fallback entry is reused.
        second = ocr_utils.extract_text_from_image(temp_image)
        assert second["engine_used"] == "rapid_ocr" and second["cached"] is True
        assert mock_rapid.call_count == 1

        # When native recovers, cached fallback does not suppress native OCR.
        third = ocr_utils.extract_text_from_image(temp_image)
        assert third["engine_used"] == "windows_media_ocr"
        assert third["text"] == "Recovered Native"
        assert third["cached"] is False
        assert mock_native.call_count == 3


def test_ensure_rapidocr_models_downloads_and_verifies_sha256(
    tmp_path: Path,
) -> None:
    pkg_dir = tmp_path / "rapidocr_onnxruntime"
    pkg_dir.mkdir()
    (pkg_dir / "config.yaml").write_text("Global: {}", encoding="utf-8")
    user_models = tmp_path / "user_models"

    payload_by_url: dict[str, bytes] = {}
    patched_models: dict[str, dict[str, str]] = {}
    for key, spec in ocr_utils._RAPIDOCR_MODELS.items():
        data = f"onnx-bytes-{key}".encode()
        url = f"https://example.com/{spec['filename']}"
        payload_by_url[url] = data
        patched_models[key] = {
            "filename": spec["filename"],
            "url": url,
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    class _FakeStreamResp:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def raise_for_status(self) -> None:
            return None

        def iter_bytes(self, chunk_size: int = 65536) -> Iterator[bytes]:
            yield self._body

    class _FakeClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def stream(self, _method: str, url: str, **_kwargs: Any) -> _FakeStreamResp:
            return _FakeStreamResp(payload_by_url[url])

    with (
        patch("app.utils.ocr._find_rapidocr_pkg_dir", return_value=str(pkg_dir)),
        patch("app.utils.ocr.USER_DATA_MODELS", str(user_models)),
        patch("app.utils.ocr._RAPIDOCR_MODELS", patched_models),
        patch("app.utils.ocr.httpx.Client", _FakeClient),
    ):
        assert ocr_utils._ensure_rapidocr_models() is True
        for spec in patched_models.values():
            assert (user_models / spec["filename"]).is_file()
        assert not list(user_models.glob("*.part"))


def test_ensure_rapidocr_models_cleans_part_file_on_hash_mismatch(
    tmp_path: Path,
) -> None:
    pkg_dir = tmp_path / "rapidocr_onnxruntime"
    pkg_dir.mkdir()
    (pkg_dir / "config.yaml").write_text("Global: {}", encoding="utf-8")
    user_models = tmp_path / "user_models"

    class _FakeStreamResp:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def raise_for_status(self) -> None:
            return None

        def iter_bytes(self, chunk_size: int = 65536) -> Iterator[bytes]:
            yield b"corrupted-bytes"

    class _FakeClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def stream(self, _method: str, _url: str, **_kwargs: Any) -> _FakeStreamResp:
            return _FakeStreamResp()

    with (
        patch("app.utils.ocr._find_rapidocr_pkg_dir", return_value=str(pkg_dir)),
        patch("app.utils.ocr.USER_DATA_MODELS", str(user_models)),
        patch("app.utils.ocr.httpx.Client", _FakeClient),
    ):
        assert ocr_utils._ensure_rapidocr_models() is False
        assert not list(user_models.glob("*.onnx"))
        assert not list(user_models.glob("*.part"))


def test_ensure_rapidocr_models_returns_false_on_makedirs_error(
    tmp_path: Path,
) -> None:
    pkg_dir = tmp_path / "rapidocr_onnxruntime"
    pkg_dir.mkdir()
    (pkg_dir / "config.yaml").write_text("Global: {}", encoding="utf-8")

    with (
        patch("app.utils.ocr._find_rapidocr_pkg_dir", return_value=str(pkg_dir)),
        patch("app.utils.ocr.USER_DATA_MODELS", str(tmp_path / "unwritable")),
        patch("app.utils.ocr.os.makedirs", side_effect=PermissionError("read-only")),
    ):
        assert ocr_utils._ensure_rapidocr_models() is False


def test_windows_ocr_failure_downloads_and_falls_back_to_rapidocr(
    temp_image: str,
) -> None:
    ocr_utils._ocr_result_cache.clear()
    fallback_lines = [
        {"text": "Downloaded RapidOCR", "confidence": 0.95, "box": [1, 2, 30, 10]}
    ]
    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "windows_media_ocr"},
        ),
        patch(
            "app.utils.ocr._extract_windows_ocr",
            side_effect=RuntimeError("Windows Media OCR failed: winrt error"),
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=False),
        patch("app.utils.ocr._ensure_rapidocr_models", return_value=True) as mock_dl,
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=("Downloaded RapidOCR", fallback_lines),
        ),
    ):
        res = ocr_utils.extract_text_from_image(temp_image)
    assert mock_dl.call_count == 1
    assert res["engine_used"] == "rapid_ocr"
    assert res["text"] == "Downloaded RapidOCR"


def test_extract_returns_stable_client_errors_and_logs_diagnostics(
    temp_image: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(image_id, temp_image)
    with patch(
        "app.routes.ocr.db_get_all_folders",
        return_value=[os.path.dirname(temp_image), str(tmp_path)],
    ):
        with patch(
            "app.routes.ocr.extract_text_from_image",
            return_value={
                "text": "",
                "lines": [],
                "engine_used": "failed",
                "error": f"Windows Media OCR failed on {temp_image}",
            },
        ):
            res_failed = client.post("/ocr/extract", json={"image_id": image_id})
        assert res_failed.status_code == 500
        msg_failed = res_failed.json()["detail"]["message"]
        assert msg_failed == "OCR extraction failed"
        assert temp_image not in msg_failed
        assert f"Windows Media OCR failed on {temp_image}" in caplog.text

        caplog.clear()
        with patch(
            "app.routes.ocr.extract_text_from_image",
            side_effect=RuntimeError(f"Secret backend path {temp_image}"),
        ):
            res_exc = client.post("/ocr/extract", json={"image_id": image_id})
        assert res_exc.status_code == 500
        msg_exc = res_exc.json()["detail"]["message"]
        assert msg_exc == "OCR extraction failed"
        assert temp_image not in msg_exc
        assert f"Secret backend path {temp_image}" in caplog.text

        # Corrupted PNG CRC raises SyntaxError in Pillow verify() -> 400 Invalid image
        buf = io.BytesIO()
        Image.new("RGB", (10, 10), (1, 2, 3)).save(buf, format="PNG")
        corrupt = bytearray(buf.getvalue())
        corrupt[corrupt.rfind(b"IEND") - 5] ^= 0xFF
        bad_png = tmp_path / "bad_crc.png"
        bad_png.write_bytes(bytes(corrupt))

        caplog.clear()
        res_bad_png = client.post("/ocr/extract", json={"image_path": str(bad_png)})
        assert res_bad_png.status_code == 400
        detail_png = res_bad_png.json()["detail"]
        assert detail_png["error"] == "Invalid image"
        assert detail_png["message"] == "Invalid or corrupted image file"
        assert str(bad_png) not in detail_png["message"]
        assert str(bad_png) in caplog.text

        # Dedicated model / language-pack guidance is preserved on OCRNotAvailableError
        guidance = "No Windows OCR language pack is available. Install a language pack with OCR support in Windows Settings."
        with patch(
            "app.routes.ocr.extract_text_from_image",
            side_effect=ocr_utils.OCRNotAvailableError(guidance),
        ):
            res_unavail = client.post("/ocr/extract", json={"image_id": image_id})
        assert res_unavail.status_code == 400
        assert res_unavail.json()["detail"] == {
            "success": False,
            "error": "OCR unavailable",
            "message": guidance,
        }


def test_apple_vision_reads_header_dimensions_and_exif_without_decoding(
    tmp_path: Path,
) -> None:
    img_path = tmp_path / "rotated.jpg"
    im = Image.new("RGB", (40, 20), color=(255, 255, 255))
    exif = im.getexif()
    exif[ExifTags.Base.Orientation] = 6
    im.save(img_path, format="JPEG", exif=exif.tobytes())

    payload = {
        "lines": [
            {
                "text": "Rotated",
                "confidence": 0.9,
                "bbox": {"x": 0.5, "y": 0.25, "width": 0.5, "height": 0.25},
            }
        ]
    }
    with (
        patch(
            "app.utils.ocr._get_macos_osascript_path", return_value="/usr/bin/osascript"
        ),
        patch(
            "app.utils.ocr.ImageOps.exif_transpose",
            side_effect=AssertionError("exif_transpose must not decode pixels"),
        ),
        patch(
            "app.utils.ocr.subprocess.run",
            return_value=MagicMock(returncode=0, stdout=json.dumps(payload), stderr=""),
        ),
    ):
        text, lines = ocr_utils._extract_apple_vision(str(img_path))
    assert text == "Rotated"
    # Orientation 6 swaps 40x20 -> 20x40
    assert lines[0]["box"] == [10, 20, 10, 10]


def test_native_ocr_subprocess_timeout_and_invalid_json(temp_image: str) -> None:
    assert ocr_utils._OCR_OPERATION_TIMEOUT_SEC < 30.0
    assert ocr_utils._OCR_SUBPROCESS_TIMEOUT_SEC < 30
    with (
        patch(
            "app.utils.ocr.subprocess.run",
            side_effect=subprocess.TimeoutExpired(
                cmd=["test"], timeout=ocr_utils._OCR_SUBPROCESS_TIMEOUT_SEC
            ),
        ),
        pytest.raises(RuntimeError, match="timed out"),
    ):
        ocr_utils._run_native_ocr_subprocess(["test"], temp_image)
    with (
        patch(
            "app.utils.ocr.subprocess.run",
            return_value=MagicMock(returncode=0, stdout="not-json", stderr=""),
        ),
        pytest.raises(RuntimeError, match="Invalid JSON"),
    ):
        ocr_utils._run_native_ocr_subprocess(["test"], temp_image)


def test_ocr_operation_deadline_bounds_fallback_and_download(
    temp_image: str,
) -> None:
    ocr_utils._ocr_result_cache.clear()
    now = [100.0]

    def fake_clock() -> float:
        return now[0]

    def native_partial_budget(*_args: Any, **_kwargs: Any) -> tuple[str, list[Any]]:
        now[0] += 0.02
        raise RuntimeError("Native failed")

    def download_partial_budget(*_args: Any, **_kwargs: Any) -> bool:
        now[0] += 0.01
        return True

    with (
        patch("app.utils.ocr._OCR_OPERATION_TIMEOUT_SEC", 0.05),
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "windows_media_ocr"},
        ),
        patch(
            "app.utils.ocr._extract_windows_ocr",
            side_effect=native_partial_budget,
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=False),
        patch(
            "app.utils.ocr._ensure_rapidocr_models",
            side_effect=download_partial_budget,
        ) as mock_dl,
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=("Bounded", []),
        ) as mock_rapid,
    ):
        res = ocr_utils.extract_text_from_image(temp_image, clock=fake_clock)
    assert res["engine_used"] == "rapid_ocr"
    assert mock_dl.call_args.kwargs["timeout"] == pytest.approx(0.03)
    assert mock_rapid.call_args.kwargs["timeout"] == pytest.approx(0.02)

    # When native consumes the entire budget, fallback download and OCR must not start.
    ocr_utils._ocr_result_cache.clear()
    now[0] = 200.0

    def native_exhaust_budget(*_args: Any, **_kwargs: Any) -> tuple[str, list[Any]]:
        now[0] += 0.05
        raise RuntimeError("Native timed out")

    with (
        patch("app.utils.ocr._OCR_OPERATION_TIMEOUT_SEC", 0.05),
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "windows_media_ocr"},
        ),
        patch(
            "app.utils.ocr._extract_windows_ocr",
            side_effect=native_exhaust_budget,
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=False),
        patch(
            "app.utils.ocr._ensure_rapidocr_models", return_value=True
        ) as mock_dl_exp,
        patch("app.utils.ocr._extract_rapidocr") as mock_rapid_exp,
    ):
        expired = ocr_utils.extract_text_from_image(temp_image, clock=fake_clock)
    assert expired["engine_used"] == "failed"
    assert mock_dl_exp.call_count == 0
    assert mock_rapid_exp.call_count == 0


def test_ocr_cache_invalidates_on_same_size_and_mtime_replacement(
    tmp_path: Path,
) -> None:
    ocr_utils._ocr_result_cache.clear()
    target = tmp_path / "replaced.bmp"
    Image.new("RGB", (20, 20), color=(10, 20, 30)).save(target, format="BMP")
    orig_stat = os.stat(target)

    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "rapid_ocr"},
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_rapidocr",
            side_effect=[("First", []), ("Second", [])],
        ) as mock_extract,
    ):
        first = ocr_utils.extract_text_from_image(str(target))
        again = ocr_utils.extract_text_from_image(str(target))
        assert first["cached"] is False and again["cached"] is True
        assert again["text"] == "First"

        # Build a valid BMP of identical byte size with different pixel content and preserved mtime.
        replacement = tmp_path / "candidate.bmp"
        Image.new("RGB", (20, 20), color=(10, 20, 31)).save(replacement, format="BMP")
        alt_bytes = replacement.read_bytes()
        assert len(alt_bytes) == orig_stat.st_size
        target.write_bytes(alt_bytes)
        os.utime(target, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))

        replaced = ocr_utils.extract_text_from_image(str(target))
    assert replaced["cached"] is False
    assert replaced["text"] == "Second"
    assert mock_extract.call_count == 2


def test_ensure_rapidocr_models_resumes_partial_download(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "rapidocr_onnxruntime"
    pkg_dir.mkdir()
    (pkg_dir / "config.yaml").write_text("Global: {}", encoding="utf-8")
    user_models = tmp_path / "user_models"

    payload_by_url: dict[str, bytes] = {}
    patched_models: dict[str, dict[str, str]] = {}
    for key, spec in ocr_utils._RAPIDOCR_MODELS.items():
        data = f"full-onnx-payload-{key}-0123456789".encode()
        url = f"https://example.com/{spec['filename']}"
        payload_by_url[url] = data
        patched_models[key] = {
            "filename": spec["filename"],
            "url": url,
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    rec_url = patched_models["rec_model_path"]["url"]
    rec_data = payload_by_url[rec_url]
    split_at = len(rec_data) // 2
    assert split_at < 65536
    observed_ranges: list[str | None] = []
    call_phase = {"resuming": False}
    real_httpx_client = httpx.Client

    class _InterruptingByteStream(httpx.SyncByteStream):
        def __init__(self, first_chunk: bytes) -> None:
            self._first_chunk = first_chunk

        def __iter__(self) -> Iterator[bytes]:
            yield self._first_chunk
            raise httpx.ReadTimeout("Simulated mid-stream read timeout")

    def _transport_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == rec_url:
            range_hdr = request.headers.get("Range")
            observed_ranges.append(range_hdr)
            if not call_phase["resuming"]:
                return httpx.Response(
                    200,
                    stream=_InterruptingByteStream(rec_data[:split_at]),
                )
            assert range_hdr == f"bytes={split_at}-"
            return httpx.Response(
                206,
                headers={
                    "Content-Range": f"bytes {split_at}-{len(rec_data) - 1}/{len(rec_data)}"
                },
                content=rec_data[split_at:],
            )
        return httpx.Response(200, content=payload_by_url[url])

    def _client_factory(**kwargs: Any) -> httpx.Client:
        return real_httpx_client(
            transport=httpx.MockTransport(_transport_handler),
            **kwargs,
        )

    with (
        patch("app.utils.ocr._find_rapidocr_pkg_dir", return_value=str(pkg_dir)),
        patch("app.utils.ocr.USER_DATA_MODELS", str(user_models)),
        patch("app.utils.ocr._RAPIDOCR_MODELS", patched_models),
        patch("app.utils.ocr.httpx.Client", side_effect=_client_factory),
    ):
        assert ocr_utils._ensure_rapidocr_models() is False
        rec_part = user_models / f"{patched_models['rec_model_path']['filename']}.part"
        assert rec_part.is_file() and rec_part.read_bytes() == rec_data[:split_at]

        call_phase["resuming"] = True
        assert ocr_utils._ensure_rapidocr_models() is True

    assert observed_ranges == [None, f"bytes={split_at}-"]
    assert (
        user_models / patched_models["rec_model_path"]["filename"]
    ).read_bytes() == rec_data
    assert not list(user_models.glob("*.part"))


def test_ensure_rapidocr_models_per_request_timeout_and_416_retry(
    tmp_path: Path,
) -> None:
    pkg_dir = tmp_path / "rapidocr_onnxruntime"
    pkg_dir.mkdir()
    (pkg_dir / "config.yaml").write_text("Global: {}", encoding="utf-8")
    user_models = tmp_path / "user_models"
    user_models.mkdir()

    data = b"model-payload-for-416-retry"
    rec_spec = ocr_utils._RAPIDOCR_MODELS["rec_model_path"]
    patched_models = {
        "rec_model_path": {
            "filename": rec_spec["filename"],
            "url": f"https://example.com/{rec_spec['filename']}",
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    }
    patched_files = {"rec_model_path": rec_spec["filename"]}
    part_path = user_models / f"{rec_spec['filename']}.part"
    part_path.write_bytes(b"stale-oversized-partial-bytes-that-trigger-416")

    observed_timeouts: list[float | None] = []
    observed_ranges: list[str | None] = []
    now = [100.0]

    def _fake_monotonic() -> float:
        return now[0]

    def _transport_handler(request: httpx.Request) -> httpx.Response:
        observed_ranges.append(request.headers.get("Range"))
        timeout_ext = request.extensions.get("timeout", {})
        observed_timeouts.append(timeout_ext.get("read"))
        if request.headers.get("Range"):
            now[0] += 3.0
            return httpx.Response(416)
        return httpx.Response(200, content=data)

    real_httpx_client = httpx.Client

    def _client_factory(**kwargs: Any) -> httpx.Client:
        return real_httpx_client(
            transport=httpx.MockTransport(_transport_handler),
            **kwargs,
        )

    with (
        patch("app.utils.ocr._find_rapidocr_pkg_dir", return_value=str(pkg_dir)),
        patch("app.utils.ocr.USER_DATA_MODELS", str(user_models)),
        patch("app.utils.ocr._RAPIDOCR_MODELS", patched_models),
        patch("app.utils.ocr._RAPIDOCR_MODEL_FILES", patched_files),
        patch("app.utils.ocr.time.monotonic", side_effect=_fake_monotonic),
        patch("app.utils.ocr.httpx.Client", side_effect=_client_factory),
    ):
        assert ocr_utils._ensure_rapidocr_models(timeout=10.0) is True

    assert observed_ranges == [
        f"bytes={len(b'stale-oversized-partial-bytes-that-trigger-416')}-",
        None,
    ]
    assert len(observed_timeouts) == 2
    assert observed_timeouts[0] == pytest.approx(10.0)
    assert observed_timeouts[1] == pytest.approx(7.0)
    assert (user_models / rec_spec["filename"]).read_bytes() == data
    assert not part_path.exists()


def test_extract_skips_cache_write_when_revalidation_exceeds_deadline(
    temp_image: str,
) -> None:
    ocr_utils._ocr_result_cache.clear()
    now = [100.0]

    def fake_clock() -> float:
        return now[0]

    def _slow_extract(*_args: Any, **_kwargs: Any) -> tuple[str, list[Any]]:
        now[0] += 1.0
        return ("Completed OCR", [])

    with (
        patch("app.utils.ocr._OCR_OPERATION_TIMEOUT_SEC", 1.0),
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "rapid_ocr"},
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch("app.utils.ocr._extract_rapidocr", side_effect=_slow_extract),
        patch(
            "app.utils.ocr.hashlib.blake2b",
            side_effect=AssertionError("Should not re-hash after deadline"),
        ),
    ):
        res = ocr_utils.extract_text_from_image(temp_image, clock=fake_clock)

    assert res["text"] == "Completed OCR"
    assert res["cached"] is False
    assert len(ocr_utils._ocr_result_cache) == 0


def test_extract_skips_cache_write_when_file_changes_during_ocr(
    tmp_path: Path,
) -> None:
    ocr_utils._ocr_result_cache.clear()
    target = tmp_path / "changing.bmp"
    Image.new("RGB", (20, 20), color=(1, 2, 3)).save(target, format="BMP")
    replacement = tmp_path / "new.bmp"
    Image.new("RGB", (20, 20), color=(4, 5, 6)).save(replacement, format="BMP")

    calls = {"count": 0}

    def _mutate_during_ocr(*_args: Any, **_kwargs: Any) -> tuple[str, list[Any]]:
        calls["count"] += 1
        if calls["count"] == 1:
            target.write_bytes(replacement.read_bytes())
            return ("Mutated", [])
        return ("Fresh", [])

    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "rapid_ocr"},
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_rapidocr",
            side_effect=_mutate_during_ocr,
        ) as mock_extract,
    ):
        first = ocr_utils.extract_text_from_image(str(target))
        assert first["text"] == "Mutated"
        assert len(ocr_utils._ocr_result_cache) == 0

        second = ocr_utils.extract_text_from_image(str(target))
        assert second["cached"] is False
        assert second["text"] == "Fresh"
    assert mock_extract.call_count == 2


def test_extract_text_in_memory_cache(temp_image: str) -> None:
    ocr_utils._ocr_result_cache.clear()
    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "rapid_ocr"},
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=(
                "Cached Text",
                [{"text": "Cached Text", "confidence": 0.9, "box": [0, 0, 10, 10]}],
            ),
        ) as mock_extract,
    ):
        first = ocr_utils.extract_text_from_image(temp_image)
        second = ocr_utils.extract_text_from_image(temp_image)
    assert first["cached"] is False
    assert second["cached"] is True
    assert first["text"] == second["text"] == "Cached Text"
    assert first["lines"] == second["lines"]
    assert first["engine_used"] == second["engine_used"] == "rapid_ocr"
    assert mock_extract.call_count == 1


def test_live_native_os_ocr_smoke(temp_image: str) -> None:
    if sys.platform == "win32":
        try:
            text, lines = ocr_utils._extract_windows_ocr(temp_image)
        except RuntimeError as exc:
            if "No user profile OCR languages available" in str(exc):
                pytest.skip("No Windows OCR language pack installed on runner")
            raise
        assert isinstance(text, str) and isinstance(lines, list)
    elif sys.platform == "darwin":
        text, lines = ocr_utils._extract_apple_vision(temp_image)
        assert isinstance(text, str) and isinstance(lines, list)
    else:
        pytest.skip("Native OS OCR smoke test applies only to Windows and macOS")
