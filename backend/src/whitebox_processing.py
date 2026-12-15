import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
WHITEBOX_PYTHON = BACKEND_DIR / ".whitebox-runtime/python/python.exe"
WHITEBOX_MODEL = BACKEND_DIR / "models/whitebox/original"
WORKER = Path(__file__).resolve().with_name("whitebox_worker.py")


@dataclass(frozen=True)
class WhiteboxCase:
    raw: np.ndarray
    filtered: np.ndarray


def prepare_whitebox(data: bytes) -> WhiteboxCase:
    environment = os.environ.copy()
    environment.pop("PYTHONHOME", None)
    environment.pop("PYTHONPATH", None)
    tf_libraries = WHITEBOX_PYTHON.parent / "Lib/site-packages/tensorflow/python"
    environment["PATH"] = str(tf_libraries) + os.pathsep + environment.get("PATH", "")
    with tempfile.TemporaryDirectory(prefix="cartoonify-whitebox-") as temporary:
        folder = Path(temporary)
        input_path = folder / "input.png"
        output_path = folder / "outputs.npz"
        input_path.write_bytes(data)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        subprocess.run(
            [str(WHITEBOX_PYTHON), str(WORKER), str(input_path),
             str(output_path), str(WHITEBOX_MODEL)],
            env=environment, capture_output=True, check=True, timeout=180, creationflags=flags,
        )
        with np.load(output_path, allow_pickle=False) as arrays:
            return WhiteboxCase(arrays["raw"].copy(), arrays["filtered"].copy())


def render_whitebox(case: WhiteboxCase, delta: float = 1.0) -> np.ndarray:
    if delta == 1:
        output = case.filtered
    elif delta == 0:
        output = case.raw
    else:
        output = delta * case.filtered + (1 - delta) * case.raw
    output = (output + 1) * 127.5
    return np.clip(output, 0, 255).astype(np.uint8)
