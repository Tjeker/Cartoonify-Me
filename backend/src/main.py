"""Start the local backend with: python src/main.py (from backend/)."""

import subprocess
import threading
from dataclasses import asdict, fields
from typing import Annotated, Literal

import uvicorn
from fastapi import FastAPI, Form, HTTPException, UploadFile
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

import classical
import diffusion
import whitebox_processing
from image_processing import (
    CLASSICAL_MAX_SIDE,
    encode_png,
    limit_size,
    process_image_blur,
    process_image_whitebox,
    read_image_bgr,
)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
INVALID_IMAGE = "Upload a valid JPEG, PNG, WebP, GIF, BMP, or TIFF image with at most 20 million pixels."
app = FastAPI(title="Media Processing API")


@app.post(
    "/apply-whitebox",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}, "description": "Cartoonized PNG"}},
)
def apply_whitebox(
    file: UploadFile,
    delta: Annotated[float, Form(ge=0, le=1)] = 1.0,
) -> Response:
    data = file.file.read()
    image_bytes = process_image_whitebox(data, delta)
    return Response(
        image_bytes, media_type="image/png", headers={"Cache-Control": "no-store"}
    )


# Vite forwards the frontend's /api/apply-blur request here as /apply-blur.
@app.post("/apply-blur")
def apply_blur(file: UploadFile) -> Response:
    """Receive an uploaded image and return the blurred image as PNG."""
    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Images must be 10 MiB or smaller.")

    try:
        # FastAPI runs this normal def route in a worker thread; Pillow can read the file directly.
        image_bytes = process_image_blur(file.file)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(400, INVALID_IMAGE) from exc
    return Response(image_bytes, media_type="image/png")


# ---------------------------------------------------------------------------
# Slider values sent by the frontend. The ranges here are the slider limits;
# values outside them are rejected with 422 instead of reaching OpenCV or the GPU.


class ClassicalSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    style: Literal["soft", "klassisch", "poster"] = "klassisch"
    sigma_color: float | None = Field(None, ge=10, le=250)
    iterations: int | None = Field(None, ge=1, le=5)
    k_colors: int | None = Field(None, ge=2, le=32)
    canny_low: int | None = Field(None, ge=0, le=255)
    canny_high: int | None = Field(None, ge=0, le=255)
    edge_thickness: int | None = Field(None, ge=1, le=5)

    def to_params(self) -> classical.ClassicalParams:
        overrides = self.model_dump(exclude={"style"}, exclude_none=True)
        # One smoothing slider in the app: color and space sigma move together.
        if "sigma_color" in overrides:
            overrides["sigma_space"] = overrides["sigma_color"]
        return classical.params_for(self.style, **overrides)


class DiffusionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    style: str = "ghibli"
    style_weight: float | None = Field(None, ge=0, le=2)
    semantic_weight: float = Field(0.5, ge=0, le=1.5)
    superpixel_weight: float = Field(1.0, ge=0, le=1.5)
    canny_weight: float = Field(0.7, ge=0, le=1.5)
    n_segments: int = Field(800, ge=50, le=3000)
    superpixel_blur: float = Field(4.0, ge=0, le=15)
    edge_smoothing: Literal["none", "gaussian", "bilateral"] = "bilateral"
    canny_low: int = Field(150, ge=0, le=255)
    canny_high: int = Field(300, ge=0, le=500)
    strength: float = Field(0.75, ge=0.1, le=1.0)
    steps: int = Field(25, ge=5, le=50)
    guidance_scale: float = Field(7.0, ge=1, le=15)
    seed: int = Field(42, ge=0, le=2**31 - 1)
    max_side: int = Field(768, ge=384, le=1024)

    @model_validator(mode="after")
    def known_style(self):
        if self.style not in diffusion.STYLES:
            raise ValueError(f"Unknown style {self.style!r}")
        return self

    def to_params(self) -> diffusion.DiffusionParams:
        return diffusion.DiffusionParams(**self.model_dump())


class WhiteboxSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Blend between the raw generator output (0) and the guided-filtered result (1).
    strength: float = Field(1.0, ge=0, le=1)


def parse_settings(model: type[BaseModel], raw: str) -> BaseModel:
    """The sliders arrive as one JSON form field next to the uploaded file."""
    try:
        return model.model_validate_json(raw or "{}")
    except ValidationError as exc:
        raise HTTPException(422, "Invalid settings: " + exc.errors()[0]["msg"]) from exc


def read_upload(file: UploadFile):
    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Images must be 10 MiB or smaller.")
    try:
        return read_image_bgr(file.file)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(400, INVALID_IMAGE) from exc


# ---------------------------------------------------------------------------
# The diffusion model (~8 GB) is loaded once, on the first request, and kept in GPU memory.
# The lock lets only one request use the GPU at a time; others wait.
_model = None
_model_lock = threading.Lock()


def diffusion_available() -> tuple[bool, str]:
    """Check the optional diffusion packages without loading the model."""
    try:
        import diffusers  # noqa: F401
        import torch  # noqa: F401
    except ImportError:
        return False, "none"
    return True, diffusion.pick_device()[0]


def whitebox_available() -> bool:
    """White-box runs in its own TensorFlow runtime, installed by backend/setup_whitebox.py."""
    return whitebox_processing.WHITEBOX_PYTHON.exists() and whitebox_processing.WHITEBOX_MODEL.exists()


def get_model() -> diffusion.CartoonDiffusion:
    global _model
    if _model is None:
        _model = diffusion.CartoonDiffusion()
    return _model


@app.get("/styles")
def styles() -> dict:
    """Styles, default slider values and whether diffusion can run on this machine."""
    available, device = diffusion_available()
    defaults = asdict(diffusion.DiffusionParams())
    return {
        "classical": {
            "styles": {key: asdict(p) for key, p in classical.STYLES.items()},
            "default": "klassisch",
        },
        "diffusion": {
            "available": available,
            "device": device,
            "loaded": _model is not None,
            "styles": {
                key: {"label": s.label, "weight": s.weight if s.lora_repo else 0.0}
                for key, s in diffusion.STYLES.items()
            },
            "defaults": {f: defaults[f] for f in DiffusionSettings.model_fields if f in defaults},
        },
        "whitebox": {
            "available": whitebox_available(),
            "defaults": WhiteboxSettings().model_dump(),
        },
    }


@app.post("/cartoonify/classical")
def cartoonify_classical(file: UploadFile, settings: str = Form("{}")) -> Response:
    """Bilateral filter + k-means + Canny outlines (milestone 2)."""
    params = parse_settings(ClassicalSettings, settings).to_params()
    img = limit_size(read_upload(file), CLASSICAL_MAX_SIDE)
    result, _ = classical.cartoonize(img, params)
    return Response(encode_png(result), media_type="image/png")


@app.post("/cartoonify/diffusion")
def cartoonify_diffusion(file: UploadFile, settings: str = Form("{}")) -> Response:
    """Multi-adapter diffusion after Jeon et al. (2025), milestone 3."""
    params = parse_settings(DiffusionSettings, settings).to_params()
    available, _ = diffusion_available()
    if not available:
        raise HTTPException(503, "Diffusion is not installed on this server (torch/diffusers missing).")
    img = read_upload(file)
    with _model_lock:
        try:
            result, _ = get_model().cartoonize(img, params)
        except RuntimeError as exc:
            # CUDA out of memory and similar GPU errors are RuntimeErrors in PyTorch.
            raise HTTPException(500, f"Diffusion failed: {exc}".splitlines()[0][:300]) from exc
    return Response(encode_png(result), media_type="image/png")


@app.post("/cartoonify/whitebox")
def cartoonify_whitebox(file: UploadFile, settings: str = Form("{}")) -> Response:
    """Pretrained White-box Cartoonization GAN (Wang & Yu, CVPR 2020)."""
    params = parse_settings(WhiteboxSettings, settings)
    if not whitebox_available():
        raise HTTPException(503, "White-box is not installed on this server (run backend/setup_whitebox.py).")
    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Images must be 10 MiB or smaller.")
    try:
        image_bytes = process_image_whitebox(file.file.read(), params.strength)
    except subprocess.CalledProcessError as exc:
        raise HTTPException(400, INVALID_IMAGE) from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(500, "White-box took too long.") from exc
    return Response(image_bytes, media_type="image/png")


# Fields of the dataclasses and the request models must stay in sync.
assert set(DiffusionSettings.model_fields) <= {f.name for f in fields(diffusion.DiffusionParams)}


if __name__ == "__main__":
    # Start the local server; reload=True restarts it when Python files change.
    # Note: every reload also drops the loaded diffusion model.
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
