from __future__ import annotations

from collections import OrderedDict
import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from app.logging.setup_logging import get_logger
from app.models.model_registry import USER_DATA_MODELS

logger = get_logger(__name__)

_rapid_ocr_instance: Any = None
_rapid_ocr_lock = threading.Lock()
_ocr_cache_lock = threading.Lock()
_ocr_result_cache: OrderedDict[tuple[str, int, int, str], dict[str, Any]] = (
    OrderedDict()
)
_OCR_CACHE_MAX_SIZE = 16
_OCR_SUBPROCESS_TIMEOUT_SEC = 60
_RAPIDOCR_MODEL_FILES: dict[str, str] = {
    "det_model_path": "ch_PP-OCRv4_det_infer.onnx",
    "cls_model_path": "ch_ppocr_mobile_v2.0_cls_infer.onnx",
    "rec_model_path": "ch_PP-OCRv4_rec_infer.onnx",
}

_MACOS_VISION_OCR_SCRIPT = """
ObjC.import('Foundation');
ObjC.import('Vision');

(function () {
    var env = $.NSProcessInfo.processInfo.environment;
    var imagePath = ObjC.unwrap(env.objectForKey('PICTOPY_OCR_IMAGE_PATH'));
    if (!imagePath) {
        throw new Error('PICTOPY_OCR_IMAGE_PATH is not set');
    }

    var url = $.NSURL.fileURLWithPath(imagePath);
    var request = $.VNRecognizeTextRequest.alloc.init;
    var accurateLevel = $.VNRequestTextRecognitionLevelAccurate !== undefined
        ? $.VNRequestTextRecognitionLevelAccurate
        : 0;
    request.setRecognitionLevel(accurateLevel);

    var handler = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $({}));
    var errRef = Ref();
    var success = handler.performRequestsError($([request]), errRef);
    if (!success) {
        var errMsg = 'Apple Vision performRequests failed';
        try {
            if (errRef && errRef[0] && errRef[0].localizedDescription) {
                errMsg += ': ' + ObjC.unwrap(errRef[0].localizedDescription);
            }
        } catch (e) {}
        throw new Error(errMsg);
    }

    var results = request.results;
    var lines = [];
    var count = results ? Number(results.count) : 0;
    for (var i = 0; i < count; i++) {
        var obs = results.objectAtIndex(i);
        var candidates = obs.topCandidates(1);
        if (!candidates || Number(candidates.count) === 0) {
            continue;
        }
        var candidate = candidates.objectAtIndex(0);
        var str = ObjC.unwrap(candidate.string);
        if (!str) {
            continue;
        }
        var conf = Number(candidate.confidence);
        var bbox = obs.boundingBox;
        lines.push({
            text: str,
            confidence: conf,
            bbox: {
                x: Number(bbox.origin.x),
                y: Number(bbox.origin.y),
                width: Number(bbox.size.width),
                height: Number(bbox.size.height)
            }
        });
    }

    var jsonStr = JSON.stringify({ lines: lines });
    var data = $.NSString.alloc.initWithString(jsonStr).dataUsingEncoding($.NSUTF8StringEncoding);
    $.NSFileHandle.fileHandleWithStandardOutput.writeData(data);
})();
"""

_WINDOWS_OCR_SCRIPT = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
[void][Windows.Storage.FileAccessMode, Windows.Storage, ContentType=WindowsRuntime]
[void][Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapTransform, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapAlphaMode, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.ExifOrientationMode, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.ColorManagementMode, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapInterpolationMode, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation.UniversalApiContract, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrResult, Windows.Foundation.UniversalApiContract, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and
    $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$imagePath = $env:PICTOPY_OCR_IMAGE_PATH
if ([string]::IsNullOrEmpty($imagePath)) {
    [Console]::Error.WriteLine('PICTOPY_OCR_IMAGE_PATH is not set')
    exit 2
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    [Console]::Error.WriteLine('No user profile OCR languages available in Windows')
    exit 2
}

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imagePath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
try {
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $rawW = [double]$decoder.PixelWidth
    $rawH = [double]$decoder.PixelHeight
    $origW = [double]$decoder.OrientedPixelWidth
    $origH = [double]$decoder.OrientedPixelHeight
    $maxDim = [double][Windows.Media.Ocr.OcrEngine]::MaxImageDimension
    $transform = New-Object Windows.Graphics.Imaging.BitmapTransform
    if ($origW -gt $maxDim -or $origH -gt $maxDim) {
        $scale = [Math]::Min($maxDim / $origW, $maxDim / $origH)
        $transform.ScaledWidth = [uint32][Math]::Max(1, [Math]::Round($rawW * $scale))
        $transform.ScaledHeight = [uint32][Math]::Max(1, [Math]::Round($rawH * $scale))
        $transform.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Fant
    }
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync(
        [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
        [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied,
        $transform,
        [Windows.Graphics.Imaging.ExifOrientationMode]::RespectExifOrientation,
        [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManagement
    )) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $scaleX = if ($bitmap.PixelWidth -gt 0 -and $origW -gt 0) { $origW / [double]$bitmap.PixelWidth } else { 1.0 }
    $scaleY = if ($bitmap.PixelHeight -gt 0 -and $origH -gt 0) { $origH / [double]$bitmap.PixelHeight } else { 1.0 }
    try {
        $ocrResult = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    } finally {
        $bitmap.Dispose()
    }
} finally {
    $stream.Dispose()
}

$lines = New-Object System.Collections.Generic.List[object]
foreach ($line in $ocrResult.Lines) {
    $lineText = ([string]$line.Text).Trim()
    if ([string]::IsNullOrEmpty($lineText)) {
        continue
    }
    $bounds = $null
    if ($line.Words -and $line.Words.Count -gt 0) {
        $minX = [double]::PositiveInfinity
        $minY = [double]::PositiveInfinity
        $maxX = [double]::NegativeInfinity
        $maxY = [double]::NegativeInfinity
        foreach ($word in $line.Words) {
            $r = $word.BoundingRect
            if ($r.X -lt $minX) { $minX = $r.X }
            if ($r.Y -lt $minY) { $minY = $r.Y }
            if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }
            if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height }
        }
        $bounds = @{
            min_x = [double]($minX * $scaleX)
            min_y = [double]($minY * $scaleY)
            max_x = [double]($maxX * $scaleX)
            max_y = [double]($maxY * $scaleY)
        }
    }
    $lines.Add(@{
        text = $lineText
        bounds = $bounds
    })
}

$payload = @{
    lines = $lines.ToArray()
}
Write-Output ($payload | ConvertTo-Json -Depth 4 -Compress)
"""


class OCRNotAvailableError(Exception):
    """Raised when no OCR engine or model is available."""


def _get_macos_osascript_path() -> str | None:
    default_path = "/usr/bin/osascript"
    if os.path.isfile(default_path):
        return default_path
    return shutil.which("osascript")


def _get_windows_powershell_path() -> str | None:
    # Windows PowerShell 5.1 supports WinRT interop; PowerShell 7+ (pwsh) does not.
    system_root = (
        os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    )
    default_path = os.path.join(
        system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
    )
    if os.path.isfile(default_path):
        return default_path
    return shutil.which("powershell.exe") or shutil.which("powershell")


def is_apple_vision_available() -> bool:
    """Check if macOS Apple Vision framework is available via osascript."""
    if sys.platform != "darwin":
        return False
    return _get_macos_osascript_path() is not None


def is_windows_ocr_available() -> bool:
    """Check if Windows Media OCR is available via built-in Windows PowerShell."""
    if sys.platform != "win32":
        return False
    return _get_windows_powershell_path() is not None


def _resolve_rapidocr_paths() -> tuple[str, dict[str, str]] | None:
    """Resolve RapidOCR config.yaml and ONNX model files if present on disk."""
    spec = importlib.util.find_spec("rapidocr_onnxruntime")
    if spec is None:
        return None

    candidate_dirs: list[str] = []
    if spec.submodule_search_locations:
        candidate_dirs.extend(list(spec.submodule_search_locations))
    elif spec.origin:
        candidate_dirs.append(os.path.dirname(spec.origin))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate_dirs.append(os.path.join(meipass, "rapidocr_onnxruntime"))

    pkg_dir = next(
        (d for d in candidate_dirs if os.path.isfile(os.path.join(d, "config.yaml"))),
        None,
    )
    if not pkg_dir:
        return None

    config_path = os.path.join(pkg_dir, "config.yaml")
    model_paths: dict[str, str] = {}
    for arg_name, filename in _RAPIDOCR_MODEL_FILES.items():
        bundled = os.path.join(pkg_dir, "models", filename)
        user_data = os.path.join(USER_DATA_MODELS, filename)
        if os.path.isfile(bundled):
            model_paths[arg_name] = bundled
        elif os.path.isfile(user_data):
            model_paths[arg_name] = user_data
        else:
            return None

    return config_path, model_paths


def is_rapidocr_available() -> bool:
    """Check if RapidOCR ONNX engine and its config/models are available."""
    return _resolve_rapidocr_paths() is not None


def _get_rapid_ocr_engine() -> Any:
    global _rapid_ocr_instance
    if _rapid_ocr_instance is None:
        with _rapid_ocr_lock:
            if _rapid_ocr_instance is None:
                from rapidocr_onnxruntime import RapidOCR

                resolved = _resolve_rapidocr_paths()
                if resolved is not None:
                    config_path, model_paths = resolved
                    _rapid_ocr_instance = RapidOCR(
                        config_path=config_path, **model_paths
                    )
                else:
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
        "model_installed": has_engine,
    }


def _run_native_ocr_subprocess(
    cmd: list[str],
    image_path: str,
    input_text: str | None = None,
    creationflags: int = 0,
) -> dict[str, Any]:
    """Run a native OS OCR helper subprocess and return its parsed JSON payload."""
    env = os.environ.copy()
    env["PICTOPY_OCR_IMAGE_PATH"] = os.path.normpath(os.path.abspath(image_path))

    try:
        proc = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=_OCR_SUBPROCESS_TIMEOUT_SEC,
            creationflags=creationflags,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Native OCR timed out after {_OCR_SUBPROCESS_TIMEOUT_SEC}s"
        ) from exc

    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip()
        raise RuntimeError(detail or f"Process exited with code {proc.returncode}")

    raw_stdout = proc.stdout.strip()
    if not raw_stdout:
        return {"lines": []}

    try:
        payload = json.loads(raw_stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Invalid JSON output from native OCR process") from exc
    if not isinstance(payload, dict):
        raise TypeError("Unexpected OCR output format")
    return payload


def _extract_apple_vision(image_path: str) -> tuple[str, list[dict[str, Any]]]:
    """Extract text and bounding boxes using macOS Vision framework via osascript."""
    osascript_path = _get_macos_osascript_path()
    if not osascript_path:
        raise RuntimeError("osascript is not available on this system")

    img_w, img_h = 0, 0
    try:
        with Image.open(image_path) as img:
            transposed = ImageOps.exif_transpose(img)
            img_w, img_h = transposed.size
    except Exception as e:
        logger.warning(
            f"Failed to read image dimensions for Vision bounding boxes: {e}"
        )

    payload = _run_native_ocr_subprocess(
        [osascript_path, "-l", "JavaScript", "-"],
        image_path=image_path,
        input_text=_MACOS_VISION_OCR_SCRIPT,
    )

    raw_lines = payload.get("lines") or []
    lines: list[dict[str, Any]] = []
    text_parts: list[str] = []

    for item in raw_lines:
        if not isinstance(item, dict):
            continue
        string = str(item.get("text") or "").strip()
        if not string:
            continue
        confidence = max(0.0, min(1.0, float(item.get("confidence", 1.0))))
        text_parts.append(string)

        flat_box: list[int] | None = None
        bbox = item.get("bbox")
        if img_w > 0 and img_h > 0 and isinstance(bbox, dict):
            try:
                bx = float(bbox["x"])
                by = float(bbox["y"])
                bw = float(bbox["width"])
                bh = float(bbox["height"])
                x = int(bx * img_w)
                w = max(0, int(bw * img_w))
                h = max(0, int(bh * img_h))
                y = int((1.0 - by - bh) * img_h)
                flat_box = [x, y, w, h]
            except (KeyError, TypeError, ValueError):
                flat_box = None

        lines.append(
            {"text": string, "confidence": round(confidence, 4), "box": flat_box}
        )

    return "\n".join(text_parts), lines


def _extract_windows_ocr(image_path: str) -> tuple[str, list[dict[str, Any]]]:
    """Extract text and bounding boxes using Windows.Media.Ocr via PowerShell."""
    try:
        powershell_path = _get_windows_powershell_path()
        if not powershell_path:
            raise RuntimeError("Windows PowerShell is not available on this system")

        encoded_script = base64.b64encode(
            _WINDOWS_OCR_SCRIPT.encode("utf-16-le")
        ).decode("ascii")
        creationflags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        )
        payload = _run_native_ocr_subprocess(
            [
                powershell_path,
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                encoded_script,
            ],
            image_path=image_path,
            creationflags=creationflags,
        )

        raw_lines = payload.get("lines") or []
        if isinstance(raw_lines, dict):
            raw_lines = [raw_lines]

        lines: list[dict[str, Any]] = []
        text_parts: list[str] = []
        for item in raw_lines:
            if not isinstance(item, dict):
                continue
            line_text = str(item.get("text") or "").strip()
            if not line_text:
                continue
            text_parts.append(line_text)

            flat_box: list[int] | None = None
            bounds = item.get("bounds")
            if isinstance(bounds, dict):
                try:
                    min_x = int(float(bounds["min_x"]))
                    min_y = int(float(bounds["min_y"]))
                    max_x = int(float(bounds["max_x"]))
                    max_y = int(float(bounds["max_y"]))
                    flat_box = [
                        min_x,
                        min_y,
                        max(0, max_x - min_x),
                        max(0, max_y - min_y),
                    ]
                except (KeyError, TypeError, ValueError):
                    flat_box = None

            lines.append({"text": line_text, "confidence": 1.0, "box": flat_box})

        return "\n".join(text_parts), lines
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


def _clone_ocr_result(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "text": result["text"],
        "lines": [dict(line) for line in result["lines"]],
        "engine_used": result["engine_used"],
    }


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

    stat = os.stat(image_path)
    cache_key = (os.path.realpath(image_path), stat.st_mtime_ns, stat.st_size, engine)
    with _ocr_cache_lock:
        cached_result = _ocr_result_cache.get(cache_key)
        if cached_result is not None:
            _ocr_result_cache.move_to_end(cache_key)
            return _clone_ocr_result(cached_result)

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

    result = {
        "text": full_text,
        "lines": lines,
        "engine_used": engine,
    }
    if engine != "failed":
        with _ocr_cache_lock:
            _ocr_result_cache[cache_key] = _clone_ocr_result(result)
            _ocr_result_cache.move_to_end(cache_key)
            while len(_ocr_result_cache) > _OCR_CACHE_MAX_SIZE:
                _ocr_result_cache.popitem(last=False)

    return result
