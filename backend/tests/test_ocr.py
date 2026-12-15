import base64
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.config.settings import DATABASE_PATH
from app.utils import ocr as ocr_utils
from main import app

client = TestClient(app)


def insert_test_image(image_id: str, path: str = ""):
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
def cleanup_test_ocr_images():
    yield
    conn = sqlite3.connect(DATABASE_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("""
        DELETE FROM images
        WHERE id LIKE 'test-image-ocr-%' OR id LIKE 'img-receipt-%'
           OR id LIKE 'unit-test-ocr-%' OR id LIKE 'img-get-ocr-%'
           OR id LIKE 'img-del-ocr-%' OR id LIKE 'batch-ocr-%'
           OR id LIKE 'img-trigger-%' OR id LIKE 'img-search-full-%'
        """)
    conn.commit()
    conn.close()


@pytest.fixture
def temp_image():
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        img = Image.new("RGB", (300, 100), color=(255, 255, 255))
        ImageDraw.Draw(img).text((20, 30), "HELLO PICTOPY", fill=(0, 0, 0))
        img.save(f.name)
        path = f.name
    yield path
    if os.path.exists(path):
        os.remove(path)


def test_get_ocr_status():
    res = client.get("/ocr/status")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert "available" in body["data"]
    assert "supported_engines" in body["data"]


def test_extract_missing_parameters():
    res = client.post("/ocr/extract", json={})
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert detail["success"] is False and "must be provided" in detail["message"]


def test_extract_unindexed_image_path_rejected():
    bad_path = "/path/does/not/exist/image_test_123.jpg"
    res = client.post("/ocr/extract", json={"image_path": bad_path})
    assert res.status_code == 403
    detail = res.json()["detail"]
    assert detail["success"] is False and bad_path not in detail["message"]


def test_extract_nonexistent_image_in_indexed_folder(tmp_path):
    missing = str(tmp_path / "missing_image.png")
    with patch("app.routes.ocr.db_get_all_folders", return_value=[str(tmp_path)]):
        res = client.post("/ocr/extract", json={"image_path": missing})
    assert res.status_code == 404
    detail = res.json()["detail"]
    assert detail["success"] is False and missing not in detail["message"]


def test_extract_invalid_image_id_does_not_fallback_to_path(temp_image):
    res = client.post(
        "/ocr/extract",
        json={"image_id": "nonexistent-id-999", "image_path": temp_image},
    )
    assert res.status_code == 404 and res.json()["detail"]["success"] is False


def test_extract_returns_500_when_engine_fails(temp_image):
    image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(image_id, temp_image)
    with patch(
        "app.routes.ocr.extract_text_from_image",
        return_value={"text": "", "lines": [], "engine_used": "failed"},
    ):
        res = client.post("/ocr/extract", json={"image_id": image_id})
    assert res.status_code == 500
    assert res.json()["detail"]["message"] == "OCR extraction failed"


def test_extract_text_success_and_cache(temp_image):
    image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(image_id, temp_image)
    payload = {"image_id": image_id, "image_path": temp_image}
    first = client.post("/ocr/extract", json=payload).json()
    repeat = client.post("/ocr/extract", json=payload).json()
    assert first["success"] is True and first["data"]["cached"] is False
    assert first["data"]["text"] != "" and len(first["data"]["lines"]) > 0
    assert repeat["success"] is True and repeat["data"]["cached"] is False
    assert repeat["data"]["text"] == first["data"]["text"]
    assert len(repeat["data"]["lines"]) == len(first["data"]["lines"])


def test_rapidocr_engine_integration(temp_image):
    if not ocr_utils.is_rapidocr_available():
        pytest.skip("RapidOCR is not installed in current environment")
    text, lines = ocr_utils._extract_rapidocr(temp_image)
    assert isinstance(text, str) and isinstance(lines, list)
    if lines:
        assert "text" in lines[0] and "confidence" in lines[0]


def test_apple_vision_detection_and_extraction(temp_image):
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


def test_rapidocr_does_not_retry_inference_failure(temp_image):
    mock_engine = MagicMock(side_effect=RuntimeError("Inference failed"))
    with (
        patch("app.utils.ocr._get_rapid_ocr_engine", return_value=mock_engine),
        pytest.raises(RuntimeError, match="Inference failed"),
    ):
        ocr_utils._extract_rapidocr(temp_image)
    assert mock_engine.call_count == 1


def test_rapidocr_falls_back_to_path_on_image_open_error(temp_image):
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


def test_rapidocr_preprocessing_bgr_transparency_and_grayscale(tmp_path):
    def _run(pil_img, name):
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


def test_windows_ocr_detection_and_extraction(temp_image):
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
def test_native_engine_fallback_to_rapidocr(temp_image, active_engine, patch_target):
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


def test_extract_with_image_id_only(temp_image):
    image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(image_id, temp_image)
    res = client.post("/ocr/extract", json={"image_id": image_id})
    assert res.status_code == 200 and res.json()["data"]["image_id"] == image_id


def test_rapidocr_unavailable_when_models_missing(tmp_path):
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


def test_windows_ocr_script_handles_max_dimension_and_pixel_format():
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


def test_windows_ocr_transcodes_non_wic_image_and_sets_devnull_stdin(tmp_path):
    webp_path = str(tmp_path / "sample.webp")
    Image.new("RGB", (40, 20), color=(255, 255, 255)).save(webp_path, format="WEBP")
    ps_path = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    captured_paths: list[str] = []

    def _fake_run(_cmd, **kwargs):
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
    temp_image,
):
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


def test_ensure_rapidocr_models_downloads_and_verifies_sha256(tmp_path):
    import hashlib

    pkg_dir = tmp_path / "rapidocr_onnxruntime"
    pkg_dir.mkdir()
    (pkg_dir / "config.yaml").write_text("Global: {}", encoding="utf-8")
    user_models = tmp_path / "user_models"

    payload_by_url = {}
    patched_models = {}
    for key, spec in ocr_utils._RAPIDOCR_MODELS.items():
        data = f"onnx-bytes-{key}".encode("utf-8")
        url = f"https://example.com/{spec['filename']}"
        payload_by_url[url] = data
        patched_models[key] = {
            "filename": spec["filename"],
            "url": url,
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    class _FakeStreamResp:
        def __init__(self, body: bytes):
            self._body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self, chunk_size=65536):
            yield self._body

    class _FakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, _method, url):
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


def test_ensure_rapidocr_models_cleans_part_file_on_hash_mismatch(tmp_path):
    pkg_dir = tmp_path / "rapidocr_onnxruntime"
    pkg_dir.mkdir()
    (pkg_dir / "config.yaml").write_text("Global: {}", encoding="utf-8")
    user_models = tmp_path / "user_models"

    class _FakeStreamResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self, chunk_size=65536):
            yield b"corrupted-bytes"

    class _FakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, _method, _url):
            return _FakeStreamResp()

    with (
        patch("app.utils.ocr._find_rapidocr_pkg_dir", return_value=str(pkg_dir)),
        patch("app.utils.ocr.USER_DATA_MODELS", str(user_models)),
        patch("app.utils.ocr.httpx.Client", _FakeClient),
    ):
        assert ocr_utils._ensure_rapidocr_models() is False
        assert not list(user_models.glob("*.onnx"))
        assert not list(user_models.glob("*.part"))


def test_windows_ocr_failure_downloads_and_falls_back_to_rapidocr(temp_image):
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


def test_extract_returns_500_with_error_detail_when_provided(temp_image):
    image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(image_id, temp_image)
    with patch(
        "app.routes.ocr.extract_text_from_image",
        return_value={
            "text": "",
            "lines": [],
            "engine_used": "failed",
            "error": f"Windows Media OCR failed on {temp_image}",
        },
    ):
        res = client.post("/ocr/extract", json={"image_id": image_id})
    assert res.status_code == 500
    msg = res.json()["detail"]["message"]
    assert msg.startswith("OCR extraction failed: Windows Media OCR failed on ")
    assert temp_image not in msg and os.path.basename(temp_image) in msg


def test_native_ocr_subprocess_timeout_and_invalid_json(temp_image):
    with (
        patch(
            "app.utils.ocr.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd=["test"], timeout=60),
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


def test_extract_text_in_memory_cache(temp_image):
    ocr_utils._ocr_result_cache.clear()
    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "rapid_ocr"},
        ),
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=(
                "Cached Text",
                [{"text": "Cached Text", "confidence": 0.9, "box": [0, 0, 10, 10]}],
            ),
        ) as mock_extract,
    ):
        assert ocr_utils.extract_text_from_image(
            temp_image
        ) == ocr_utils.extract_text_from_image(temp_image)
    assert mock_extract.call_count == 1


def test_live_native_os_ocr_smoke(temp_image):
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
