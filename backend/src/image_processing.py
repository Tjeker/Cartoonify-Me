"""Image processing functions. Add your own effects here."""

import io
from functools import lru_cache
from threading import Lock
from typing import BinaryIO

import cv2
import numpy as np
from PIL import Image, ImageFilter, ImageOps

from whitebox_processing import prepare_whitebox, render_whitebox

# Limits stop accidentally huge photos from using too much memory.
MAX_IMAGE_PIXELS = 20_000_000
SUPPORTED_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF")
# The classical pipeline works on at most this many pixels on the longer side:
# bilateral filter and k-means get slow on full camera resolution.
CLASSICAL_MAX_SIDE = 1600


def read_image_bgr(file: BinaryIO) -> np.ndarray:
    """Read an upload as an OpenCV BGR array (first frame, EXIF rotation applied, no alpha)."""
    with Image.open(file, formats=SUPPORTED_FORMATS) as original:
        if original.width * original.height > MAX_IMAGE_PIXELS:
            raise ValueError("Images must contain at most 20 million pixels.")
        with ImageOps.exif_transpose(original).convert("RGB") as image:
            return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)


def limit_size(img: np.ndarray, max_side: int) -> np.ndarray:
    """Scale the image down so its longer side is at most max_side pixels."""
    h, w = img.shape[:2]
    scale = max_side / max(h, w)
    if scale >= 1:
        return img
    return cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)


def encode_png(img: np.ndarray) -> bytes:
    """Encode a BGR array as PNG bytes for the browser (no metadata)."""
    ok, buffer = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("The result could not be encoded as PNG.")
    return buffer.tobytes()
_whitebox_lock = Lock()


@lru_cache(maxsize=2)
def _prepare_whitebox_upload(data: bytes):
    return prepare_whitebox(data)


def process_image_whitebox(data: bytes, delta=1.0) -> bytes:
    with _whitebox_lock:
        case = _prepare_whitebox_upload(data)
    _, encoded = cv2.imencode(".png", render_whitebox(case, delta))
    return encoded.tobytes()


def process_image_blur(file: BinaryIO) -> bytes:
    """Blur the first frame, preserving transparency and normalizing EXIF orientation."""
    # Pillow reads the uploaded file directly, without an extra copy of its bytes.
    with Image.open(file, formats=SUPPORTED_FORMATS) as original:
        if original.width * original.height > MAX_IMAGE_PIXELS:
            raise ValueError("Images must contain at most 20 million pixels.")

        # Palette images (including GIFs) must be converted before BoxBlur.
        has_alpha = "A" in original.getbands() or "transparency" in original.info
        # Correct camera rotation and keep transparency when converting color modes.
        with (
            ImageOps.exif_transpose(original).convert(
                "RGBA" if has_alpha else "RGB"
            ) as image,
            # Change this filter or its radius to experiment with your own effect.
            image.filter(ImageFilter.BoxBlur(10)) as blurred,
        ):
            # Do not return EXIF, GPS, or other source metadata in the result.
            blurred.info.clear()
            # Encode the result as PNG bytes to send back to the browser.
            output = io.BytesIO()
            blurred.save(output, format="PNG")
            return output.getvalue()
