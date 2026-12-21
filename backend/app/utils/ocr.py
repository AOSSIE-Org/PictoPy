from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

import httpx
import numpy as np
from PIL import ExifTags, Image, ImageOps

from app.logging.setup_logging import get_logger
from app.models.model_registry import USER_DATA_MODELS

logger = get_logger(__name__)

_rapid_ocr_instance: Any = None
_rapid_ocr_lock = threading.Lock()
_rapid_ocr_download_lock = threading.Lock()
_ocr_cache_lock = threading.Lock()
_OCRCacheBaseKey = tuple[str, int, int, int, int, int, str]
_OCRCacheKey = tuple[str, int, int, int, int, int, str, str]
_ocr_result_cache: OrderedDict[_OCRCacheKey, dict[str, Any]] = OrderedDict()
_OCR_CACHE_MAX_SIZE = 16
_OCR_OPERATION_TIMEOUT_SEC = 28.0
_OCR_SUBPROCESS_TIMEOUT_SEC = 20
_WINDOWS_WIC_EXTENSIONS = frozenset(
    {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".gif"}
)
_RAPIDOCR_MODELS: dict[str, dict[str, str]] = {
    "det_model_path": {
        "filename": "ch_PP-OCRv4_det_infer.onnx",
        "url": "https://huggingface.co/SWHL/RapidOCR/resolve/main/PP-OCRv4/ch_PP-OCRv4_det_infer.onnx",
        "sha256": "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9",
    },
    "cls_model_path": {
        "filename": "ch_ppocr_mobile_v2.0_cls_infer.onnx",
        "url": "https://huggingface.co/SWHL/RapidOCR/resolve/main/PP-OCRv1/ch_ppocr_mobile_v2.0_cls_infer.onnx",
        "sha256": "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c",
    },
    "rec_model_path": {
        "filename": "ch_PP-OCRv4_rec_infer.onnx",
        "url": "https://huggingface.co/SWHL/RapidOCR/resolve/main/PP-OCRv4/ch_PP-OCRv4_rec_infer.onnx",
        "sha256": "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b",
    },
}
_RAPIDOCR_MODEL_FILES = {
    key: spec["filename"] for key, spec in _RAPIDOCR_MODELS.items()
}

_MACOS_VISION_OCR_SCRIPT = """
ObjC.import('Foundation'); ObjC.import('Vision');
(function () {
  var p = ObjC.unwrap($.NSProcessInfo.processInfo.environment.objectForKey('PICTOPY_OCR_IMAGE_PATH'));
  if (!p) throw new Error('PICTOPY_OCR_IMAGE_PATH is not set');
  var req = $.VNRecognizeTextRequest.alloc.init;
  req.setRecognitionLevel($.VNRequestTextRecognitionLevelAccurate !== undefined ? $.VNRequestTextRecognitionLevelAccurate : 0);
  var handler = $.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(p), $({}));
  var errRef = Ref();
  if (!handler.performRequestsError($([req]), errRef)) {
    var msg = 'Apple Vision performRequests failed';
    try { if (errRef && errRef[0] && errRef[0].localizedDescription) msg += ': ' + ObjC.unwrap(errRef[0].localizedDescription); } catch (e) {}
    throw new Error(msg);
  }
  var res = req.results, lines = [], n = res ? Number(res.count) : 0;
  for (var i = 0; i < n; i++) {
    var obs = res.objectAtIndex(i), c = obs.topCandidates(1);
    if (!c || Number(c.count) === 0) continue;
    var top = c.objectAtIndex(0), str = ObjC.unwrap(top.string);
    if (!str) continue;
    var b = obs.boundingBox;
    lines.push({ text: str, confidence: Number(top.confidence), bbox: { x: Number(b.origin.x), y: Number(b.origin.y), width: Number(b.size.width), height: Number(b.size.height) } });
  }
  var data = $.NSString.alloc.initWithString(JSON.stringify({ lines: lines })).dataUsingEncoding($.NSUTF8StringEncoding);
  $.NSFileHandle.fileHandleWithStandardOutput.writeData(data);
})();
""".strip()

_WINDOWS_OCR_SCRIPT = """
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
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
[void][Windows.Globalization.Language, Windows.Foundation.UniversalApiContract, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation.UniversalApiContract, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrResult, Windows.Foundation.UniversalApiContract, ContentType=WindowsRuntime]
$asTaskGeneric = @([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($task, $type) { $t = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($task)); $t.Wait(-1) | Out-Null; $t.Result }
$p = $env:PICTOPY_OCR_IMAGE_PATH
if ([string]::IsNullOrEmpty($p)) { throw 'PICTOPY_OCR_IMAGE_PATH is not set' }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
  $avail = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages)
  $ordered = @($avail | Where-Object { $_.LanguageTag -like 'en*' }) + @($avail | Where-Object { $_.LanguageTag -notlike 'en*' })
  foreach ($lang in $ordered) {
    if ($null -ne $lang) {
      $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
      if ($null -ne $engine) { break }
    }
  }
}
if ($null -eq $engine) { throw 'No user profile OCR languages available in Windows' }
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
try {
  $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $rawW = [double]$decoder.PixelWidth; $rawH = [double]$decoder.PixelHeight
  $origW = [double]$decoder.OrientedPixelWidth; $origH = [double]$decoder.OrientedPixelHeight
  $maxDim = [double][Windows.Media.Ocr.OcrEngine]::MaxImageDimension
  $xf = New-Object Windows.Graphics.Imaging.BitmapTransform
  if ($origW -gt $maxDim -or $origH -gt $maxDim) {
    $s = [Math]::Min($maxDim / $origW, $maxDim / $origH)
    $xf.ScaledWidth = [uint32][Math]::Max(1, [Math]::Round($rawW * $s))
    $xf.ScaledHeight = [uint32][Math]::Max(1, [Math]::Round($rawH * $s))
    $xf.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Fant
  }
  $bmp = Await ($decoder.GetSoftwareBitmapAsync(
    [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
    [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied,
    $xf,
    [Windows.Graphics.Imaging.ExifOrientationMode]::RespectExifOrientation,
    [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManagement
  )) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $sx = if ($bmp.PixelWidth -gt 0 -and $origW -gt 0) { $origW / [double]$bmp.PixelWidth } else { 1.0 }
  $sy = if ($bmp.PixelHeight -gt 0 -and $origH -gt 0) { $origH / [double]$bmp.PixelHeight } else { 1.0 }
  try { $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]) } finally { $bmp.Dispose() }
} finally { $stream.Dispose() }
$lines = New-Object System.Collections.Generic.List[object]
foreach ($line in $res.Lines) {
  $txt = ([string]$line.Text).Trim()
  if ([string]::IsNullOrEmpty($txt)) { continue }
  $bounds = $null
  if ($line.Words -and $line.Words.Count -gt 0) {
    $minX = [double]::PositiveInfinity; $minY = [double]::PositiveInfinity; $maxX = [double]::NegativeInfinity; $maxY = [double]::NegativeInfinity
    foreach ($w in $line.Words) { $r = $w.BoundingRect; if ($r.X -lt $minX) { $minX = $r.X }; if ($r.Y -lt $minY) { $minY = $r.Y }; if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }; if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height } }
    $bounds = @{ min_x = [double]($minX * $sx); min_y = [double]($minY * $sy); max_x = [double]($maxX * $sx); max_y = [double]($maxY * $sy) }
  }
  $lines.Add(@{ text = $txt; bounds = $bounds })
}
$json = @{ lines = $lines.ToArray() } | ConvertTo-Json -Depth 4 -Compress
$bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
$stdout = [Console]::OpenStandardOutput()
$stdout.Write($bytes, 0, $bytes.Length)
$stdout.Flush()
""".strip()


class OCRNotAvailableError(Exception):
    """Raised when no OCR engine or model is available."""


def _get_macos_osascript_path() -> str | None:
    return (
        "/usr/bin/osascript"
        if os.path.isfile("/usr/bin/osascript")
        else shutil.which("osascript")
    )


def _get_windows_powershell_path() -> str | None:
    # Windows PowerShell 5.1 supports WinRT interop; PowerShell 7+ (pwsh) does not.
    root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    default = os.path.join(
        root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
    )
    return (
        default
        if os.path.isfile(default)
        else (shutil.which("powershell.exe") or shutil.which("powershell"))
    )


def is_apple_vision_available() -> bool:
    """Check if macOS Apple Vision framework is available via osascript."""
    return sys.platform == "darwin" and _get_macos_osascript_path() is not None


def is_windows_ocr_available() -> bool:
    """Check if Windows Media OCR is available via built-in Windows PowerShell."""
    return sys.platform == "win32" and _get_windows_powershell_path() is not None


def _find_rapidocr_pkg_dir() -> str | None:
    """Locate the rapidocr_onnxruntime directory containing config.yaml."""
    spec = importlib.util.find_spec("rapidocr_onnxruntime")
    if spec is None:
        return None
    dirs = list(spec.submodule_search_locations or [])
    if not dirs and spec.origin:
        dirs.append(os.path.dirname(spec.origin))
    if getattr(sys, "_MEIPASS", None):
        dirs.append(os.path.join(sys._MEIPASS, "rapidocr_onnxruntime"))  # type: ignore[attr-defined]
    return next(
        (d for d in dirs if os.path.isfile(os.path.join(d, "config.yaml"))), None
    )


def _resolve_rapidocr_paths() -> tuple[str, dict[str, str]] | None:
    """Resolve RapidOCR config.yaml and ONNX model files if present on disk."""
    pkg_dir = _find_rapidocr_pkg_dir()
    if not pkg_dir:
        return None

    model_paths: dict[str, str] = {}
    for key, fname in _RAPIDOCR_MODEL_FILES.items():
        path = next(
            (
                p
                for p in (
                    os.path.join(pkg_dir, "models", fname),
                    os.path.join(USER_DATA_MODELS, fname),
                )
                if os.path.isfile(p)
            ),
            None,
        )
        if not path:
            return None
        model_paths[key] = path
    return os.path.join(pkg_dir, "config.yaml"), model_paths


def _sha256_file(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _build_download_timeout(remaining: float) -> httpx.Timeout:
    return httpx.Timeout(
        connect=min(10.0, remaining),
        read=remaining,
        write=min(10.0, remaining),
        pool=min(5.0, remaining),
    )


def _download_rapidocr_file(
    client: httpx.Client,
    spec: dict[str, str],
    target_path: str,
    dl_deadline: float,
) -> None:
    """Download a RapidOCR ONNX file with partial resume and SHA-256 verification."""
    fname = spec["filename"]
    part_path = target_path + ".part"

    for _ in range(2):
        existing_size = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
        if existing_size > 0 and _sha256_file(part_path) == spec["sha256"]:
            os.replace(part_path, target_path)
            return

        remaining = dl_deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("RapidOCR model download timed out")
        request_timeout = _build_download_timeout(remaining)

        stream_kwargs: dict[str, Any] = (
            {"headers": {"Range": f"bytes={existing_size}-"}}
            if existing_size > 0
            else {}
        )
        with client.stream(
            "GET", spec["url"], timeout=request_timeout, **stream_kwargs
        ) as resp:
            status_code = getattr(resp, "status_code", 200)
            if existing_size > 0 and status_code == 416:
                if os.path.exists(part_path):
                    os.remove(part_path)
                continue
            resp.raise_for_status()

            headers = getattr(resp, "headers", None)
            content_range = headers.get("Content-Range", "") if headers else ""
            can_resume = (
                existing_size > 0
                and status_code == 206
                and (
                    not content_range
                    or content_range.startswith(f"bytes {existing_size}-")
                )
            )
            mode = "ab" if can_resume else "wb"
            with open(part_path, mode) as f:
                for chunk in resp.iter_bytes():
                    if time.monotonic() > dl_deadline:
                        raise TimeoutError("RapidOCR model download timed out")
                    f.write(chunk)
                    f.flush()

        if _sha256_file(part_path) != spec["sha256"]:
            if os.path.exists(part_path):
                os.remove(part_path)
            raise RuntimeError(f"SHA-256 mismatch for downloaded OCR model {fname}")
        os.replace(part_path, target_path)
        return

    raise RuntimeError(f"Failed to download OCR model {fname}")


def _ensure_rapidocr_models(timeout: float | None = None) -> bool:
    """Download missing RapidOCR ONNX models into USER_DATA_MODELS on demand."""
    if _resolve_rapidocr_paths() is not None:
        return True
    pkg_dir = _find_rapidocr_pkg_dir()
    if not pkg_dir:
        return False

    effective_timeout = (
        _OCR_OPERATION_TIMEOUT_SEC if timeout is None else float(timeout)
    )
    dl_deadline = time.monotonic() + effective_timeout
    wait_sec = dl_deadline - time.monotonic()
    if wait_sec <= 0 or not _rapid_ocr_download_lock.acquire(timeout=wait_sec):
        logger.warning("Timed out waiting to download RapidOCR models")
        return False

    try:
        if _resolve_rapidocr_paths() is not None:
            return True
        try:
            os.makedirs(USER_DATA_MODELS, exist_ok=True)
            remaining = dl_deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("RapidOCR model download timed out")
            with httpx.Client(
                follow_redirects=True, timeout=_build_download_timeout(remaining)
            ) as client:
                for spec in _RAPIDOCR_MODELS.values():
                    if time.monotonic() > dl_deadline:
                        raise TimeoutError("RapidOCR model download timed out")
                    fname = spec["filename"]
                    if os.path.isfile(
                        os.path.join(pkg_dir, "models", fname)
                    ) or os.path.isfile(os.path.join(USER_DATA_MODELS, fname)):
                        continue
                    target_path = os.path.join(USER_DATA_MODELS, fname)
                    logger.info(f"Downloading RapidOCR fallback model: {fname}")
                    _download_rapidocr_file(client, spec, target_path, dl_deadline)
        except Exception as e:
            logger.warning(f"Failed to download RapidOCR fallback models: {e}")
            return False
    finally:
        _rapid_ocr_download_lock.release()
    return _resolve_rapidocr_paths() is not None


def is_rapidocr_available() -> bool:
    """Check if RapidOCR ONNX engine and its config/models are available."""
    return _resolve_rapidocr_paths() is not None


def is_rapidocr_supported() -> bool:
    """Check if RapidOCR package/config is present so models can be used or downloaded."""
    return _find_rapidocr_pkg_dir() is not None


def _get_rapid_ocr_engine(timeout: float | None = None) -> Any:
    global _rapid_ocr_instance
    if _rapid_ocr_instance is None:
        acquired = (
            _rapid_ocr_lock.acquire(timeout=max(0.0, timeout))
            if timeout is not None
            else _rapid_ocr_lock.acquire()
        )
        if not acquired:
            raise RuntimeError("Timed out waiting for RapidOCR initialization")
        try:
            if _rapid_ocr_instance is None:
                from rapidocr_onnxruntime import RapidOCR

                resolved = _resolve_rapidocr_paths()
                _rapid_ocr_instance = (
                    RapidOCR(config_path=resolved[0], **resolved[1])
                    if resolved
                    else RapidOCR()
                )
        finally:
            _rapid_ocr_lock.release()
    return _rapid_ocr_instance


def get_ocr_engine_status() -> dict[str, Any]:
    """Inspect system capabilities and return available OCR engines."""
    apple_vision = is_apple_vision_available()
    win_ocr = is_windows_ocr_available()
    rapid_ocr_installed = is_rapidocr_available()
    rapid_ocr_supported = rapid_ocr_installed or is_rapidocr_supported()

    supported: list[str] = []
    active_engine: str | None = None
    if apple_vision:
        supported.append("apple_vision")
        active_engine = "apple_vision"
    elif win_ocr:
        supported.append("windows_media_ocr")
        active_engine = "windows_media_ocr"
    if rapid_ocr_supported:
        supported.append("rapid_ocr")
        active_engine = active_engine or "rapid_ocr"

    return {
        "available": active_engine is not None,
        "active_engine": active_engine,
        "supported_engines": supported,
        "model_installed": apple_vision or win_ocr or rapid_ocr_installed,
    }


def _run_native_ocr_subprocess(
    cmd: list[str],
    image_path: str,
    input_text: str | None = None,
    creationflags: int = 0,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Run a native OS OCR helper subprocess and return its parsed JSON payload."""
    effective_timeout = (
        float(_OCR_SUBPROCESS_TIMEOUT_SEC)
        if timeout is None
        else min(float(_OCR_SUBPROCESS_TIMEOUT_SEC), float(timeout))
    )
    if effective_timeout <= 0:
        raise RuntimeError("Native OCR timed out before starting")

    env = os.environ.copy()
    env["PICTOPY_OCR_IMAGE_PATH"] = os.path.normpath(os.path.abspath(image_path))
    try:
        # Avoid inheriting a closed/piped stdin handle from GUI parents like Tauri.
        extra_io: dict[str, Any] = (
            {"input": input_text}
            if input_text is not None
            else {"stdin": subprocess.DEVNULL}
        )
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=effective_timeout,
            creationflags=creationflags,
            check=False,
            **extra_io,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Native OCR timed out after {effective_timeout:g}s"
        ) from exc

    if proc.returncode != 0:
        raise RuntimeError(
            proc.stderr.strip()
            or proc.stdout.strip()
            or f"Process exited with code {proc.returncode}"
        )
    raw = proc.stdout.strip()
    if not raw:
        return {"lines": []}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Invalid JSON output from native OCR process") from exc
    if not isinstance(payload, dict):
        raise TypeError("Unexpected OCR output format")
    return payload


def _extract_apple_vision(
    image_path: str, timeout: float | None = None
) -> tuple[str, list[dict[str, Any]]]:
    """Extract text and bounding boxes using macOS Vision framework via osascript."""
    osascript_path = _get_macos_osascript_path()
    if not osascript_path:
        raise RuntimeError("osascript is not available on this system")

    img_w, img_h = 0, 0
    try:
        with Image.open(image_path) as img:
            img_w, img_h = img.size
            if img.getexif().get(ExifTags.Base.Orientation, 1) in (5, 6, 7, 8):
                img_w, img_h = img_h, img_w
    except Exception as e:
        logger.warning(
            f"Failed to read image dimensions for Vision bounding boxes: {e}"
        )

    payload = _run_native_ocr_subprocess(
        [osascript_path, "-l", "JavaScript", "-"],
        image_path=image_path,
        input_text=_MACOS_VISION_OCR_SCRIPT,
        timeout=timeout,
    )
    lines: list[dict[str, Any]] = []
    text_parts: list[str] = []
    for item in payload.get("lines") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        text_parts.append(text)
        flat_box: list[int] | None = None
        bbox = item.get("bbox")
        if img_w > 0 and img_h > 0 and isinstance(bbox, dict):
            try:
                bx, by = float(bbox["x"]), float(bbox["y"])
                bw, bh = float(bbox["width"]), float(bbox["height"])
                flat_box = [
                    int(bx * img_w),
                    int((1.0 - by - bh) * img_h),
                    max(0, int(bw * img_w)),
                    max(0, int(bh * img_h)),
                ]
            except (KeyError, TypeError, ValueError):
                flat_box = None
        conf = max(0.0, min(1.0, float(item.get("confidence", 1.0))))
        lines.append({"text": text, "confidence": round(conf, 4), "box": flat_box})
    return "\n".join(text_parts), lines


def _extract_windows_ocr(
    image_path: str, timeout: float | None = None
) -> tuple[str, list[dict[str, Any]]]:
    """Extract text and bounding boxes using Windows.Media.Ocr via PowerShell."""
    temp_png_path: str | None = None
    try:
        ps_path = _get_windows_powershell_path()
        if not ps_path:
            raise RuntimeError("Windows PowerShell is not available on this system")
        ocr_target = image_path
        # Windows WIC lacks built-in codecs for formats like WebP; convert to temp PNG.
        if os.path.splitext(image_path)[1].lower() not in _WINDOWS_WIC_EXTENSIONS:
            with Image.open(image_path) as img:
                transposed = ImageOps.exif_transpose(img)
                if transposed.mode not in ("RGB", "RGBA", "L"):
                    transposed = transposed.convert("RGBA")
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    temp_png_path = tmp.name
                transposed.save(temp_png_path, format="PNG")
            ocr_target = temp_png_path
        encoded = base64.b64encode(_WINDOWS_OCR_SCRIPT.encode("utf-16-le")).decode(
            "ascii"
        )
        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        )
        payload = _run_native_ocr_subprocess(
            [ps_path, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            image_path=ocr_target,
            creationflags=flags,
            timeout=timeout,
        )
        raw_lines = payload.get("lines") or []
        if isinstance(raw_lines, dict):
            raw_lines = [raw_lines]
        lines: list[dict[str, Any]] = []
        text_parts: list[str] = []
        for item in raw_lines:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            text_parts.append(text)
            flat_box: list[int] | None = None
            bounds = item.get("bounds")
            if isinstance(bounds, dict):
                try:
                    x0, y0 = int(float(bounds["min_x"])), int(float(bounds["min_y"]))
                    x1, y1 = int(float(bounds["max_x"])), int(float(bounds["max_y"]))
                    flat_box = [x0, y0, max(0, x1 - x0), max(0, y1 - y0)]
                except (KeyError, TypeError, ValueError):
                    flat_box = None
            lines.append({"text": text, "confidence": 1.0, "box": flat_box})
        return "\n".join(text_parts), lines
    except Exception as e:
        logger.warning(f"Windows Media OCR failed: {e}")
        raise RuntimeError(f"Windows Media OCR failed: {e}") from e
    finally:
        if temp_png_path and os.path.exists(temp_png_path):
            try:
                os.remove(temp_png_path)
            except OSError:
                pass


def _extract_rapidocr(
    image_path: str, timeout: float | None = None
) -> tuple[str, list[dict[str, Any]]]:
    """Extract text and bounding boxes using RapidOCR on-device ONNX engine."""
    deadline = time.monotonic() + timeout if timeout is not None else None
    engine = (
        _get_rapid_ocr_engine()
        if timeout is None
        else _get_rapid_ocr_engine(timeout=timeout)
    )
    ocr_input: Any = image_path
    try:
        with Image.open(image_path) as img:
            t = ImageOps.exif_transpose(img)
            has_alpha = (
                t.mode in ("RGBA", "LA")
                or (t.mode == "P" and "transparency" in t.info)
                or bool(getattr(t, "has_transparency_data", False))
            )
            if t.mode in ("L", "1") and not has_alpha:
                ocr_input = np.ascontiguousarray(
                    np.array(t.convert("L") if t.mode == "1" else t)
                )
            else:
                if has_alpha:
                    rgba = t.convert("RGBA")
                    rgb = Image.alpha_composite(
                        Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba
                    ).convert("RGB")
                else:
                    rgb = t.convert("RGB")
                # RapidOCR expects BGR channel order for 3-channel arrays.
                ocr_input = np.ascontiguousarray(np.array(rgb)[..., ::-1])
    except Exception as e:
        logger.warning(
            f"Failed to load image with EXIF transpose, falling back to path: {e}"
        )

    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not _rapid_ocr_lock.acquire(timeout=remaining):
            raise RuntimeError("RapidOCR timed out waiting for engine lock")
    else:
        _rapid_ocr_lock.acquire()
    try:
        result, _ = engine(ocr_input)
    finally:
        _rapid_ocr_lock.release()
    if not result:
        return "", []

    lines: list[dict[str, Any]] = []
    text_parts: list[str] = []
    for box, raw_text, score in result:
        text = str(raw_text).strip()
        if not text:
            continue
        text_parts.append(text)
        flat_box: list[int] | None = None
        if box and isinstance(box, (list, tuple)):
            try:
                xs, ys = [pt[0] for pt in box], [pt[1] for pt in box]
                x0, y0 = int(min(xs)), int(min(ys))
                flat_box = [x0, y0, int(max(xs)) - x0, int(max(ys)) - y0]
            except Exception:
                flat_box = None
        lines.append(
            {"text": text, "confidence": round(float(score), 4), "box": flat_box}
        )
    return "\n".join(text_parts), lines


def _clone_ocr_result(
    result: dict[str, Any], *, cached: bool = False
) -> dict[str, Any]:
    return {
        "text": result["text"],
        "lines": [dict(line) for line in result["lines"]],
        "engine_used": result["engine_used"],
        "cached": cached,
    }


def _build_ocr_cache_base_key(image_path: str) -> _OCRCacheBaseKey:
    real_path = os.path.realpath(image_path)
    stat = os.stat(real_path)
    with open(real_path, "rb") as f:
        digest = hashlib.file_digest(f, "blake2b").hexdigest()
    return (
        real_path,
        stat.st_dev,
        stat.st_ino,
        stat.st_ctime_ns,
        stat.st_mtime_ns,
        stat.st_size,
        digest,
    )


def _matches_ocr_cache_base_key(
    image_path: str,
    expected_key: _OCRCacheBaseKey,
    deadline: float,
    clock: Callable[[], float],
) -> bool:
    """Revalidate file identity and digest against expected_key within deadline."""
    if clock() >= deadline:
        return False
    try:
        real_path = os.path.realpath(image_path)
        stat = os.stat(real_path)
        if (
            real_path,
            stat.st_dev,
            stat.st_ino,
            stat.st_ctime_ns,
            stat.st_mtime_ns,
            stat.st_size,
        ) != expected_key[:6]:
            return False
        hasher = hashlib.blake2b()
        with open(real_path, "rb") as f:
            while chunk := f.read(65536):
                if clock() >= deadline:
                    return False
                hasher.update(chunk)
    except OSError:
        return False
    return hasher.hexdigest() == expected_key[6]


def _get_cached_ocr_result(
    cache_key: _OCRCacheKey,
) -> dict[str, Any] | None:
    with _ocr_cache_lock:
        cached = _ocr_result_cache.get(cache_key)
        if cached is not None:
            _ocr_result_cache.move_to_end(cache_key)
            return _clone_ocr_result(cached, cached=True)
    return None


def _store_cached_ocr_result(cache_key: _OCRCacheKey, result: dict[str, Any]) -> None:
    with _ocr_cache_lock:
        _ocr_result_cache[cache_key] = _clone_ocr_result(result, cached=False)
        _ocr_result_cache.move_to_end(cache_key)
        while len(_ocr_result_cache) > _OCR_CACHE_MAX_SIZE:
            _ocr_result_cache.popitem(last=False)


def extract_text_from_image(
    image_path: str, *, clock: Callable[[], float] = time.monotonic
) -> dict[str, Any]:
    """Perform OCR on the image using the best available engine."""
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Image not found at path: {image_path}")
    try:
        with Image.open(image_path) as img:
            img.verify()
    except (OSError, ValueError, SyntaxError) as e:
        raise ValueError(f"Invalid or corrupted image file: {e}") from e

    active_engine = get_ocr_engine_status()["active_engine"]
    if not active_engine:
        raise OCRNotAvailableError(
            "No OCR engine is available. Please install an OCR engine or model."
        )

    base_cache_key = _build_ocr_cache_base_key(image_path)
    cached = _get_cached_ocr_result((*base_cache_key, active_engine))
    if cached is not None:
        return cached

    deadline = clock() + _OCR_OPERATION_TIMEOUT_SEC
    engine = active_engine
    full_text = ""
    lines: list[dict[str, Any]] = []
    native_error: Exception | None = None
    rapid_error: Exception | None = None

    for name, fn in (
        ("apple_vision", _extract_apple_vision),
        ("windows_media_ocr", _extract_windows_ocr),
    ):
        if engine == name:
            remaining = deadline - clock()
            try:
                if remaining <= 0:
                    raise RuntimeError(
                        f"OCR timed out after {_OCR_OPERATION_TIMEOUT_SEC:g}s"
                    )
                full_text, lines = fn(image_path, timeout=remaining)
            except Exception as e:
                logger.warning(f"{name} extraction failed: {e}")
                native_error = e
                engine = "failed"
            break

    if engine == "failed":
        fallback_cached = _get_cached_ocr_result((*base_cache_key, "rapid_ocr"))
        if fallback_cached is not None:
            return fallback_cached

    if engine in ("rapid_ocr", "failed"):
        remaining = deadline - clock()
        rapid_ready = is_rapidocr_available()
        if not rapid_ready and remaining > 0:
            rapid_ready = _ensure_rapidocr_models(timeout=remaining)

        if rapid_ready:
            remaining = deadline - clock()
            try:
                if remaining <= 0:
                    raise RuntimeError(
                        f"OCR timed out after {_OCR_OPERATION_TIMEOUT_SEC:g}s"
                    )
                full_text, lines = _extract_rapidocr(image_path, timeout=remaining)
                engine = "rapid_ocr"
            except Exception as e:
                logger.warning(f"RapidOCR extraction failed: {e}")
                rapid_error = e
                engine = "failed"
        elif engine == "rapid_ocr":
            raise OCRNotAvailableError(
                "RapidOCR models are not installed and could not be downloaded."
            )

    if (
        engine == "failed"
        and native_error is not None
        and "No user profile OCR languages available" in str(native_error)
    ):
        raise OCRNotAvailableError(
            "No Windows OCR language pack is available. Install a language pack with OCR support in Windows Settings."
        )

    result: dict[str, Any] = {
        "text": full_text,
        "lines": lines,
        "engine_used": engine,
        "cached": False,
    }
    if engine == "failed":
        err = rapid_error or native_error
        if err is not None:
            result["error"] = str(err)
    elif _matches_ocr_cache_base_key(image_path, base_cache_key, deadline, clock):
        _store_cached_ocr_result((*base_cache_key, engine), result)
    return result
