from __future__ import annotations

import importlib.util
import os
import sys
import threading
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from app.logging.setup_logging import get_logger

logger = get_logger(__name__)

_rapid_ocr_instance: Any = None
_rapid_ocr_lock = threading.Lock()


class OCRNotAvailableError(Exception):
    """Raised when no OCR engine or model is available."""


def is_apple_vision_available() -> bool:
    """Check if macOS Apple Vision framework is available."""
    if sys.platform != "darwin":
        return False
    return importlib.util.find_spec("Vision") is not None


def is_windows_ocr_available() -> bool:
    """Check if Windows Media OCR is available."""
    if sys.platform != "win32":
        return False
    return importlib.util.find_spec("winsdk") is not None


def is_rapidocr_available() -> bool:
    """Check if RapidOCR ONNX engine is installed and available."""
    return importlib.util.find_spec("rapidocr_onnxruntime") is not None


def _get_rapid_ocr_engine() -> Any:
    global _rapid_ocr_instance
    if _rapid_ocr_instance is None:
        with _rapid_ocr_lock:
            if _rapid_ocr_instance is None:
                from rapidocr_onnxruntime import RapidOCR

                _rapid_ocr_instance = RapidOCR()
    return _rapid_ocr_instance


def get_ocr_engine_status() -> dict[str, Any]:
    """Inspect system capabilities and return available OCR engines."""
    apple_vision = is_apple_vision_available()
    win_ocr = is_windows_ocr_available()
    rapid_ocr = is_rapidocr_available()

    supported = []
    active_engine: str | None = None

    if apple_vision:
        supported.append("apple_vision")
        active_engine = "apple_vision"
    elif win_ocr:
        supported.append("windows_media_ocr")
        active_engine = "windows_media_ocr"

    if rapid_ocr:
        supported.append("rapid_ocr")
        if not active_engine:
            active_engine = "rapid_ocr"

    has_engine = active_engine is not None
    return {
        "available": has_engine,
        "active_engine": active_engine,
        "supported_engines": supported,
        "model_installed": rapid_ocr or apple_vision or win_ocr,
    }


def _extract_apple_vision(image_path: str) -> tuple[str, list[dict[str, Any]]]:
    """Extract text and bounding boxes using macOS Vision framework."""
    import Vision  # type: ignore
    from Foundation import NSURL  # type: ignore

    img_w, img_h = 0, 0
    try:
        with Image.open(image_path) as img:
            transposed = ImageOps.exif_transpose(img)
            img_w, img_h = transposed.size
    except Exception as e:
        logger.warning(
            f"Failed to read image dimensions for Vision bounding boxes: {e}"
        )

    url = NSURL.fileURLWithPath_(image_path)
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)

    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
    success, error = handler.performRequests_error_([request], None)
    if not success:
        detail = f": {error}" if error is not None else ""
        raise RuntimeError(f"Apple Vision performRequests failed{detail}")

    results = request.results() or []
    lines: list[dict[str, Any]] = []
    text_parts: list[str] = []

    for observation in results:
        top_candidate = observation.topCandidates_(1)
        if top_candidate:
            string = top_candidate[0].string()
            confidence = float(top_candidate[0].confidence())
            if not string:
                continue

            text_parts.append(string)

            flat_box: list[int] | None = None
            if img_w > 0 and img_h > 0:
                try:
                    bbox = observation.boundingBox()
                    x = int(bbox.origin.x * img_w)
                    w = int(bbox.size.width * img_w)
                    h = int(bbox.size.height * img_h)
                    y = int((1.0 - bbox.origin.y - bbox.size.height) * img_h)
                    flat_box = [x, y, w, h]
                except Exception:
                    flat_box = None

            lines.append(
                {"text": string, "confidence": round(confidence, 4), "box": flat_box}
            )

    full_text = "\n".join(text_parts)
    return full_text, lines


def _extract_windows_ocr(image_path: str) -> tuple[str, list[dict[str, Any]]]:
    """Extract text and bounding boxes using Windows.Media.Ocr built-in model."""
    try:
        import asyncio

        from winsdk.windows.graphics.imaging import BitmapDecoder  # type: ignore
        from winsdk.windows.media.ocr import OcrEngine  # type: ignore
        from winsdk.windows.storage import StorageFile  # type: ignore

        async def _run_win_ocr():
            normalized_path = os.path.normpath(os.path.abspath(image_path))
            file = await StorageFile.get_file_from_path_async(normalized_path)
            stream = await file.open_async(0)
            decoder = await BitmapDecoder.create_async(stream)
            bitmap = await decoder.get_software_bitmap_async()
            engine = OcrEngine.try_create_from_user_profile_languages()
            if not engine:
                raise RuntimeError("No user profile OCR languages available in Windows")
            result = await engine.recognize_async(bitmap)
            lines = []
            text_parts = []
            for line in result.lines:
                line_text = str(line.text).strip()
                if line_text:
                    text_parts.append(line_text)
                    flat_box: list[int] | None = None
                    try:
                        words = getattr(line, "words", None)
                        if words:
                            xs = [w.bounding_rect.x for w in words]
                            ys = [w.bounding_rect.y for w in words]
                            rights = [
                                w.bounding_rect.x + w.bounding_rect.width for w in words
                            ]
                            bottoms = [
                                w.bounding_rect.y + w.bounding_rect.height
                                for w in words
                            ]
                            min_x = int(min(xs))
                            min_y = int(min(ys))
                            max_x = int(max(rights))
                            max_y = int(max(bottoms))
                            flat_box = [min_x, min_y, max_x - min_x, max_y - min_y]
                    except Exception:
                        flat_box = None

                    lines.append(
                        {"text": line_text, "confidence": 1.0, "box": flat_box}
                    )
            return "\n".join(text_parts), lines

        return asyncio.run(_run_win_ocr())
    except Exception as e:
        logger.warning(f"Windows Media OCR failed: {e}")
        raise RuntimeError(f"Windows Media OCR failed: {e}") from e


def _extract_rapidocr(image_path: str) -> tuple[str, list[dict[str, Any]]]:
    """Extract text and bounding boxes using RapidOCR on-device ONNX engine."""
    engine = _get_rapid_ocr_engine()
    ocr_input: Any = image_path

    # Load with PIL and apply EXIF orientation transpose so coordinates match browser display
    try:
        with Image.open(image_path) as img:
            transposed = ImageOps.exif_transpose(img)
            has_transparency = (
                transposed.mode in ("RGBA", "LA")
                or (transposed.mode == "P" and "transparency" in transposed.info)
                or bool(getattr(transposed, "has_transparency_data", False))
            )
            if transposed.mode in ("L", "1") and not has_transparency:
                gray_img = (
                    transposed.convert("L") if transposed.mode == "1" else transposed
                )
                ocr_input = np.ascontiguousarray(np.array(gray_img))
            else:
                if has_transparency:
                    rgba_img = transposed.convert("RGBA")
                    background = Image.new("RGBA", rgba_img.size, (255, 255, 255, 255))
                    rgb_img = Image.alpha_composite(background, rgba_img).convert("RGB")
                else:
                    rgb_img = transposed.convert("RGB")
                # RapidOCR assumes 3-channel ndarrays are BGR; swap from PIL RGB
                ocr_input = np.ascontiguousarray(np.array(rgb_img)[..., ::-1])
    except Exception as e:
        logger.warning(
            f"Failed to load image with EXIF transpose, falling back to path: {e}"
        )

    with _rapid_ocr_lock:
        result, _ = engine(ocr_input)

    if not result:
        return "", []

    lines: list[dict[str, Any]] = []
    text_parts: list[str] = []

    for item in result:
        box = item[0]
        text = str(item[1]).strip()
        score = float(item[2])
        if text:
            text_parts.append(text)
            flat_box: list[int] | None = None
            if box and isinstance(box, (list, tuple)):
                try:
                    xs = [pt[0] for pt in box]
                    ys = [pt[1] for pt in box]
                    min_x, max_x = int(min(xs)), int(max(xs))
                    min_y, max_y = int(min(ys)), int(max(ys))
                    flat_box = [min_x, min_y, max_x - min_x, max_y - min_y]
                except Exception:
                    flat_box = None
            lines.append({"text": text, "confidence": round(score, 4), "box": flat_box})

    return "\n".join(text_parts), lines


def extract_text_from_image(image_path: str) -> dict[str, Any]:
    """
    Perform OCR on the specified image using the best available engine.

    Returns:
        dict with text, lines, and engine_used.
    """
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Image not found at path: {image_path}")

    try:
        with Image.open(image_path) as img:
            img.verify()
    except (OSError, ValueError) as e:
        raise ValueError(f"Invalid or corrupted image file: {e}")

    status = get_ocr_engine_status()
    engine = status["active_engine"]

    if not engine:
        raise OCRNotAvailableError(
            "No OCR engine is available. Please install an OCR engine or model."
        )

    full_text = ""
    lines: list[dict[str, Any]] = []

    if engine == "apple_vision":
        try:
            full_text, lines = _extract_apple_vision(image_path)
        except Exception as e:
            logger.warning(f"Apple Vision extraction failed: {e}")
            engine = "failed"
    elif engine == "windows_media_ocr":
        try:
            full_text, lines = _extract_windows_ocr(image_path)
        except Exception as e:
            logger.warning(f"Windows OCR extraction failed: {e}")
            engine = "failed"

    # Run RapidOCR if primary engine or as fallback when a native engine fails
    if engine == "rapid_ocr" or (engine == "failed" and is_rapidocr_available()):
        try:
            full_text, lines = _extract_rapidocr(image_path)
            engine = "rapid_ocr"
        except Exception as e:
            logger.warning(f"RapidOCR extraction failed: {e}")
            engine = "failed"

    return {
        "text": full_text,
        "lines": lines,
        "engine_used": engine,
    }
