"""Multi-adapter diffusion cartoonization after Jeon et al. (2025).

H. Jeon et al., "A photo cartoonization method based on text-to-image diffusion
model", Neurocomputing 620 (2025) 129221.

The paper keeps an anime Stable Diffusion checkpoint frozen and steers it with
three lightweight adapters:

1. Cartoon-style adapter    -> LoRA, activated by a trigger word in the prompt
2. Color-structure adapter  -> ControlNet conditioned on a SLIC superpixel image
                               plus a Canny edge map (paper weights 0.7 : 0.3)
3. Semantic adapter         -> IP-Adapter (CLIP image embedding injected through
                               its own cross-attention layers, paper weight 0.5)

The authors did not publish code or weights, so we rebuild the idea from
pretrained building blocks (no own training):

- Base model:  MeinaMix V11 (same checkpoint family as in the paper)
- Style:       public Studio Ghibli LoRA for SD 1.5 (paper: own Miyazaki LoRA)
- Structure:   ControlNet Canny for the edge map and ControlNet Tile for the
               superpixel image (no superpixel ControlNet exists publicly)
- Semantics:   original IP-Adapter for SD 1.5 (paper: IP-Adapter fine-tuned on
               anime data)

Like the classical pipeline, everything works on NumPy BGR images so the
notebook and later the FastAPI backend can share the same functions.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import cv2
import numpy as np
from PIL import Image
from skimage.segmentation import slic

# Hugging Face model ids. All of them are downloaded on first use (~8 GB total)
# and cached in ~/.cache/huggingface.
BASE_MODEL = "Meina/MeinaMix_V11"
CONTROLNET_TILE = "lllyasviel/control_v11f1e_sd15_tile"
CONTROLNET_CANNY = "lllyasviel/control_v11p_sd15_canny"
IP_ADAPTER_REPO = "h94/IP-Adapter"
IP_ADAPTER_VARIANTS = {
    # Global image embedding, as in the paper.
    "standard": "ip-adapter_sd15.safetensors",
    # Patch embeddings: keeps more detail of the input photo.
    "plus": "ip-adapter-plus_sd15.safetensors",
    # Trained on face crops: tried against the identity loss on portraits, but in our tests
    # it adds noisy background patterns and no better likeness -> not used (see notebook).
    "face": "ip-adapter-plus-face_sd15.safetensors",
}

QUALITY_PROMPT = "masterpiece, best quality, highly detailed, anime illustration"
NEGATIVE_PROMPT = (
    "lowres, bad anatomy, bad hands, deformed, blurry, jpeg artifacts, "
    "watermark, text, signature, photo, realistic, 3d render"
)


@dataclass(frozen=True)
class CartoonStyle:
    """A cartoon-style adapter: a LoRA plus the trigger words it was trained on."""

    label: str
    lora_repo: str | None = None
    lora_file: str | None = None
    trigger: str = ""
    # Recommended LoRA weight. LoRAs differ in how strongly they were trained, so one
    # global weight is too weak for some styles and too strong for others.
    weight: float = 1.0


# Add further styles here; each LoRA is loaded once and switched per request.
# All LoRAs are SD 1.5 LoRAs from Hugging Face (own licenses, fine for the university project).
STYLES = {
    # Base model only: MeinaMix's own anime look (= "style adapter removed").
    "anime": CartoonStyle(label="Anime (MeinaMix, ohne LoRA)"),
    "ghibli": CartoonStyle(
        label="Studio Ghibli",
        lora_repo="artificialguybr/studioghibli-redmond-1-5v-studio-ghibli-lora-for-liberteredmond-sd-1-5",
        lora_file="StudioGhibliRedmond-15V-LiberteRedmond-StdGBRedmAF-StudioGhibli.safetensors",
        trigger="Studio Ghibli, StdGBRedmAF",
        # Image-to-image keeps much of the photo; 1.2 makes the flat cel shading visible.
        weight=1.2,
    ),
    "aquarell": CartoonStyle(
        label="Aquarell",
        lora_repo="brushpenbob/watercolor-3-0",
        lora_file="Watercolorepoch_10.safetensors",
        # No trigger word was published; the LoRA reacts to the plain style description.
        trigger="watercolor painting, watercolor",
        # Strong LoRA: at 1.0 it already dissolves outlines.
        weight=0.7,
    ),
    "comic": CartoonStyle(
        label="Comic",
        lora_repo="brushpenbob/sunday-comics",
        lora_file=(
            "Cartoon dreamlookai_stable-diffusion-v1-5_lora_step_15200_db_99bda73a_ckp_582162e4"
            ".safetensors"
        ),
        trigger="Evang, comic strip",
        weight=1.4,
    ),
    "cartoon": CartoonStyle(
        label="Cute Cartoon",
        lora_repo="artificialguybr/cutecartoon-redmond-1-5v-cute-cartoon-lora-for-liberteredmond-sd-1-5",
        lora_file="CuteCartoon15V-LiberteRedmodModel-Cartoon-CuteCartoonAF.safetensors",
        trigger="CuteCartoonAF, cute cartoon",
        # At 1.4 it adds decorative rays and splashes; 1.2 with image-to-image keeps faces.
        weight=1.2,
    ),
}


@dataclass(frozen=True)
class DiffusionParams:
    """All knobs of the diffusion pipeline.

    Adapter weights follow the paper. The preprocessing defaults are our tuned values
    (see PAPER_PARAMS for the exact paper setup and the notebook for the comparison).
    """

    style: str = "ghibli"
    prompt: str = ""  # optional description of the image content
    # Appended to NEGATIVE_PROMPT. Against extra people the model invents in busy scenes
    # (dark, cluttered windows are read as passengers).
    negative_prompt: str = "crowd, many people"
    # Adapter weights (paper, Sec. 4.7.3): style 1.0, semantic 0.5, superpixel : canny = 0.7 : 0.3.
    # style_weight None = the recommended weight of the chosen style (CartoonStyle.weight).
    style_weight: float | None = None
    semantic_weight: float = 0.5
    # Ours: with image-to-image (strength below) the photo itself already fixes colors and
    # regions, so ControlNet Tile drops to 0.4. At 1.0 it locked the image so firmly that all
    # styles looked alike. Canny stays high (0.7) to keep faces and outlines in place.
    superpixel_weight: float = 0.4
    canny_weight: float = 0.7
    # Preprocessing for the color-structure adapter.
    # More segments keep small far-away regions apart -> depth of the scene survives.
    n_segments: int = 800
    compactness: float = 10.0
    # Gaussian blur (sigma in px) on the superpixel image. ControlNet Tile was trained on
    # blurred images; hard mosaic borders are otherwise redrawn as bricks or tiles.
    superpixel_blur: float = 4.0
    canny_low: int = 150
    canny_high: int = 300
    # Smoothing before Canny: "none" (paper), "gaussian" or "bilateral" (edge-preserving).
    # Removes fine texture (cobblestones, knitwear) so only the important outlines remain.
    edge_smoothing: str = "bilateral"
    smoothing_passes: int = 2
    # Denoising strength. 1.0 = start from pure noise (text-to-image, as in the paper):
    # only the adapters carry the photo, so faces are redrawn in the model's anime scheme.
    # < 1.0 = image-to-image: start from the noised photo itself, so identity, lighting and
    # colors survive; lower values stay closer to the photo, higher ones change more.
    # Ours: 0.5 ("Subtle" in the app). Faces in group photos and selfies stay recognizable
    # only up to about 0.5; at 0.65 / 0.8 the style is stronger but faces turn into anime faces.
    strength: float = 0.5
    # Sampling.
    steps: int = 25
    guidance_scale: float = 7.0
    seed: int = 42
    max_side: int = 768


# Exact setup of the paper (text-to-image, no smoothing, 400 superpixels, Canny 100/200,
# ControlNet weights 0.7 / 0.3, LoRA weight 1.0).
PAPER_PARAMS = DiffusionParams(
    negative_prompt="",
    style_weight=1.0,
    superpixel_weight=0.7,
    canny_weight=0.3,
    strength=1.0,
    n_segments=400,
    superpixel_blur=0.0,
    canny_low=100,
    canny_high=200,
    edge_smoothing="none",
)


def resize_for_sd(img: np.ndarray, max_side: int = 768) -> np.ndarray:
    """Scale the longer side to max_side and round both sides to multiples of 8.

    The VAE downsamples by a factor of 8, so width and height must be divisible by 8.
    SD 1.5 was trained on 512 px; much larger images produce duplicated objects.
    """
    h, w = img.shape[:2]
    scale = min(1.0, max_side / max(h, w))
    new_w = max(8, int(round(w * scale / 8)) * 8)
    new_h = max(8, int(round(h * scale / 8)) * 8)
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    return cv2.resize(img, (new_w, new_h), interpolation=interpolation)


def superpixel_image(
    img: np.ndarray, n_segments: int = 400, compactness: float = 10.0
) -> tuple[np.ndarray, np.ndarray]:
    """SLIC superpixels, each filled with its mean color.

    Returns (mean-color image in BGR, label map). Unlike a Canny map, this also
    tells the diffusion model which colors belong *inside* the outlines.
    """
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    # SLIC clusters pixels in (L, a, b, x, y); compactness trades color vs. spatial closeness.
    labels = slic(rgb, n_segments=n_segments, compactness=compactness, start_label=0)
    flat_labels = labels.ravel()
    counts = np.bincount(flat_labels)
    means = np.stack(
        [np.bincount(flat_labels, weights=img[..., c].ravel()) / counts for c in range(3)],
        axis=1,
    )
    mean_img = means[labels].astype(np.uint8)
    return mean_img, labels


def smooth_for_edges(img: np.ndarray, method: str = "bilateral", passes: int = 2) -> np.ndarray:
    """Smooth an image before edge detection.

    Derivative filters amplify noise and fine texture, because both are rapid intensity
    changes too. Smoothing first suppresses them:
    - gaussian:  linear low-pass filter, blurs texture *and* edges a little
    - bilateral: non-linear, averages only over similar colors -> flattens texture,
                 keeps strong edges sharp (same filter as in the classical pipeline)
    """
    result = img
    for _ in range(passes):
        if method == "gaussian":
            result = cv2.GaussianBlur(result, (5, 5), 0)
        elif method == "bilateral":
            result = cv2.bilateralFilter(result, 9, 75, 75)
        elif method != "none":
            raise ValueError(f"Unknown smoothing method {method!r}")
    return result


def canny_image(
    img: np.ndarray,
    low: int = 100,
    high: int = 200,
    smoothing: str = "none",
    passes: int = 2,
) -> np.ndarray:
    """Canny edge map as white lines on black, 3 channels (what ControlNet Canny expects)."""
    gray = cv2.cvtColor(smooth_for_edges(img, smoothing, passes), cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, low, high)
    return cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)


def preprocess(img: np.ndarray, params: DiffusionParams = DiffusionParams()) -> dict:
    """All condition images for one photo, as BGR arrays of the same size."""
    resized = resize_for_sd(img, params.max_side)
    superpixels, labels = superpixel_image(resized, params.n_segments, params.compactness)
    if params.superpixel_blur > 0:
        superpixels = cv2.GaussianBlur(superpixels, (0, 0), params.superpixel_blur)
    return {
        "input": resized,
        "superpixel": superpixels,
        "superpixel_labels": labels,
        "canny": canny_image(
            resized,
            params.canny_low,
            params.canny_high,
            params.edge_smoothing,
            params.smoothing_passes,
        ),
    }


def build_prompt(style: CartoonStyle, prompt: str = "") -> str:
    """Trigger word first (activates the LoRA), then content, then quality tags."""
    parts = [style.trigger, prompt, QUALITY_PROMPT]
    return ", ".join(p for p in parts if p)


def pick_device() -> tuple[str, "object"]:
    """CUDA (Colab / university GPU) > Apple MPS > CPU, with a matching dtype."""
    import torch

    if torch.cuda.is_available():
        return "cuda", torch.float16
    if torch.backends.mps.is_available():
        return "mps", torch.float16
    return "cpu", torch.float32


def to_pil(img: np.ndarray) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))


def to_bgr(img: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)


class CartoonDiffusion:
    """Frozen MeinaMix + the three adapters. Load once, then call cartoonize() often.

    Model ids are constructor arguments so tests can pass small local models.
    """

    def __init__(
        self,
        device: str | None = None,
        dtype=None,
        ip_adapter_variant: str = "standard",
        styles: dict[str, CartoonStyle] | None = None,
        base_model: str = BASE_MODEL,
        controlnet_tile: str = CONTROLNET_TILE,
        controlnet_canny: str = CONTROLNET_CANNY,
        ip_adapter_repo: str = IP_ADAPTER_REPO,
    ):
        import torch
        from diffusers import (
            ControlNetModel,
            DPMSolverMultistepScheduler,
            StableDiffusionControlNetPipeline,
        )

        auto_device, auto_dtype = pick_device()
        self.device = device or auto_device
        self.dtype = dtype or auto_dtype
        self.styles = styles if styles is not None else STYLES
        self.ip_adapter_repo = ip_adapter_repo

        # Color-structure adapter: two ControlNets whose residuals are added up,
        # each scaled by its own conditioning weight (superpixel, canny).
        controlnets = [
            ControlNetModel.from_pretrained(controlnet_tile, torch_dtype=self.dtype),
            ControlNetModel.from_pretrained(controlnet_canny, torch_dtype=self.dtype),
        ]
        self.pipe = StableDiffusionControlNetPipeline.from_pretrained(
            base_model,
            controlnet=controlnets,
            torch_dtype=self.dtype,
            safety_checker=None,
            requires_safety_checker=False,
        )
        # DPM++ 2M Karras: good quality in ~25 steps (common setting for anime checkpoints).
        self.pipe.scheduler = DPMSolverMultistepScheduler.from_config(
            self.pipe.scheduler.config, use_karras_sigmas=True
        )

        # Cartoon-style adapters: load every LoRA once under its style key.
        self.loaded_loras = []
        for key, style in self.styles.items():
            if style.lora_repo:
                self.pipe.load_lora_weights(
                    style.lora_repo, weight_name=style.lora_file, adapter_name=key
                )
                self.loaded_loras.append(key)

        # Semantic adapter.
        self._img2img_pipe = None
        self.ip_adapter_variant = None
        self.set_ip_adapter(ip_adapter_variant)

        self.pipe.to(self.device)
        if self.device == "mps":
            # Lower peak memory on Apple Silicon (shared RAM).
            self.pipe.enable_attention_slicing()
        self.pipe.set_progress_bar_config(disable=False)
        self._torch = torch

    def set_ip_adapter(self, variant: str) -> None:
        """Swap the semantic adapter, e.g. to 'face' for portraits."""
        if variant == self.ip_adapter_variant:
            return
        if variant not in IP_ADAPTER_VARIANTS:
            raise ValueError(f"Unknown IP-Adapter variant {variant!r}")
        if self.ip_adapter_variant is not None:
            self.pipe.unload_ip_adapter()
        self.pipe.load_ip_adapter(
            self.ip_adapter_repo,
            subfolder="models",
            weight_name=IP_ADAPTER_VARIANTS[variant],
        )
        if hasattr(self, "_torch"):  # already moved to the device once
            self.pipe.to(self.device)
        self.ip_adapter_variant = variant
        self._img2img_pipe = None  # rebuilt with the new adapter on the next call

    def _img2img(self):
        """Image-to-image view of the loaded pipeline (shares all weights, no extra memory)."""
        if self._img2img_pipe is None:
            from diffusers import StableDiffusionControlNetImg2ImgPipeline

            # Built from the very same module objects. (from_pipe() would copy part of the
            # weights here: 10 GB instead of 5 GB, which spills out of an 8 GB GPU.)
            self._img2img_pipe = StableDiffusionControlNetImg2ImgPipeline(**self.pipe.components)
            self._img2img_pipe.set_progress_bar_config(disable=False)
        return self._img2img_pipe

    def _activate_style(self, style_key: str, weight: float | None) -> CartoonStyle:
        if style_key not in self.styles:
            raise ValueError(f"Unknown style {style_key!r}; available: {list(self.styles)}")
        style = self.styles[style_key]
        if weight is None:
            weight = style.weight
        if not self.loaded_loras:
            return style
        if style.lora_repo and weight > 0:
            self.pipe.enable_lora()
            self.pipe.set_adapters([style_key], adapter_weights=[weight])
        else:
            self.pipe.disable_lora()
        return style

    def cartoonize(
        self, img: np.ndarray, params: DiffusionParams = DiffusionParams()
    ) -> tuple[np.ndarray, dict]:
        """Cartoonize a BGR photo. Returns (result BGR, intermediate images)."""
        steps = preprocess(img, params)
        height, width = steps["input"].shape[:2]

        style = self._activate_style(params.style, params.style_weight)
        self.pipe.set_ip_adapter_scale(params.semantic_weight)

        # Fixed CPU generator: same seed -> same image on CUDA, MPS and CPU.
        generator = self._torch.Generator("cpu").manual_seed(params.seed)
        kwargs = dict(
            prompt=build_prompt(style, params.prompt),
            negative_prompt=", ".join(p for p in (NEGATIVE_PROMPT, params.negative_prompt) if p),
            image=[to_pil(steps["superpixel"]), to_pil(steps["canny"])],
            controlnet_conditioning_scale=[params.superpixel_weight, params.canny_weight],
            ip_adapter_image=to_pil(steps["input"]),
            num_inference_steps=params.steps,
            guidance_scale=params.guidance_scale,
            width=width,
            height=height,
            generator=generator,
        )
        if params.strength < 1.0:
            # Same weights, different entry point: the photo is noised to `strength`
            # and denoised from there; the ControlNets get their images as control_image.
            kwargs["control_image"] = kwargs.pop("image")
            result = self._img2img()(image=to_pil(steps["input"]), strength=params.strength, **kwargs)
        else:
            result = self.pipe(**kwargs)
        result = result.images[0]

        steps["result"] = to_bgr(result)
        return steps["result"], steps


def ablation_params(params: DiffusionParams = DiffusionParams()) -> dict[str, DiffusionParams]:
    """Full model and one variant per removed adapter (paper, Fig. 10 / Table 5)."""
    return {
        "Volles Modell": params,
        "ohne Farb-Struktur": replace(params, superpixel_weight=0.0, canny_weight=0.0),
        "ohne Semantik": replace(params, semantic_weight=0.0),
        "ohne Style": replace(params, style="anime"),
    }
