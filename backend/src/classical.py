"""Classical cartoonization with OpenCV (milestone 2, see notebooks/klassische_pipeline.ipynb).

Pipeline:
1. Bilateral filter       -> smooths flat areas, keeps strong edges
2. k-means quantization   -> reduces the palette to k flat colors
3. Canny edge detection   -> black outlines drawn on top of the quantized image

Everything works on NumPy BGR images, so the notebook and the FastAPI backend
share the same functions.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import cv2
import numpy as np


@dataclass(frozen=True)
class ClassicalParams:
    """All knobs of the classical pipeline (defaults = style "klassisch")."""

    # Bilateral filter: neighborhood diameter, color/space sigma, number of passes.
    d: int = 9
    sigma_color: float = 120.0
    sigma_space: float = 120.0
    iterations: int = 2
    # k-means: number of colors in the result.
    k_colors: int = 12
    # Canny thresholds and line thickness (dilation kernel size).
    canny_low: int = 60
    canny_high: int = 140
    edge_thickness: int = 1


# Style presets from the notebook (milestone 2).
STYLES = {
    "soft": ClassicalParams(sigma_color=75, sigma_space=75, k_colors=20, canny_low=40, canny_high=90),
    "klassisch": ClassicalParams(),
    "poster": ClassicalParams(
        d=7, sigma_color=200, sigma_space=200, iterations=1, k_colors=6,
        canny_low=80, canny_high=160, edge_thickness=2,
    ),
}


def apply_bilateral(img: np.ndarray, d: int, sigma_color: float, sigma_space: float, iterations: int) -> np.ndarray:
    """Edge-preserving smoothing: averages only over pixels that are close *and* similar in color."""
    result = img
    for _ in range(iterations):
        result = cv2.bilateralFilter(result, d, sigma_color, sigma_space)
    return result


def quantize_colors(img: np.ndarray, k: int) -> np.ndarray:
    """k-means in BGR color space; every pixel gets the color of its cluster center."""
    data = img.reshape((-1, 3)).astype(np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5)
    _, labels, centers = cv2.kmeans(data, k, None, criteria, attempts=3, flags=cv2.KMEANS_PP_CENTERS)
    return np.uint8(centers)[labels.flatten()].reshape(img.shape)


def edge_mask(img: np.ndarray, canny_low: int, canny_high: int, thickness: int = 1) -> np.ndarray:
    """White image with black outlines (grayscale -> median blur -> Canny -> dilate -> invert)."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # The median removes noise without shifting edges; Canny is very sensitive to noise.
    blurred = cv2.medianBlur(gray, 7)
    edges = cv2.Canny(blurred, canny_low, canny_high)
    if thickness > 1:
        edges = cv2.dilate(edges, np.ones((thickness, thickness), np.uint8), iterations=1)
    return cv2.bitwise_not(edges)


def cartoonize(img: np.ndarray, params: ClassicalParams = ClassicalParams()) -> tuple[np.ndarray, dict]:
    """Cartoonize a BGR photo. Returns (result BGR, intermediate images)."""
    smoothed = apply_bilateral(img, params.d, params.sigma_color, params.sigma_space, params.iterations)
    quantized = quantize_colors(smoothed, params.k_colors)
    mask = edge_mask(img, params.canny_low, params.canny_high, params.edge_thickness)
    # Mask white (255) keeps the color, mask black (0) draws the outline.
    cartoon = cv2.bitwise_and(quantized, cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR))
    return cartoon, {
        "input": img,
        "smoothed": smoothed,
        "quantized": quantized,
        "edges": mask,
        "result": cartoon,
    }


def params_for(style: str, **overrides) -> ClassicalParams:
    """Style preset with single values replaced (e.g. by the sliders of the app)."""
    if style not in STYLES:
        raise ValueError(f"Unknown style {style!r}; available: {list(STYLES)}")
    return replace(STYLES[style], **overrides)
