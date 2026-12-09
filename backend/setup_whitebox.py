import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from urllib.request import urlretrieve

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / ".whitebox-runtime"
PYTHON = RUNTIME / "python" / "python.exe"
MODEL_DIR = ROOT / "models" / "whitebox" / "original"
UPSTREAM = (
    "https://raw.githubusercontent.com/SystemErrorWang/White-box-Cartoonization/"
    "ee97277d7fd873b89e9b8e1341efe74e10dd4124"
)


def download(url, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file():
        partial = target.with_suffix(target.suffix + ".part")
        urlretrieve(url, partial)
        partial.replace(target)
    return target


def setup():
    if not PYTHON.is_file():
        archive = download(
            "https://www.python.org/ftp/python/3.7.9/python-3.7.9-embed-amd64.zip",
            RUNTIME / "downloads" / "python-3.7.9-embed-amd64.zip",
        )
        destination = PYTHON.parent.resolve()
        with zipfile.ZipFile(archive) as package:
            package.extractall(destination)
    (PYTHON.parent / "python37._pth").write_text(
        "python37.zip\n.\nLib/site-packages\nimport site\n", encoding="utf-8"
    )
    environment = os.environ.copy()
    environment.pop("PYTHONHOME", None)
    environment.pop("PYTHONPATH", None)
    tf_libraries = PYTHON.parent / "Lib/site-packages/tensorflow/python"
    environment["PATH"] = str(tf_libraries) + os.pathsep + environment.get("PATH", "")
    probe = subprocess.run(
        [str(PYTHON), "-m", "pip", "--version"], env=environment,
        capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if probe.returncode:
        bootstrap = download(
            "https://bootstrap.pypa.io/pip/3.7/get-pip.py",
            RUNTIME / "downloads" / "get-pip.py",
        )
        subprocess.run(
            [str(PYTHON), str(bootstrap), "pip==24.0", "setuptools==67.8.0", "wheel==0.42.0"],
            env=environment, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    print("Installiere die originale TensorFlow-Laufzeit in der Projektumgebung...", flush=True)
    subprocess.run(
        [str(PYTHON), "-m", "pip", "install",
         "-r", str(ROOT / "requirements-whitebox.txt")],
        env=environment, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    for name in ("checkpoint", "model-33999.index", "model-33999.data-00000-of-00001"):
        download(f"{UPSTREAM}/test_code/saved_models/{name}", MODEL_DIR / name)
    shutil.copyfile(ROOT / "WHITEBOX_LICENSE.txt", MODEL_DIR / "LICENSE.upstream")
    print(f"Originales Whitebox-Modell bereit: {MODEL_DIR}")


if __name__ == "__main__":
    setup()
