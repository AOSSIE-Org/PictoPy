import os
import sqlite3
import tempfile
import uuid
import json
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config.settings import DATABASE_PATH
from main import app

client = TestClient(app)


def insert_test_image(image_id: str, path: str = ""):

    conn = sqlite3.connect(DATABASE_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    cursor = conn.cursor()
    metadata = json.dumps(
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
    cursor.execute(
        """
        INSERT OR IGNORE INTO images (id, path, thumbnailPath, metadata)
        VALUES (?, ?, ?, ?)
        """,
        (
            image_id,
            path or f"/test/path/{image_id}.png",
            f"/thumb/{image_id}.png",
            metadata,
        ),
    )
    conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def cleanup_test_ocr_images():
    yield
    conn = sqlite3.connect(DATABASE_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    cursor = conn.cursor()
    cursor.execute(
        """
        DELETE FROM images
        WHERE id LIKE 'test-image-ocr-%'
           OR id LIKE 'img-receipt-%'
           OR id LIKE 'unit-test-ocr-%'
           OR id LIKE 'img-get-ocr-%'
           OR id LIKE 'img-del-ocr-%'
           OR id LIKE 'batch-ocr-%'
           OR id LIKE 'img-trigger-%'
           OR id LIKE 'img-search-full-%'
        """
    )
    conn.commit()
    conn.close()


@pytest.fixture
def temp_image():
    """Create a temporary test image file with text."""
    from PIL import ImageDraw

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        img = Image.new("RGB", (300, 100), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((20, 30), "HELLO PICTOPY", fill=(0, 0, 0))
        img.save(f.name)
        temp_path = f.name

    yield temp_path

    if os.path.exists(temp_path):
        os.remove(temp_path)


def test_get_ocr_status():
    response = client.get("/ocr/status")
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "available" in data["data"]
    assert "supported_engines" in data["data"]


def test_extract_missing_parameters():
    response = client.post("/ocr/extract", json={})
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["success"] is False
    assert "must be provided" in detail["message"]


def test_extract_unindexed_image_path_rejected():
    unindexed_path = "/path/does/not/exist/image_test_123.jpg"
    response = client.post(
        "/ocr/extract",
        json={"image_path": unindexed_path},
    )
    assert response.status_code == 403
    detail = response.json()["detail"]
    assert detail["success"] is False
    assert unindexed_path not in detail["message"]


def test_extract_nonexistent_image_in_indexed_folder():
    from unittest.mock import patch

    with tempfile.TemporaryDirectory() as tmpdir:
        missing_path = os.path.join(tmpdir, "missing_image.png")
        with patch("app.routes.ocr.db_get_all_folders", return_value=[tmpdir]):
            response = client.post(
                "/ocr/extract",
                json={"image_path": missing_path},
            )
    assert response.status_code == 404
    detail = response.json()["detail"]
    assert detail["success"] is False
    assert missing_path not in detail["message"]


def test_extract_invalid_image_id_does_not_fallback_to_path(temp_image):
    response = client.post(
        "/ocr/extract",
        json={"image_id": "nonexistent-id-999", "image_path": temp_image},
    )
    assert response.status_code == 404
    assert response.json()["detail"]["success"] is False


def test_extract_returns_500_when_engine_fails(temp_image):
    from unittest.mock import patch

    test_image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(test_image_id, temp_image)

    with patch(
        "app.routes.ocr.extract_text_from_image",
        return_value={"text": "", "lines": [], "engine_used": "failed"},
    ):
        response = client.post(
            "/ocr/extract",
            json={"image_id": test_image_id},
        )
    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail["success"] is False
    assert detail["message"] == "OCR extraction failed"


def test_cors_restricts_unknown_origins():
    allowed_resp = client.get(
        "/ocr/status",
        headers={"Origin": "http://localhost:1420"},
    )
    assert allowed_resp.headers.get("access-control-allow-origin") == (
        "http://localhost:1420"
    )

    blocked_resp = client.get(
        "/ocr/status",
        headers={"Origin": "https://evil.example.com"},
    )
    assert "access-control-allow-origin" not in blocked_resp.headers


def test_extract_text_success_and_cache(temp_image):
    # Test extract with path and unique image_id
    test_image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(test_image_id, temp_image)
    response = client.post(
        "/ocr/extract",
        json={
            "image_id": test_image_id,
            "image_path": temp_image,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["data"]["cached"] is False
    assert data["data"]["text"] != ""
    assert len(data["data"]["lines"]) > 0

    # Repeat call processes in real-time without DB caching
    repeat_response = client.post(
        "/ocr/extract",
        json={
            "image_id": test_image_id,
            "image_path": temp_image,
        },
    )
    assert repeat_response.status_code == 200
    repeat_data = repeat_response.json()
    assert repeat_data["success"] is True
    assert repeat_data["data"]["cached"] is False
    assert repeat_data["data"]["text"] == data["data"]["text"]
    assert len(repeat_data["data"]["lines"]) == len(data["data"]["lines"])


def test_rapidocr_engine_integration():
    from PIL import ImageDraw

    from app.utils.ocr import _extract_rapidocr, is_rapidocr_available

    if not is_rapidocr_available():
        pytest.skip("RapidOCR is not installed in current environment")

    # Create an image with readable text drawn on it
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        img = Image.new("RGB", (300, 100), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((20, 30), "HELLO PICTOPY", fill=(0, 0, 0))
        img.save(f.name)
        img_path = f.name

    try:
        text, lines = _extract_rapidocr(img_path)
        assert isinstance(text, str)
        assert isinstance(lines, list)
        if lines:
            assert "text" in lines[0]
            assert "confidence" in lines[0]
    finally:
        if os.path.exists(img_path):
            os.remove(img_path)


def test_apple_vision_detection_and_extraction(temp_image):
    """Test macOS Apple Vision availability check and text extraction."""
    from unittest.mock import MagicMock, patch
    from app.utils.ocr import _extract_apple_vision, is_apple_vision_available

    with patch("sys.platform", "darwin"), patch(
        "importlib.util.find_spec", return_value=True
    ):
        assert is_apple_vision_available() is True

    with patch("sys.platform", "linux"):
        assert is_apple_vision_available() is False

    mock_candidate = MagicMock()
    mock_candidate.string.return_value = "Apple Vision Text"
    mock_candidate.confidence.return_value = 0.99

    mock_obs = MagicMock()
    mock_obs.topCandidates_.return_value = [mock_candidate]
    mock_bbox = MagicMock()
    mock_bbox.origin.x = 0.1
    mock_bbox.origin.y = 0.2
    mock_bbox.size.width = 0.5
    mock_bbox.size.height = 0.3
    mock_obs.boundingBox.return_value = mock_bbox

    mock_request = MagicMock()
    mock_request.results.return_value = [mock_obs]

    mock_vision = MagicMock()
    mock_vision.VNRecognizeTextRequest.alloc().init.return_value = mock_request

    mock_handler = MagicMock()
    mock_handler.performRequests_error_.return_value = (True, None)
    mock_vision.VNImageRequestHandler.alloc().initWithURL_options_.return_value = (
        mock_handler
    )

    mock_foundation = MagicMock()

    modules = {
        "Vision": mock_vision,
        "Foundation": mock_foundation,
    }

    with patch.dict("sys.modules", modules):
        text, lines = _extract_apple_vision(temp_image)
        assert text == "Apple Vision Text"
        assert len(lines) == 1
        assert lines[0]["text"] == "Apple Vision Text"
        assert lines[0]["confidence"] == 0.99
        assert lines[0]["box"] is not None
        assert len(lines[0]["box"]) == 4

        mock_handler.performRequests_error_.return_value = (False, "Vision NSError")
        with pytest.raises(RuntimeError, match="Vision NSError"):
            _extract_apple_vision(temp_image)


def test_rapidocr_does_not_retry_inference_failure(temp_image):
    """Inference errors must propagate without retrying with raw image path."""
    from unittest.mock import MagicMock, patch
    from app.utils.ocr import _extract_rapidocr

    mock_engine = MagicMock(side_effect=RuntimeError("Inference failed"))
    with (
        patch("app.utils.ocr._get_rapid_ocr_engine", return_value=mock_engine),
        pytest.raises(RuntimeError, match="Inference failed"),
    ):
        _extract_rapidocr(temp_image)

    assert mock_engine.call_count == 1


def test_rapidocr_falls_back_to_path_on_image_open_error(temp_image):
    """Image loading errors fall back to passing the path once to RapidOCR."""
    from unittest.mock import MagicMock, patch
    from app.utils.ocr import _extract_rapidocr

    mock_engine = MagicMock(
        return_value=([[[[0, 0], [10, 0], [10, 10], [0, 10]], "Fallback", 0.9]], None)
    )
    with (
        patch("app.utils.ocr._get_rapid_ocr_engine", return_value=mock_engine),
        patch("app.utils.ocr.Image.open", side_effect=OSError("PIL decode error")),
    ):
        text, lines = _extract_rapidocr(temp_image)

    assert mock_engine.call_count == 1
    assert mock_engine.call_args[0][0] == temp_image
    assert text == "Fallback"
    assert len(lines) == 1


def test_rapidocr_preprocessing_bgr_transparency_and_grayscale():
    """Verify RGB->contiguous BGR, RGBA alpha compositing, and unchanged grayscale."""
    from unittest.mock import MagicMock, patch

    from app.utils.ocr import _extract_rapidocr

    def _run_with_image(pil_img, suffix=".png"):
        mock_engine = MagicMock(return_value=([], None))
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            pil_img.save(f.name)
            path = f.name
        try:
            with patch("app.utils.ocr._get_rapid_ocr_engine", return_value=mock_engine):
                _extract_rapidocr(path)
        finally:
            if os.path.exists(path):
                os.remove(path)
        return mock_engine.call_args[0][0]

    # 1. Color RGB image -> contiguous BGR
    rgb_img = Image.new("RGB", (4, 4), color=(10, 20, 30))
    bgr_arr = _run_with_image(rgb_img)
    assert bgr_arr.shape == (4, 4, 3)
    assert bgr_arr.flags["C_CONTIGUOUS"]
    assert tuple(bgr_arr[0, 0]) == (30, 20, 10)

    # 2. Transparent RGBA image (0, 0, 0, 0) -> composited onto white, then BGR
    rgba_img = Image.new("RGBA", (4, 4), color=(0, 0, 0, 0))
    rgba_arr = _run_with_image(rgba_img)
    assert rgba_arr.shape == (4, 4, 3)
    assert rgba_arr.flags["C_CONTIGUOUS"]
    assert tuple(rgba_arr[0, 0]) == (255, 255, 255)

    # 3. Grayscale 'L' image -> 2D grayscale array unchanged
    gray_img = Image.new("L", (4, 4), color=128)
    gray_arr = _run_with_image(gray_img)
    assert gray_arr.shape == (4, 4)
    assert gray_arr[0, 0] == 128


def test_windows_ocr_detection_and_extraction(temp_image):
    """Test Windows Media OCR availability check and text extraction."""
    from unittest.mock import AsyncMock, MagicMock, patch
    from app.utils.ocr import _extract_windows_ocr, is_windows_ocr_available

    with patch("sys.platform", "win32"), patch(
        "importlib.util.find_spec", return_value=True
    ):
        assert is_windows_ocr_available() is True

    with patch("sys.platform", "linux"):
        assert is_windows_ocr_available() is False

    mock_word = MagicMock()
    mock_word.bounding_rect.x = 10
    mock_word.bounding_rect.y = 20
    mock_word.bounding_rect.width = 100
    mock_word.bounding_rect.height = 30

    mock_line = MagicMock()
    mock_line.text = "Windows Recognized Text"
    mock_line.words = [mock_word]
    mock_result = MagicMock()
    mock_result.lines = [mock_line]

    mock_ocr_instance = MagicMock()
    mock_ocr_instance.recognize_async = AsyncMock(return_value=mock_result)

    mock_ocr_mod = MagicMock()
    mock_ocr_mod.OcrEngine.try_create_from_user_profile_languages.return_value = (
        mock_ocr_instance
    )

    mock_file = MagicMock()
    mock_file.open_async = AsyncMock(return_value=MagicMock())
    mock_storage = MagicMock()
    mock_storage.StorageFile.get_file_from_path_async = AsyncMock(
        return_value=mock_file
    )

    mock_decoder = MagicMock()
    mock_decoder.get_software_bitmap_async = AsyncMock(return_value=MagicMock())
    mock_imaging = MagicMock()
    mock_imaging.BitmapDecoder.create_async = AsyncMock(return_value=mock_decoder)

    modules = {
        "winsdk": MagicMock(),
        "winsdk.windows": MagicMock(),
        "winsdk.windows.graphics": MagicMock(),
        "winsdk.windows.graphics.imaging": mock_imaging,
        "winsdk.windows.media": MagicMock(),
        "winsdk.windows.media.ocr": mock_ocr_mod,
        "winsdk.windows.storage": mock_storage,
    }

    with patch.dict("sys.modules", modules):
        text, lines = _extract_windows_ocr(temp_image)
        assert text == "Windows Recognized Text"
        assert len(lines) == 1
        assert lines[0]["text"] == "Windows Recognized Text"
        assert lines[0]["confidence"] == 1.0
        assert lines[0]["box"] == [10, 20, 100, 30]


def test_native_engine_fallback_to_rapidocr(temp_image):
    """Test that failure in a native engine triggers fallback to RapidOCR."""
    from unittest.mock import patch
    from app.utils.ocr import extract_text_from_image

    fallback_lines = [
        {"text": "Fallback Line", "confidence": 0.98, "box": [10, 20, 100, 30]}
    ]

    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "apple_vision"},
        ),
        patch(
            "app.utils.ocr._extract_apple_vision",
            side_effect=RuntimeError("Apple Vision framework crashed"),
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=("Fallback Line", fallback_lines),
        ),
    ):
        result = extract_text_from_image(temp_image)
        assert result["engine_used"] == "rapid_ocr"
        assert result["text"] == "Fallback Line"
        assert result["lines"] == fallback_lines


def test_windows_ocr_fallback_to_rapidocr(temp_image):
    """Test that failure in Windows OCR triggers fallback to RapidOCR."""
    from unittest.mock import patch
    from app.utils.ocr import extract_text_from_image

    fallback_lines = [
        {"text": "Win Fallback Line", "confidence": 0.95, "box": [5, 10, 80, 25]}
    ]

    with (
        patch(
            "app.utils.ocr.get_ocr_engine_status",
            return_value={"active_engine": "windows_media_ocr"},
        ),
        patch(
            "app.utils.ocr._extract_windows_ocr",
            side_effect=RuntimeError("Windows Media OCR failed"),
        ),
        patch("app.utils.ocr.is_rapidocr_available", return_value=True),
        patch(
            "app.utils.ocr._extract_rapidocr",
            return_value=("Win Fallback Line", fallback_lines),
        ),
    ):
        result = extract_text_from_image(temp_image)
        assert result["engine_used"] == "rapid_ocr"
        assert result["text"] == "Win Fallback Line"
        assert result["lines"] == fallback_lines


def test_extract_with_image_id_only(temp_image):
    """Test extracting OCR text providing only valid image_id without path."""
    test_image_id = f"test-image-ocr-{uuid.uuid4().hex[:8]}"
    insert_test_image(test_image_id, temp_image)

    response = client.post(
        "/ocr/extract",
        json={"image_id": test_image_id},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["data"]["image_id"] == test_image_id
